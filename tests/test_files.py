"""Reading the text of a repo's files, and quoting the person who made most of the changes to each one.

A file goes to one person: whoever made the most commits to it, ties to whoever changed it last. Its text sits
in that person's agent's workspace under files/, under the same sharing rules as their commit messages. Keys,
credentials and anything that isn't text are never read.
"""

import base64
import io
import os
import subprocess
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from whoknows import files
from whoknows.members import MemberTeam
from whoknows.repo import RepoTeam, build_team
from whoknows.sources import GitHub, LocalGit

NOW = time.time()

CACHE = '"""The search cache."""\n\n# Results live in Redis for 60 seconds, then the next search recomputes them.\nTTL = 60\n'
RETRY = "Charges are retried three times.\nEach retry sends the same Idempotency-Key header.\n"
ENV = "STRIPE_KEY=sk_live_abc123\n"


def make_repo(root: Path) -> Path:
    repo = root / "repo"
    repo.mkdir()
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}

    def commit(name, email, hours, subject, changes):
        for rel, data in changes.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_bytes(data if isinstance(data, bytes) else data.encode())
        when = time.strftime("%Y-%m-%dT%H:%M:%S+0000", time.gmtime(NOW - hours * 3600))
        for args in (["add", "-A"], ["commit", "-q", "-m", subject]):
            subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                           env={**env, "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": when,
                                "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email, "GIT_COMMITTER_DATE": when})

    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True, env=env)
    commit("Sam Okafor", "sam@example.com", 50, "Add a search cache", {"search/cache.py": CACHE})
    commit("Priya Nair", "priya@example.com", 40, "Tweak cache imports", {"search/cache.py": CACHE + "\n"})
    commit("Sam Okafor", "sam@example.com", 30, "Tidy the cache", {"search/cache.py": CACHE + "\n\n"})
    commit("Priya Nair", "priya@example.com", 20, "Write down how charges retry",
           {"docs/payments.md": RETRY, ".env": ENV, "logo.png": b"\x89PNG\r\n\x1a\n\x00\x00"})
    commit("Elena Petrova", "elena@example.com", 10, "Add the returns policy", {"docs/returns-policy.pdf": pdf(
        "Refunds take five business days after the book is back")})
    return repo


class TextTests(unittest.TestCase):
    def test_only_text_is_kept(self):
        self.assertEqual(files.text_of("a.py", b"x = 1\r\n"), "x = 1\n")
        self.assertIsNone(files.text_of("a.py", b"x\x00y"))           # binary, whatever its name
        self.assertIsNone(files.text_of("a.txt", "é".encode("latin-1")))  # not UTF-8
        self.assertIsNone(files.text_of("a.py", b"  \n"))              # nothing in it
        self.assertIsNone(files.text_of("logo.png", b"text"))           # a picture by its name

    def test_secrets_and_lockfiles_are_never_read(self):
        for path in [".env", "config/.env.local", "deploy/id_rsa", "certs/server.pem", "package-lock.json",
                     "web/app.min.js", "poetry.lock"]:
            self.assertFalse(files.wanted(path), path)
        self.assertIsNone(files.text_of(".env", ENV.encode()))

    def test_big_files_are_skipped_and_long_ones_cut(self):
        self.assertFalse(files.wanted("dump.json", files.MAX_BYTES + 1))
        self.assertEqual(len(files.text_of("a.md", b"a" * (files.MAX_TEXT + 10))), files.MAX_TEXT)

    def test_at_most_max_files_in_the_order_given(self):
        paths = [f"f{i}.py" for i in range(files.MAX_FILES + 5)]
        self.assertEqual(files.pick([".env"] + paths), paths[:files.MAX_FILES])


def pdf(text: str) -> bytes:
    """A one-page PDF with this line of text, written by hand: what any PDF maker would give, much smaller."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, at = io.BytesIO(b"%PDF-1.4\n"), []
    out.seek(0, 2)
    for n, body in enumerate(objs, 1):
        at.append(out.tell())
        out.write(b"%d 0 obj\n" % n + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % a for a in at))
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref))
    return out.getvalue()


def docx(*paragraphs: str) -> bytes:
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{p}</w:t></w:r></w:p>' for p in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org'
                                        f'/wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>')
    return buf.getvalue()


class DocumentTests(unittest.TestCase):
    def test_a_pdf_gives_its_text(self):
        self.assertIn("Refunds take five business days", files.text_of("policy.pdf", pdf("Refunds take five business days")))

    def test_a_word_file_gives_its_paragraphs(self):
        self.assertEqual(files.text_of("Onboarding.DOCX", docx("Ask Priya for VPN access.", "R&amp;D sits upstairs.")),
                         "Ask Priya for VPN access.\nR&D sits upstairs.")

    def test_a_broken_or_fake_document_is_just_not_read(self):
        self.assertIsNone(files.text_of("a.pdf", b"%PDF-1.4 nothing else"))
        self.assertIsNone(files.text_of("a.docx", b"not a zip"))
        self.assertIsNone(files.text_of("a.docx", docx()))

    def test_documents_may_be_bigger_than_code_but_not_without_limit(self):
        self.assertTrue(files.wanted("a.pdf", files.MAX_BYTES * 10))
        self.assertFalse(files.wanted("a.pdf", files.MAX_DOC + 1))
        self.assertFalse(files.wanted("a.doc"))  # the old binary Word format isn't read


class LocalRepoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.repo = make_repo(Path(cls._tmp.name))
        cls.team = RepoTeam(cls.repo, now=NOW)

    @classmethod
    def tearDownClass(cls):
        cls.team.close()
        cls._tmp.cleanup()

    def test_local_git_reads_text_at_head_and_nothing_private(self):
        got = LocalGit(self.repo).files(["search/cache.py", ".env", "logo.png", "gone.py"])
        self.assertEqual(got, {"search/cache.py": CACHE + "\n\n"})

    def test_a_file_goes_to_whoever_made_most_of_its_changes(self):
        texts = build_team(LocalGit(self.repo), now=NOW)["texts"]
        by_name = {p["name"]: texts[p["id"]] for p in build_team(LocalGit(self.repo), now=NOW)["people"]}
        self.assertEqual(set(by_name["Sam Okafor"]), {"search/cache.py"})  # 2 of its 3 changes
        self.assertEqual(set(by_name["Priya Nair"]), {"docs/payments.md"})

    def test_the_answer_is_quoted_from_the_file_and_says_which(self):
        r = self.team.ask("how long does the search cache keep results?")
        self.assertEqual(r["who"][0]["person"], "Sam Okafor")
        quote = next(q for q in r["quotes"] if q["from"] == "search/cache.py")
        self.assertIn("60 seconds", quote["text"])

    def test_words_only_in_a_file_still_find_its_person(self):
        r = self.team.ask("who knows about the Idempotency-Key header?")  # no commit message says it
        self.assertEqual(r["who"][0]["person"], "Priya Nair")
        self.assertEqual(r["quotes"][0]["from"], "docs/payments.md")

    def test_a_pdf_in_the_repo_is_quoted_too(self):
        r = self.team.ask("how many days do refunds take?")
        self.assertEqual(r["who"][0]["person"], "Elena Petrova")
        self.assertEqual(r["quotes"][0]["from"], "docs/returns-policy.pdf")
        self.assertIn("five business days", r["quotes"][0]["text"])

    def test_a_committed_secret_is_never_quoted(self):
        r = self.team.ask("what is the STRIPE_KEY?")
        self.assertNotIn("sk_live", str(r))


class FakeGitHub:
    """GitHub's repo, tree and blob answers, for the files in BLOBS."""

    BLOBS = {"search/cache.py": CACHE.encode(), "logo.png": b"\x89PNG", "big.json": b"{}"}

    def __init__(self, limit_after=None):
        self.calls, self.limit_after = [], limit_after

    def __call__(self, url, headers):
        path = url.split("/repos/acme/shop", 1)[1].split("?", 1)[0]
        self.calls.append(path)
        if path == "":
            return 200, {}, {"default_branch": "main"}
        if path == "/git/trees/main":
            return 200, {}, {"tree": [{"path": p, "type": "blob", "sha": p.replace("/", "_"),
                                       "size": 10 ** 6 if p == "big.json" else len(b)} for p, b in self.BLOBS.items()]}
        if path.startswith("/git/blobs/"):
            if self.limit_after is not None and sum(c.startswith("/git/blobs/") for c in self.calls) > self.limit_after:
                return 403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700000000"}, {"message": "rate"}
            p = path.rsplit("/", 1)[1].replace("_", "/")
            return 200, {}, {"encoding": "base64", "content": base64.b64encode(self.BLOBS[p]).decode()}
        return 404, {}, {"message": "Not Found"}


class GitHubTests(unittest.TestCase):
    def test_reads_text_blobs_and_skips_the_rest_without_asking_for_them(self):
        fetch = FakeGitHub()
        got = GitHub("acme/shop", fetch=fetch).files(["search/cache.py", "logo.png", "big.json", "missing.md"])
        self.assertEqual(got, {"search/cache.py": CACHE})
        self.assertEqual([c for c in fetch.calls if c.startswith("/git/blobs/")], ["/git/blobs/search_cache.py"])

    def test_a_rate_limit_keeps_what_was_read(self):
        fetch = FakeGitHub(limit_after=0)
        self.assertEqual(GitHub("acme/shop", fetch=fetch).files(["search/cache.py"]), {})

    def test_no_repo_means_no_files_not_an_error(self):
        self.assertEqual(GitHub("acme/gone", fetch=lambda u, h: (404, {}, {"message": "Not Found"})).files(["a.py"]), {})


class Source:
    def __init__(self, name, commits, texts):
        self.name, self._commits, self._texts = name, commits, texts

    def commits(self, days=1825, max_commits=None):
        return self._commits

    def codeowners(self):
        return []

    def files(self, paths):
        return {p: self._texts[p] for p in paths if p in self._texts}


SHOP = Source("shop", [{"sha": "a1", "name": "Maya Chen", "email": "maya@example.com", "login": "", "at": NOW - 3600,
                        "subject": "Add retries", "body": "", "files": ["docs/payments.md"]}],
              {"docs/payments.md": RETRY})
MAYA = {"id": "u_maya", "name": "Maya Chen", "logins": set(), "emails": {"maya@example.com"}}
LEE = {"id": "u_lee", "name": "Lee Park", "logins": set(), "emails": {"lee@example.com"}}


class MemberFilesTests(unittest.TestCase):
    def setUp(self):
        self.team = MemberTeam([MAYA, LEE], [SHOP], now=NOW)

    def tearDown(self):
        self.team.close()

    def test_shared_files_are_quoted(self):
        r = self.team.ask("u_lee", "which header does each retry send?")
        self.assertEqual(r["quotes"][0]["from"], "docs/payments.md")
        self.assertIn("Idempotency-Key", r["quotes"][0]["text"])

    def test_ask_first_holds_files_like_notes(self):
        r = self.team.ask("u_lee", "which header does each retry send?", rules={"u_maya": {"*": "ask"}})
        self.assertEqual(r["quotes"], [])
        self.assertEqual(r["held"][0]["path"], "files/docs/payments.md")


if __name__ == "__main__":
    unittest.main()
