"""Reading connected repos in the background, so no question ever waits on GitHub.

Reader keeps the last good reading of each connected repo, as one file in a
temporary folder. want() says a repo is needed: if it was never read, or was
read more than AGAIN_AFTER ago, it's read on another thread, and whoever asked
goes on with what's already there. Two teams with the same public repo share
one reading. A private repo's key has its GitHub App installation in it, so a
reading made with one installation is never found by a team without it.

When a read fails, what it means depends on why. If GitHub can't be reached,
the last good reading stays. If the repo is gone, or we may no longer read it,
what was read before is deleted on the spot (sources.Gone).

    reader.want(key, make_source, files=True)
    reader.wait([key], seconds=8)     # only for the very first reading
    reader.load(key)                  # a Snapshot, for repo.build_team
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .sources import Gone, SourceError

AGAIN_AFTER = 15 * 60  # a repo is read again this often, while people ask about it
RETRY_AFTER = 60       # and this soon after a read that failed
DAYS = 730             # how far back the agents know


class Snapshot:
    """One reading of a repo: what a source (sources.py) gives, kept. Reading it needs nothing else."""

    def __init__(self, name: str, commits: list, owners: list, texts: dict):
        self.name, self._commits, self._owners, self._texts = name, commits, owners, texts

    @classmethod
    def take(cls, source, files: bool) -> "Snapshot":
        from .repo import newest_files
        commits = source.commits(DAYS)
        texts = source.files(newest_files(commits)) if files and hasattr(source, "files") else {}
        return cls(source.name, commits, [list(o) for o in source.codeowners()], texts)

    def commits(self, days: int = DAYS, max_commits: int | None = None) -> list[dict]:
        return self._commits

    def codeowners(self) -> list[tuple[str, str]]:
        return [tuple(o) for o in self._owners]

    def files(self, paths: list[str]) -> dict[str, str]:
        return {p: self._texts[p] for p in paths if p in self._texts}

    def save(self, path: Path) -> None:
        fresh = path.with_suffix(".new")
        fresh.write_text(json.dumps([self.name, self._commits, self._owners, self._texts]), encoding="utf-8")
        os.replace(fresh, path)  # so a reader never sees half of one

    @classmethod
    def load(cls, path: Path) -> "Snapshot":
        return cls(*json.loads(path.read_text(encoding="utf-8")))


@dataclass
class Entry:
    folder: Path
    make: object = None        # makes the source, on the reading thread: it may ask GitHub for a token
    files: bool = False        # whether file text was asked for
    read_files: bool = False   # and whether the last good reading has it
    rev: int = 0               # goes up with each reading that changed something; 0 is never read
    at: float = 0.0            # when it was last read or found unchanged
    tried: float = 0.0
    used: float = 0.0
    error: str = ""            # why the last try failed, or ""
    busy: bool = False
    source: object = None      # a clones.Clone lives on, so the next read only fetches what's new
    lock: threading.Lock = field(default_factory=threading.Lock)


class Reader:
    def __init__(self, folder=None, now=time.time, changed=None, workers: int = 2):
        self._tmp = tempfile.TemporaryDirectory(prefix="whoknows-") if folder is None else None
        self.folder = Path(folder or self._tmp.name)
        if folder is not None:  # what a server that was stopped left behind
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder.mkdir(parents=True, mode=0o700)
        self.now = now
        self.changed = changed or (lambda key: None)  # called on the reading thread after a reading that changed something
        self._entries: dict[tuple, Entry] = {}
        self._pool = ThreadPoolExecutor(workers, thread_name_prefix="reading")
        self._done = threading.Condition()
        self._closed = False
        self._working = 0  # reads and what follows from them (remaking agents), queued or running

    def want(self, key: tuple, make, files: bool = True) -> None:
        """This repo is needed. Reads it in the background if it's time to."""
        with self._done:
            e = self._entries.get(key)
            if e is None:
                e = self._entries[key] = Entry(self.folder / hashlib.sha256(repr(key).encode()).hexdigest()[:24])
            e.make, e.used = make, self.now()
            due = self.now() - e.tried >= (RETRY_AFTER if e.error else AGAIN_AFTER)
            if e.busy or not (e.tried == 0 or due or files != e.files):
                return
            e.busy, e.files = True, files
            if e.rev <= 0:
                e.error = ""  # nothing to fall back on, so whoever's asking waits to hear how this try goes
            self._working += 1
        self._pool.submit(self._read, key, e)

    def again(self, ref: str) -> None:
        """Something about this repo changed on GitHub (what an installation may read, say): read it again now."""
        with self._done:
            entries = [(k, e) for k, e in self._entries.items() if k[-1] == ref.lower() and not e.busy and e.make]
            for _, e in entries:
                e.busy = True
            self._working += len(entries)
        for key, e in entries:
            self._pool.submit(self._read, key, e)

    def soon(self, work) -> None:
        """Do something else on a reading thread. Nothing, once we're closing."""
        with self._done:
            if self._closed:
                return
            self._working += 1
        self._pool.submit(self._follow_up, work)

    def _follow_up(self, work) -> None:
        try:
            work()
        except Exception as problem:
            print(f"Updating a team's agents failed: {type(problem).__name__}: {problem}", file=sys.stderr)
        with self._done:
            self._working -= 1
            self._done.notify_all()

    def _read(self, key: tuple, e: Entry) -> None:
        rev, error, gone = e.rev, "", False
        try:
            if self._read_once(e):
                rev = abs(e.rev) + 1
        except Gone as problem:
            error, gone = str(problem), True
        except SourceError as problem:
            error = str(problem)
        except Exception as problem:  # a bug or a full disk: say so in the log, and keep the last good reading
            print(f"Reading a repo failed: {type(problem).__name__}: {problem}", file=sys.stderr)
            error = "something went wrong on our side while reading it"
        if gone:
            e.source = None
            with e.lock:
                shutil.rmtree(e.folder, ignore_errors=True)
            if rev > 0:
                rev = -rev - 1  # below 0: there was a reading, and it's been deleted
        with self._done:  # all at once, so nobody sees a repo that's gone but not why
            changed = rev != e.rev
            e.busy, e.rev, e.error, e.tried = False, rev, error, self.now()
            if not error:
                e.at = e.tried
            self._done.notify_all()
        self._follow_up(lambda: self.changed(key) if changed else None)

    def _read_once(self, e: Entry) -> bool:
        source = e.make(e.folder, e.source)
        if hasattr(source, "fetch"):  # a clone: bring in what's new, and stop there if nothing is
            e.source = source
            if not source.fetch(e.files) and e.rev > 0 and e.read_files == e.files:
                return False
        snapshot = Snapshot.take(source, e.files)
        with e.lock:
            e.folder.mkdir(parents=True, exist_ok=True)
            snapshot.save(e.folder / "snapshot.json")
            e.read_files = e.files
        return True

    # -------------------------------------------------------- what's been read

    def rev(self, key: tuple) -> int:
        e = self._entries.get(key)
        return e.rev if e else 0

    def state(self, key: tuple) -> dict:
        """For the app: "reading" (never read yet), "ready", or "error" (and why), and when it was last read."""
        e = self._entries.get(key)
        if e is None:
            return {"state": "reading"}
        out = {"state": "ready" if e.rev > 0 else "error" if e.error else "reading"}
        if e.at and e.rev > 0:
            out["read"] = e.at
        if e.error:
            out["error"] = e.error
        return out

    def load(self, key: tuple) -> Snapshot | None:
        e = self._entries.get(key)
        if e is None:
            return None
        with e.lock:
            path = e.folder / "snapshot.json"
            return Snapshot.load(path) if path.exists() else None  # it may have been deleted a moment ago

    def wait(self, keys: list, seconds: float) -> None:
        """Until each of these has been read or has failed, or the time is up."""
        entries = [self._entries[k] for k in keys if k in self._entries]
        with self._done:
            self._done.wait_for(lambda: not any(e.busy and e.rev <= 0 and not e.error for e in entries), seconds)

    def settle(self, seconds: float = 30) -> None:
        """Until nothing is being read, and what follows from it is done. For tests and scripts."""
        with self._done:
            self._done.wait_for(lambda: not self._working, seconds)

    def keep_only(self, keys: set, unused_for: float) -> None:
        """Delete what no team has connected anymore, and what nobody has asked about for a while."""
        with self._done:
            gone = [k for k, e in self._entries.items()
                    if not e.busy and (k not in keys or self.now() - e.used > unused_for)]
            entries = [self._entries.pop(k) for k in gone]
        for e in entries:
            with e.lock:
                shutil.rmtree(e.folder, ignore_errors=True)

    def close(self) -> None:
        with self._done:
            self._closed = True
        self._pool.shutdown(wait=True, cancel_futures=True)
        if self._tmp:
            self._tmp.cleanup()
