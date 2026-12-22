"""A copy of the accounts database, kept somewhere else, every night.

If the server's volume is lost, so is every account, team, rule and request.
So once a day the database is copied (safely, while it's in use), checked,
compressed, encrypted, and uploaded to a storage bucket: Cloudflare R2, or
anything else that speaks S3. Then it's read back from the bucket and compared,
because a backup nobody has read isn't one. Copies older than DAYS are deleted,
but never the newest.

It's encrypted with a key made from WHOKNOWS_SECRET before it leaves, so the
bucket alone gives no one anything. That also means a backup is useless without
that secret: keep a copy of it somewhere that isn't the server.

    WHOKNOWS_BACKUP_URL=https://<account id>.r2.cloudflarestorage.com
    WHOKNOWS_BACKUP_BUCKET=whoknows-backups
    WHOKNOWS_BACKUP_KEY_ID=... WHOKNOWS_BACKUP_KEY_SECRET=...
    WHOKNOWS_BACKUP_REGION=auto       optional: "auto" for R2, the bucket's region elsewhere
    WHOKNOWS_BACKUP_DAYS=14           optional: how long copies are kept

    python3 -m whoknows.backup now                   make one now
    python3 -m whoknows.backup list                  what's in the bucket
    python3 -m whoknows.backup check                 a restore drill: open the newest copy and count what's in it
    python3 -m whoknows.backup restore NEW_FILE      write the newest copy to NEW_FILE (never over a file that exists)
    python3 -m whoknows.backup restore NEW_FILE NAME a certain one, from the list

Without the first four settings, backups are off.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import hmac
import os
import re
import sqlite3
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

EVERY = 24 * 3600
RETRY = 3600          # after one that failed
LATE = 36 * 3600      # /api/health says so when the newest copy is older than this
DAYS = 14
NAME = re.compile(r"accounts-(\d{8}T\d{6}Z)\.db\.gz\.enc")
COUNTED = ("users", "teams", "members", "connections", "rules", "requests")


class BackupError(RuntimeError):
    pass


def _http(method: str, url: str, headers: dict, data: bytes) -> tuple[int, bytes]:
    try:
        request = urllib.request.Request(url, data or None, headers, method=method)
        with urllib.request.urlopen(request, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except OSError as e:
        raise BackupError(f"couldn't reach the bucket ({type(e).__name__})") from None


class Bucket:
    """The four things a backup needs from S3, signed the way S3 wants (AWS Signature Version 4)."""

    def __init__(self, url: str, bucket: str, key_id: str, secret: str, region: str = "auto", http=None, now=time.time):
        parts = urllib.parse.urlsplit(url.rstrip("/"))
        if parts.scheme != "https" and parts.hostname not in ("localhost", "127.0.0.1"):
            raise BackupError("WHOKNOWS_BACKUP_URL should start with https://")
        self.base, self.host = f"{parts.scheme}://{parts.netloc}", parts.netloc
        self.bucket, self.key_id, self.secret, self.region = bucket, key_id, secret, region
        self.http, self.now = http or _http, now

    def sign(self, method: str, path: str, query: dict, headers: dict, body_hash: str) -> dict:
        at = datetime.fromtimestamp(self.now(), timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        headers = {**headers, "host": self.host, "x-amz-content-sha256": body_hash, "x-amz-date": at}
        names = ";".join(sorted(headers))
        listed = "".join(f"{k}:{headers[k]}\n" for k in sorted(headers))
        request = "\n".join((method, path, _query(query), listed, names, body_hash))
        scope = f"{at[:8]}/{self.region}/s3/aws4_request"
        to_sign = "\n".join(("AWS4-HMAC-SHA256", at, scope, hashlib.sha256(request.encode()).hexdigest()))
        key = f"AWS4{self.secret}".encode()
        for part in (at[:8], self.region, "s3", "aws4_request"):
            key = hmac.new(key, part.encode(), hashlib.sha256).digest()
        signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
        return {**headers, "authorization": f"AWS4-HMAC-SHA256 Credential={self.key_id}/{scope},"
                                            f"SignedHeaders={names},Signature={signature}"}

    def _call(self, method: str, name: str = "", query: dict | None = None, body: bytes = b"") -> bytes:
        path = urllib.parse.quote(f"/{self.bucket}" + (f"/{name}" if name else ""))
        headers = self.sign(method, path, query or {}, {}, hashlib.sha256(body).hexdigest())
        headers.pop("host")  # urllib sends it itself, and would call the body a web form if we didn't say
        headers["content-type"] = "application/octet-stream"
        url = f"{self.base}{path}" + (f"?{_query(query)}" if query else "")
        status, said = self.http(method, url, headers, body)
        if status >= 300:
            code = re.search(rb"<Code>(\w+)</Code>", said or b"")
            raise BackupError(f"the bucket said {status}" + (f" ({code.group(1).decode()})" if code else ""))
        return said

    def put(self, name: str, body: bytes) -> None:
        self._call("PUT", name, body=body)

    def get(self, name: str) -> bytes:
        return self._call("GET", name)

    def delete(self, name: str) -> None:
        self._call("DELETE", name)

    def names(self) -> list[str]:
        """Our backups in the bucket, oldest first. Anything else in there is never touched."""
        said = self._call("GET", query={"list-type": "2", "prefix": "accounts-"}).decode("utf-8", "replace")
        return sorted(k for k in re.findall(r"<Key>([^<]+)</Key>", said) if NAME.fullmatch(k))


def _query(query: dict) -> str:
    return "&".join(f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(str(v), safe='-_.~')}"
                    for k, v in sorted(query.items()))


def _fernet(secret: bytes):
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"whoknows database backups").derive(secret)
    return Fernet(base64.urlsafe_b64encode(key))


def made_at(name: str) -> float:
    return datetime.strptime(NAME.fullmatch(name).group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()


def look_inside(path) -> dict:
    """How many of each thing a database file has. Raises BackupError when it's damaged or not ours."""
    db = sqlite3.connect(f"file:{urllib.parse.quote(str(path))}?mode=ro", uri=True)
    try:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise BackupError("the copy is damaged")
        return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in COUNTED}
    except sqlite3.DatabaseError as e:
        raise BackupError(f"that isn't a WhoKnows database ({e})") from None
    finally:
        db.close()


class Backups:
    def __init__(self, bucket: Bucket, secret: bytes, days: int = DAYS, now=time.time):
        self.bucket, self.days, self.now = bucket, days, now
        self._fernet = _fernet(secret)
        self.newest: float | None = None  # when the newest good copy was made; None until we've looked
        self._next = 0.0

    def make(self, copy_to) -> str:
        """One backup. `copy_to(path)` writes a copy of the live database there (accounts.Accounts.copy_to)."""
        with tempfile.TemporaryDirectory(prefix="whoknows-backup-") as folder:
            path = Path(folder) / "copy.db"
            copy_to(path)
            look_inside(path)
            plain = path.read_bytes()
        name = f"accounts-{datetime.fromtimestamp(self.now(), timezone.utc):%Y%m%dT%H%M%SZ}.db.gz.enc"
        self.bucket.put(name, self._fernet.encrypt(gzip.compress(plain)))
        try:
            whole = self.open(name) == plain
        except BackupError:
            whole = False
        if not whole:  # and it mustn't be what a restore picks as the newest
            self.bucket.delete(name)
            raise BackupError("what came back from the bucket isn't what went in")
        self.newest = made_at(name)
        for old in self.bucket.names()[:-1]:
            if made_at(old) < self.now() - self.days * 86400:
                self.bucket.delete(old)
        return name

    def open(self, name: str) -> bytes:
        from cryptography.fernet import InvalidToken
        try:
            return gzip.decompress(self._fernet.decrypt(self.bucket.get(name)))
        except (InvalidToken, OSError, EOFError):
            raise BackupError(f"{name} was made with another WHOKNOWS_SECRET, or is damaged") from None

    def restore(self, to, name: str | None = None) -> tuple[str, dict]:
        """Write a backup (the newest, unless named) to a new file, and say what's in it."""
        names = self.bucket.names()
        name = name or (names[-1] if names else None)
        if name not in names:
            raise BackupError("there's no backup by that name" if name else "there are no backups yet")
        plain = self.open(name)
        fd = os.open(to, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # never over a file that's there
        with os.fdopen(fd, "wb") as f:
            f.write(plain)
        return name, look_inside(to)

    def tick(self, copy_to) -> str | None:
        """Called every minute: makes a backup when the newest is a day old. A restart asks the bucket when that was."""
        if self.now() < self._next:
            return None
        self._next = self.now() + RETRY
        if self.newest is None:
            names = self.bucket.names()
            self.newest = made_at(names[-1]) if names else 0.0
        if self.now() - self.newest < EVERY:
            self._next = self.newest + EVERY
            return None
        name = self.make(copy_to)
        self._next = self.newest + EVERY
        return name

    def late(self) -> bool:
        """No good copy lately, or none at all though we've tried: a wrong key or bucket name must not look fine."""
        return self._next > 0 and (self.newest is None or self.now() - self.newest > LATE)


def from_env(env=None) -> Backups | None:
    """Backups as the environment sets them up, or None when they're off. Half set up is an error, not off."""
    env = os.environ if env is None else env
    names = [f"WHOKNOWS_BACKUP_{n}" for n in ("URL", "BUCKET", "KEY_ID", "KEY_SECRET")]
    values = [env.get(n, "").strip() for n in names]
    if not any(values):
        return None
    if not all(values):
        raise BackupError("backups are half set up; missing " + ", ".join(n for n, v in zip(names, values) if not v))
    if len(env.get("WHOKNOWS_SECRET", "")) < 32:
        raise BackupError("backups need WHOKNOWS_SECRET, the same one the server has")
    try:
        days = max(1, int(env.get("WHOKNOWS_BACKUP_DAYS") or DAYS))
    except ValueError:
        raise BackupError("WHOKNOWS_BACKUP_DAYS should be a number of days") from None
    bucket = Bucket(*values, region=env.get("WHOKNOWS_BACKUP_REGION", "").strip() or "auto")
    return Backups(bucket, env["WHOKNOWS_SECRET"].encode(), days)


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    said = lambda counts: ", ".join(f"{n} {t}" for t, n in counts.items())
    try:
        backups = from_env()
        if backups is None:
            raise BackupError("backups aren't set up (docs/hosting.md, Backups)")
        if args == ["now"]:
            from .accounts import Accounts
            accounts = Accounts(os.environ.get("WHOKNOWS_ACCOUNTS_DB", "data/accounts.db"))
            print(f"Made {backups.make(accounts.copy_to)}, and read it back.")
        elif args == ["list"]:
            print("\n".join(backups.bucket.names()) or "Nothing there yet.")
        elif args == ["check"]:
            with tempfile.TemporaryDirectory(prefix="whoknows-backup-") as folder:
                name, counts = backups.restore(Path(folder) / "drill.db")
            print(f"{name} opens and has {said(counts)}.")
        elif args[:1] == ["restore"] and len(args) in (2, 3):
            name, counts = backups.restore(*args[1:])
            print(f"Wrote {name} to {args[1]}: {said(counts)}.")
        else:
            print(__doc__.split("\n\n")[-2])
            return 2
    except FileExistsError:
        print(f"{args[1]} is already there. Restore to a new file, then swap them.", file=sys.stderr)
        return 1
    except BackupError as e:
        print(f"No: {e}.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
