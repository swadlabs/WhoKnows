"""Backups: signed as S3 wants, encrypted, read back, kept for two weeks, and really restorable."""

import hashlib

import tempfile
import unittest
import urllib.parse
from pathlib import Path

from whoknows.accounts import Accounts
from whoknows.backup import EVERY, LATE, BackupError, Backups, Bucket, from_env, made_at

SECRET = b"s" * 32


class FakeS3:
    def __init__(self):
        self.objects, self.down, self.garble = {"someone-elses-file.txt": b"hands off"}, False, False

    def __call__(self, method, url, headers, data):
        if self.down:
            return 503, b"<Error><Code>SlowDown</Code></Error>"
        assert headers["authorization"].startswith("AWS4-HMAC-SHA256 Credential=id/")
        path = urllib.parse.urlsplit(url)
        name = path.path.removeprefix("/backups").lstrip("/")
        if method == "PUT":
            assert headers["x-amz-content-sha256"] == hashlib.sha256(data).hexdigest()
            self.objects[name] = data[:-9] if self.garble else data
        elif method == "DELETE":
            self.objects.pop(name)
        elif not name:
            return 200, "".join(f"<Contents><Key>{k}</Key></Contents>" for k in self.objects).encode()
        else:
            return (200, self.objects[name]) if name in self.objects else (404, b"<Error><Code>NoSuchKey</Code></Error>")
        return 200, b""


class BackupTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name)
        self.clock = 1797929000.0
        self.accounts = Accounts(self.folder / "accounts.db")
        maya = self.accounts.sign_in("github", "1", "Maya Chen", "maya@example.com", "mayac")["id"]
        self.team = self.accounts.create_team(maya, "Shop")["id"]
        self.accounts.set_sharing(self.team, maya, "ask")
        self.maya, self.s3 = maya, FakeS3()
        self.backups = self.new()

    def new(self, secret=SECRET):
        now = lambda: self.clock
        return Backups(Bucket("https://r2.example", "backups", "id", "key", http=self.s3, now=now), secret, now=now)

    def tearDown(self):
        self.accounts.close()
        self._tmp.cleanup()

    def test_a_restore_brings_back_the_team_and_its_rules(self):
        self.backups.make(self.accounts.copy_to)
        self.accounts._do("DELETE FROM rules")
        name, counts = self.backups.restore(self.folder / "back.db")
        self.assertEqual((counts["users"], counts["teams"], counts["rules"]), (1, 1, 1))
        back = Accounts(self.folder / "back.db")
        self.assertEqual(back.team(self.team)["name"], "Shop")
        self.assertEqual(back.sharing(self.team, self.maya)["default"], "ask")
        back.close()

    def test_the_bucket_never_sees_anything_readable(self):
        name = self.backups.make(self.accounts.copy_to)
        for word in (b"maya", b"Shop", b"SQLite"):
            self.assertNotIn(word, self.s3.objects[name])
        with self.assertRaises(BackupError):
            self.new(b"another secret, also 32 characters").open(name)

    def test_one_that_doesnt_come_back_whole_doesnt_count(self):
        self.s3.garble = True
        with self.assertRaises(BackupError):
            self.backups.make(self.accounts.copy_to)
        self.assertEqual(list(self.s3.objects), ["someone-elses-file.txt"])
        self.assertIsNone(self.backups.newest)

    def test_once_a_day_also_across_restarts(self):
        self.assertTrue(self.backups.tick(self.accounts.copy_to))
        self.clock += 3600
        self.assertIsNone(self.backups.tick(self.accounts.copy_to))
        self.assertIsNone(self.new().tick(self.accounts.copy_to))  # a restart asks the bucket, and it's recent
        self.clock += EVERY
        self.assertTrue(self.backups.tick(self.accounts.copy_to))

    def test_a_bucket_thats_down_is_tried_again_in_an_hour_and_health_says_late(self):
        self.backups.tick(self.accounts.copy_to)
        self.clock += EVERY + 1
        self.s3.down = True
        with self.assertRaises(BackupError) as caught:
            self.backups.tick(self.accounts.copy_to)
        self.assertIn("SlowDown", str(caught.exception))
        self.assertIsNone(self.backups.tick(self.accounts.copy_to))  # not every minute
        self.assertFalse(self.backups.late())
        self.clock += LATE
        self.assertTrue(self.backups.late())
        self.s3.down = False
        self.assertTrue(self.backups.tick(self.accounts.copy_to))
        self.assertFalse(self.backups.late())

    def test_backups_that_never_worked_dont_look_fine(self):
        self.s3.down = True
        with self.assertRaises(BackupError):
            self.backups.tick(self.accounts.copy_to)
        self.assertTrue(self.backups.late())

    def test_old_copies_go_the_newest_stays_and_other_files_arent_touched(self):
        for _ in range(20):
            self.backups.make(self.accounts.copy_to)
            self.clock += EVERY
        names = self.backups.bucket.names()
        self.assertEqual(len(names), 15)
        self.assertGreaterEqual(made_at(names[0]), self.clock - EVERY - 14 * 86400)
        self.clock += 90 * 86400
        self.assertEqual(self.new().bucket.names(), names)  # looking deletes nothing
        self.assertIn("someone-elses-file.txt", self.s3.objects)

    def test_restoring_never_writes_over_a_file(self):
        self.backups.make(self.accounts.copy_to)
        with self.assertRaises(FileExistsError):
            self.backups.restore(self.folder / "accounts.db")

    def test_half_set_up_is_an_error_not_off(self):
        self.assertIsNone(from_env({}))
        with self.assertRaises(BackupError) as caught:
            from_env({"WHOKNOWS_BACKUP_URL": "https://r2.example", "WHOKNOWS_SECRET": "s" * 32})
        self.assertIn("WHOKNOWS_BACKUP_BUCKET", str(caught.exception))
        with self.assertRaises(BackupError):
            Bucket("http://r2.example", "b", "id", "key")

    def test_signing_matches_amazons_own_example(self):
        """The worked GET example in the S3 docs for Signature Version 4."""
        bucket = Bucket("https://examplebucket.s3.amazonaws.com", "", "AKIAIOSFODNN7EXAMPLE",
                        "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "us-east-1", now=lambda: 1369353600)
        signed = bucket.sign("GET", "/test.txt", {}, {"range": "bytes=0-9"}, hashlib.sha256(b"").hexdigest())
        self.assertTrue(signed["authorization"].endswith(
            "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"), signed["authorization"])


if __name__ == "__main__":
    unittest.main()
