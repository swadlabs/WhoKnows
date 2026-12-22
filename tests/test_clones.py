"""Reading a repo through a small clone: what it fetches, what it never does, and what happens when it can't."""

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from whoknows import clones
from whoknows.clones import Clone
from whoknows.repo import build_team, who_wrote
from whoknows.sources import Gone, SourceError

DAY = 86400


class Api:
    """The two small things a clone asks GitHub's API for: file sizes, and whose address is whose."""

    def __init__(self, repo: Path, logins=None, down=False):
        self.repo, self.logins, self.down, self.asked = repo, logins or {}, down, []

    def _get(self, path, **params):
        self.asked.append(path)
        if self.down:
            raise SourceError("GitHub's rate limit is used up until 12:00 UTC")
        git = lambda *a: subprocess.run(["git", "-C", str(self.repo), *a], capture_output=True, text=True, check=True).stdout
        if path.startswith("/git/trees/"):
            rows = [line.split(None, 4) for line in git("ls-tree", "-r", "-l", path.rpartition("/")[2]).splitlines()]
            return {"tree": [{"type": r[1], "sha": r[2], "size": int(r[3]), "path": r[4]} for r in rows]}
        email = git("log", "-1", "--format=%ae", path.rpartition("/")[2] if path != "/commits" else "HEAD").strip()
        item = {"commit": {"author": {"email": email}}, "author": {"login": self.logins.get(email)}}
        return [item] if path == "/commits" else item


class CloneTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo = self.root / "shop"
        self.repo.mkdir()
        self.git("init", "-q")
        for key in ("uploadpack.allowFilter", "uploadpack.allowAnySHA1InWant"):  # as GitHub has them
            self.git("config", key, "true")
        self.commit("Lee Park", "lee@example.com", 900, "Start the shop", {"old/start.py": "x = 1\n", "README.md": "Shop\n"})
        self.commit("Maya Chen", "maya@example.com", 100, "Retry uploads with backoff",
                    {"uploads/retry.py": "def retry():\n    'waits longer each time'\n", ".env": "KEY=hunter2hunter2\n"})
        self.commit("mayac", "maya@home.example", 5, "Cap the export at five megabytes", {"cli/export.py": "LIMIT = 5\n"})
        self.api = Api(self.repo, {"maya@example.com": "MayaC", "maya@home.example": "mayac"})
        self.clone = Clone(self.root / "read", "acme/shop", api=self.api, url=self.repo.as_uri())

    def tearDown(self):
        self._tmp.cleanup()

    def git(self, *args, **env):
        clean = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True,
                              env={**os.environ, **clean, **env}).stdout

    def commit(self, name, email, ago, subject, files):
        for rel, text in files.items():
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_text(text)
        when = f"{int(time.time() - ago * DAY)} +0000"
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject, GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=email, GIT_AUTHOR_DATE=when,
                 GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=email, GIT_COMMITTER_DATE=when)

    def test_it_reads_two_years_of_history_and_the_files_in_it(self):
        self.assertTrue(self.clone.fetch())
        self.commit("Sam Ortiz", "sam@example.com", 0, "Greet people by name", {"hello.py": "hi = 'there'\n"})
        self.assertTrue(self.clone.fetch())
        self.assertEqual([c["subject"] for c in self.clone.commits()],
                         ["Greet people by name", "Cap the export at five megabytes", "Retry uploads with backoff"])
        texts = self.clone.files(["uploads/retry.py", "hello.py", ".env", "nope.py"])
        self.assertEqual(sorted(texts), ["hello.py", "uploads/retry.py"])

    def test_a_key_file_is_never_even_fetched(self):
        self.clone.fetch()
        self.assertNotIn(".env", self.clone.read)
        blob = self.git("rev-parse", "HEAD:.env").strip()
        have = subprocess.run(["git", "-C", str(self.clone.path), "cat-file", "--batch-all-objects", "--batch-check"],
                              capture_output=True, text=True, check=True).stdout
        self.assertNotIn(blob, have)

    def test_nothing_new_costs_one_fetch_and_no_api_calls(self):
        self.clone.fetch()
        self.api.asked.clear()
        self.assertFalse(self.clone.fetch())
        self.assertEqual(self.api.asked, [])

    def test_the_edge_of_a_shallow_clone_doesnt_make_someone_the_author_of_everything(self):
        self.clone.fetch()
        by_file = [(c["name"], f) for c in self.clone.commits() for f in c["files"]]
        self.assertNotIn(("Maya Chen", "README.md"), by_file)
        self.assertNotIn(("Maya Chen", "old/start.py"), by_file)

    def test_a_repo_with_nothing_recent_still_gives_its_latest_history(self):
        with mock.patch.object(clones, "DAYS", 1):
            self.assertTrue(Clone(self.root / "quiet", "acme/shop", api=self.api, url=self.repo.as_uri()).fetch())

    def test_two_names_and_two_addresses_with_one_github_login_are_one_person(self):
        self.clone.fetch()
        people = build_team(self.clone, days=730)["people"]
        self.assertEqual([p["name"] for p in people], ["mayac"])

    def test_an_address_added_to_github_later_is_found_without_a_new_commit(self):
        clock = [time.time()]
        self.api.logins.pop("maya@home.example")
        clone = Clone(self.root / "later", "acme/shop", api=self.api, url=self.repo.as_uri(), now=lambda: clock[0])
        clone.fetch()
        self.assertEqual({c["login"] for c in clone.commits()}, {"mayac", ""})
        self.api.logins["maya@home.example"] = "mayac"
        self.assertFalse(clone.fetch())  # asked a moment ago
        clock[0] += clones.ASK_AGAIN + 1
        self.assertTrue(clone.fetch())
        self.assertEqual({c["login"] for c in clone.commits()}, {"mayac"})

    def test_without_the_api_it_still_reads_history_and_asks_again_later(self):
        self.api.down = True
        self.assertTrue(self.clone.fetch())
        self.assertEqual(len(self.clone.commits()), 2)
        self.assertEqual(self.clone.files(["uploads/retry.py"]), {})
        self.api.down = False
        self.assertTrue(self.clone.fetch())  # no new commits, but the files are still owed
        self.assertIn("uploads/retry.py", self.clone.files(["uploads/retry.py"]))

    def test_files_stay_unread_until_theyre_asked_for(self):
        self.clone.fetch(files=False)
        self.assertEqual(self.clone.files(["uploads/retry.py"]), {})
        self.assertFalse(any("trees" in p for p in self.api.asked))

    def test_codeowners_is_read_from_the_clone(self):
        self.commit("Maya Chen", "maya@example.com", 0, "Name owners", {".github/CODEOWNERS": "/cli/ @mayac  # exports\n"})
        self.clone.fetch(files=False)
        self.assertEqual(self.clone.codeowners(), [("/cli/", "@mayac")])

    def test_the_repos_own_mailmap_counts(self):
        self.api.logins.clear()
        self.commit("Maya Chen", "maya@example.com", 0, "Add a mailmap",
                    {".mailmap": "Maya Chen <maya@example.com> mayac <maya@home.example>\n"})
        self.clone.fetch(files=False)
        self.assertEqual({(c["name"], c["email"]) for c in self.clone.commits()}, {("Maya Chen", "maya@example.com")})

    def test_a_missing_repo_is_gone_and_a_token_never_shows(self):
        gone = Clone(self.root / "gone", "acme/nope", token="ghs_very_secret", api=self.api,
                     url=(self.root / "nope").as_uri())
        with self.assertRaises(SourceError) as caught:
            gone.fetch()
        self.assertNotIn("ghs_very_secret", str(caught.exception))
        for said, kind in (("remote: Repository not found.", Gone), ("fatal: could not read Username", Gone),
                           ("Could not resolve host: github.com", SourceError)):
            self.assertIs(type(gone._problem(said)), kind, said)

    def test_the_token_is_in_the_environment_only(self):
        private = Clone(self.root / "private", "acme/shop", token="ghs_very_secret", api=self.api, url=self.repo.as_uri())
        seen = []
        popen = subprocess.Popen
        with mock.patch.object(subprocess, "Popen", side_effect=lambda cmd, **kw: seen.append(cmd) or popen(cmd, **kw)):
            private.fetch()
        self.assertTrue(seen)
        self.assertNotIn("ghs_very_secret", str(seen))
        self.assertIn("GIT_CONFIG_VALUE_0", private._env())
        for path in private.path.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"ghs_very_secret", path.read_bytes())

    def test_a_clone_thats_too_big_is_stopped_and_cleaned_up(self):
        with mock.patch.object(clones, "MAX_BYTES", 1), mock.patch.object(clones, "_size", return_value=2), \
                mock.patch.object(subprocess.Popen, "wait", autospec=True, side_effect=_never_done(subprocess.Popen.wait)):
            with self.assertRaises(SourceError) as caught:
                self.clone.fetch()
        self.assertIn("too big", str(caught.exception))
        self.assertFalse(self.clone.path.exists())

    def test_an_old_clone_is_made_again(self):
        self.clone.fetch()
        made = self.clone.path / "made"
        os.utime(made, (0, 0))
        self.clone.fetch()
        self.assertGreater(made.stat().st_mtime, 0)
        self.assertIn("uploads/retry.py", self.clone.files(["uploads/retry.py"]))


def _never_done(wait):
    def stuck(self, timeout=None):
        if timeout is not None:
            raise subprocess.TimeoutExpired("git", timeout)
        return wait(self)
    return stuck


class WhoWroteTests(unittest.TestCase):
    def commit(self, name, email, login=""):
        return {"name": name, "email": email, "login": login}

    def test_people_who_share_a_name_but_not_a_login_stay_two(self):
        keys = who_wrote([self.commit("Alex Kim", "alex@a.example", "alexk"), self.commit("Alex Kim", "kim@b.example", "akim")])
        self.assertNotEqual(keys["alex@a.example"], keys["kim@b.example"])

    def test_an_address_with_no_login_goes_with_its_name(self):
        keys = who_wrote([self.commit("Alex Kim", "alex@a.example", "alexk"), self.commit("Alex  kim", "laptop.local")])
        self.assertEqual(keys["alex@a.example"], keys["laptop.local"])

    def test_a_private_github_address_says_the_login_itself(self):
        keys = who_wrote([self.commit("Lee", "12+leep@users.noreply.github.com"), self.commit("Lee Park", "lee@x.example", "leep")])
        self.assertEqual(len(set(keys.values())), 1)


if __name__ == "__main__":
    unittest.main()
