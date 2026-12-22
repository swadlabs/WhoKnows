"""A team's GitHub repo, read through a small git clone instead of hundreds of API calls.

Reading a repo through GitHub's API takes a request for each commit and each
file: about 500 for a busy repo, every time. A git fetch brings two years of
history in one go, and the next one brings only what's new. The clone has no
file contents (--filter=blob:none), only who changed what and what they said.
The few files worth reading (files.py) are then fetched together, by name,
after GitHub's list of them says how big each one is.

    clone = Clone(folder, "acme/shop")
    clone.fetch(files=True)        # the only part that uses the network
    clone.commits(), clone.codeowners(), clone.files(paths)

What a clone is never allowed to do:

- Run anything. It's bare, so nothing is checked out, and no hooks, filters or
  submodules from the repo ever run.
- See more than it should. A public repo is fetched with no token at all, so a
  private one can't slip through. A private one uses the one-repo, read-only
  token it's given, passed in the environment: never on the command line, and
  never written into the clone.
- Fill the disk or run forever. A fetch is stopped at MAX_BYTES or MAX_SECONDS,
  and tried once more with only the latest history.

GitHub's API is still used for two small things: how big the files are (one
request, only when there are new commits), and which GitHub account an email
address belongs to (one for the first hundred commits, then one per address not
seen before). Without them, a clone still works: people are matched by the
address they commit with, and no new file text is read.
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import tempfile
import time
import urllib.parse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import files as filetext
from .sources import NOREPLY, Gone, GitHub, LocalGit, SourceError

DAYS = 730                 # how much history a clone holds
SHALLOW = 200              # commits deep, when DAYS of history is too much or there isn't any that recent
MAX_BYTES = 300_000_000    # a clone bigger than this is stopped
MAX_SECONDS = 90           # and one slower than this
MAX_FILE_BYTES = 60_000_000  # of file contents fetched at once, on top of files.py's limit for each file
FRESH_AFTER = 30 * 86400   # a clone this old is thrown away and made again, so it doesn't grow forever
LOOKUPS = 40               # email addresses looked up at once
ASK_AGAIN = 2 * 3600       # how long "no GitHub account has this address" is believed: people add theirs when told to
HEAD = "refs/whoknows/head"
SMALL = ("CODEOWNERS", ".github/CODEOWNERS", "docs/CODEOWNERS", ".mailmap")



def git_ready() -> bool:
    return shutil.which("git") is not None


class Clone(LocalGit):
    """owner/name on GitHub, in a folder of its own. `token` is only for a private repo."""

    def __init__(self, folder, slug: str, token: str | None = None, api: GitHub | None = None, url: str | None = None,
                 now=time.time):
        super().__init__(Path(folder) / "repo.git", head=HEAD)
        self.slug, self.name = slug, slug.partition("/")[2]
        self.token = token
        self.api = api or GitHub(slug, token=token)
        self.url = url or f"https://github.com/{slug}.git"
        self.now = now
        self.read: dict[str, bytes] = {}      # path -> the blob's id, for files fetched for the current head
        self.logins: dict[str, tuple] = {}    # email -> (GitHub login or "", when we asked)

    # ------------------------------------------------------------ running git

    def _env(self) -> dict:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "true", "LC_ALL": "C"}
        if self.token:  # like actions/checkout, but in the environment, where no other process or file sees it
            basic = base64.b64encode(f"x-access-token:{self.token}".encode()).decode()
            env |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
                    "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"}
        return env

    def _fetch(self, *args: str, stdin: bytes = b"", config: tuple = ()) -> None:
        """git fetch, stopped if it gets too big or too slow."""
        with tempfile.TemporaryFile() as said, tempfile.TemporaryFile() as given:
            given.write(stdin)
            given.seek(0)
            running = subprocess.Popen(
                ["git", "-C", str(self.path), "-c", "gc.auto=0", "-c", "maintenance.auto=false", *config, "fetch",
                 "--quiet", "--no-tags", "--no-recurse-submodules", "--filter=blob:none", *args],
                stdin=given, stdout=subprocess.DEVNULL, stderr=said, env=self._env(), start_new_session=True)
            until = time.monotonic() + MAX_SECONDS
            while True:
                try:
                    running.wait(0.25)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() > until or _size(self.path) > MAX_BYTES:
                        _stop(running)
                        raise TooBig(f"{self.slug} is too big to read") from None
            if running.returncode:
                said.seek(0)
                raise self._problem(said.read().decode("utf-8", "replace"))

    def _problem(self, said: str) -> SourceError:
        """What git said, as something a person can act on. git's own words can carry addresses, so they stay here."""
        low = said.lower()
        if "not found" in low or "could not read username" in low or "authentication failed" in low or "error: 403" in low:
            return Gone(f"no repo {self.slug}, or it's private and WhoKnows' GitHub App can't see it")
        if "couldn't find remote ref" in low:
            return SourceError(f"{self.slug} has no commits yet")
        if "shallow" in low:
            return NothingRecent(self.slug)
        return SourceError("couldn't reach GitHub")

    # --------------------------------------------------------------- fetching

    def fetch(self, files: bool = True) -> bool:
        """Bring in what's new. True when something changed since the last time, so it's worth reading again."""
        before = self._tip()
        if before and self.now() - (self.path / "made").stat().st_mtime > FRESH_AFTER:
            before = None
        if before is None:
            self._start()
        else:
            self._fetch("origin", f"+HEAD:{HEAD}")
        tip = self._tip()
        if tip is None:
            raise SourceError(f"{self.slug} has no commits yet")
        known = lambda: {e: login for e, (login, _) in self.logins.items() if login}
        had = (before, dict(self.read), known())
        if tip != before:
            self._fetch_small()
        self._look_up_logins()
        if not files:
            self.read = {}
        elif tip != before or not self.read:
            self._fetch_files(tip)
        return had != (tip, self.read, known())

    def _start(self) -> None:
        """A new clone: DAYS of history, or only the latest when that's too much or there isn't any that recent."""
        self.read = {}
        since = time.strftime("%Y-%m-%d", time.gmtime(self.now() - DAYS * 86400))
        for how in (f"--shallow-since={since}", f"--depth={SHALLOW}"):
            shutil.rmtree(self.path, ignore_errors=True)
            self.path.mkdir(parents=True)
            subprocess.run(["git", "init", "--quiet", "--bare", str(self.path)], check=True, capture_output=True)
            for key, value in (("remote.origin.url", self.url), ("core.hooksPath", os.devnull),
                               ("mailmap.blob", f"{HEAD}:.mailmap")):
                subprocess.run(["git", "-C", str(self.path), "config", key, value], check=True, capture_output=True)
            try:
                self._fetch(how, "origin", f"+HEAD:{HEAD}")
                if (self.path / "shallow").exists():  # one more step back, so the oldest commits show what they changed
                    self._fetch("--deepen=1", "origin", f"+HEAD:{HEAD}")
                (self.path / "made").touch()
                os.utime(self.path / "made", (self.now(), self.now()))
                return
            except (TooBig, NothingRecent) as e:
                problem = e
            except SourceError:
                shutil.rmtree(self.path, ignore_errors=True)
                raise
        shutil.rmtree(self.path, ignore_errors=True)
        raise problem

    def _tip(self) -> str | None:
        if not (self.path / "made").exists():
            return None
        out = subprocess.run(["git", "-C", str(self.path), "rev-parse", "--verify", "--quiet", HEAD], capture_output=True,
                             text=True)
        return out.stdout.strip() or None

    def _fetch_blobs(self, ids: list[str]) -> None:
        if ids:  # noop: saying which commits we have would tell GitHub we have their files too, and it'd send nothing
            self._fetch("--no-write-fetch-head", "--stdin", "origin", stdin="".join(f"{i}\n" for i in ids).encode(),
                        config=("-c", "fetch.negotiationAlgorithm=noop"))

    def _fetch_small(self) -> None:
        """CODEOWNERS and .mailmap: small, and wanted whatever the rules about reading files are."""
        self._fetch_blobs([line.split()[2] for line in self._git("ls-tree", HEAD, "--", *SMALL).splitlines()
                           if line.split()[1] == "blob"])

    def _fetch_files(self, tip: str) -> None:
        """The files worth reading, all in one fetch, once GitHub has said how big they are."""
        from .repo import newest_files
        try:
            tree = self.api._get(f"/git/trees/{tip}", recursive=1) or {}
        except SourceError:
            return  # the last ones stay, and this is tried again next time
        blobs = {t["path"]: t for t in tree.get("tree") or [] if t.get("type") == "blob"}
        picked, total = {}, 0
        for path in filetext.pick(newest_files(self.commits())):
            size = blobs.get(path, {}).get("size")
            if size is None or not filetext.wanted(path, size) or total + size > MAX_FILE_BYTES:
                continue
            picked[path] = blobs[path]["sha"]
            total += size
        have = set(self.read.values())
        self._fetch_blobs(sorted(set(picked.values()) - have))
        self.read = picked

    def _look_up_logins(self) -> None:
        """Which GitHub account each address commits as, so someone who commits with an address they didn't sign in
        with is still found by their login. GitHub knows; the address alone doesn't say."""
        now = self.now()
        commits = LocalGit.commits(self, DAYS)
        counts = Counter(c["email"] for c in commits if not NOREPLY.search(c["email"]))

        def unknown() -> list[str]:
            return [e for e, _ in counts.most_common() if e not in self.logins
                    or (not self.logins[e][0] and now - self.logins[e][1] > ASK_AGAIN)]

        def learn(item: dict) -> None:
            email = (((item.get("commit") or {}).get("author") or {}).get("email") or "").strip().lower()
            if email:
                login = ((item.get("author") or {}).get("login") or "").lower()
                self.logins[email] = (login or self.logins.get(email, ("",))[0], now)

        if not unknown():
            return
        try:
            for item in self.api._get("/commits", per_page=100) or []:
                learn(item)
            last = {}
            for c in commits:
                last.setdefault(c["email"], c["id"])
            left = unknown()[:LOOKUPS]

            def one(email: str) -> None:
                login = (((self.api._get(f"/commits/{last[email]}") or {}).get("author") or {}).get("login") or "").lower()
                self.logins[email] = (login, now)

            with ThreadPoolExecutor(8) as pool:
                list(pool.map(one, left))
        except SourceError:
            pass  # out of requests, say: addresses still match people, and the rest is asked next time

    # ---------------------------------------------------------------- reading

    def _git(self, *args: str) -> str:
        from .repo import git
        return git(self.path, *args)

    def commits(self, days: int = DAYS, max_commits: int = 4000) -> list[dict]:
        out = super().commits(days, max_commits)
        for c in out:
            known = NOREPLY.search(c["email"])
            c["login"] = known.group(1) if known else self.logins.get(c["email"], ("",))[0]
        return out

    def files(self, paths: list[str]) -> dict[str, str]:
        """The text of the files that were fetched. Asking for any other would go to the network, one at a time."""
        return self._texts([(p, self.read[p]) for p in paths if p in self.read])


class TooBig(SourceError):
    pass


class NothingRecent(SourceError):
    pass


def _size(folder: Path) -> int:
    total = 0
    for root, _, names in os.walk(folder):
        for name in names:
            try:
                total += os.stat(os.path.join(root, name)).st_size
            except OSError:
                pass  # git moved it while we looked
    return total


def _stop(process: subprocess.Popen) -> None:
    import signal

    try:
        os.killpg(process.pid, signal.SIGKILL)  # git fetch runs helpers of its own
    except (OSError, AttributeError):
        process.kill()
    process.wait()
