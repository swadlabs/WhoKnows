"""tools/staging.py: `check` passes on a staging server that's right and says what's wrong on one that isn't, and
`repos` makes repos WhoKnows can answer from."""

import argparse
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from test_auth import ENV, FakeProviders

from whoknows.accounts import Accounts
from whoknows.api import App, serve
from whoknows.auth import SignIn
from whoknows.files import text_of
from whoknows.repo import LocalGit, build_team

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import smoke  # noqa: E402
import staging  # noqa: E402

WEB = "https://app.staging.test"
SLACK = {"SLACK_CLIENT_ID": "1.2", "SLACK_CLIENT_SECRET": "s", "SLACK_SIGNING_SECRET": "t"}


class CheckTests(unittest.TestCase):
    def server(self, client="staging-app", base=None, **options):
        """A real server on this machine, that thinks its address is `base` (its own, unless given)."""
        accounts = Accounts(":memory:")
        app = App(accounts, SignIn("http://x", b"s" * 32, env={**ENV, "WHOKNOWS_GITHUB_CLIENT_ID": client},
                                   fetch=FakeProviders()), "http://x", **options)
        server = serve(app, port=0)
        here = f"http://127.0.0.1:{server.server_address[1]}"
        app.signin.base_url = app.base_url = base or here
        threading.Thread(target=server.serve_forever, daemon=True).start()
        for close in (accounts.close, app.close, server.server_close, server.shutdown):
            self.addCleanup(close)
        return here

    def check(self, base, production, **options):
        said = []
        return staging.check(base, production=production, say=said.append, **options), "\n".join(said)

    def test_a_staging_server_set_up_right_passes(self):
        code, said = self.check(self.server(web=WEB), self.server("live-app"), web=WEB)
        self.assertEqual(code, 0, said)
        self.assertIn("its own GitHub sign-in app", said)
        self.assertIn("the web app may use it", said)

    def test_productions_apps_and_address_are_caught(self):
        live = self.server("live-app", slack_env=SLACK)
        code, said = self.check(self.server("live-app", base=live, slack_env=SLACK), live, web=WEB)
        self.assertEqual(code, 1)
        for words in ("production's GitHub sign-in app", "production's Slack app", "set WHOKNOWS_BASE_URL", "set WHOKNOWS_WEB_ORIGIN"):
            self.assertIn(words, said)
        self.assertIn("4 to fix", said)

    def test_production_itself_and_a_server_that_is_down_are_refused(self):
        live = self.server()
        self.assertEqual(self.check(live + "/", live)[0], 1)
        code, said = self.check("http://127.0.0.1:9", live)
        self.assertEqual(code, 1)
        self.assertIn("answered nothing", said)

    def test_says_so_when_production_cannot_be_reached_to_compare(self):
        code, said = self.check(self.server(), "http://127.0.0.1:9")
        self.assertEqual(code, 0, said)
        self.assertIn("couldn't reach production", said)


class RepoTests(unittest.TestCase):
    def test_both_accounts_have_their_own_work_in_both_repos(self):
        with tempfile.TemporaryDirectory() as folder:
            made = staging.repos(Path(folder), staging.account("maya:101"), staging.account("sam:202"))
            for repo in made:
                emails = {c["email"] for c in LocalGit(repo).commits(30)}
                self.assertEqual(emails, {"101+maya@users.noreply.github.com", "202+sam@users.noreply.github.com"})
                team = build_team(repo)
                self.assertEqual({p["name"] for p in team["people"]}, {"maya", "sam"})
                self.assertEqual(len(team["owned"]), 2)  # CODEOWNERS found both of them
            with self.assertRaises(SystemExit):  # never over what's there
                staging.repos(Path(folder), staging.account("maya:101"), staging.account("sam:202"))

    def test_smoke_passes_on_the_public_one(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = staging.repos(Path(folder), staging.account("maya:101"), staging.account("sam:202"))[0]
            accounts = Accounts(":memory:")
            app = App(accounts, SignIn("http://x", b"s" * 32, env=ENV, fetch=FakeProviders()), "http://x",
                      source_for=lambda c: LocalGit(repo))
            tokens = [accounts.new_session(accounts.sign_in("github", n, login, f"{n}+{login}@users.noreply.github.com", login)["id"])
                      for n, login in (("101", "maya"), ("202", "sam"))]
            server = serve(app, port=0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            said = []
            try:
                code = smoke.run(f"http://127.0.0.1:{server.server_address[1]}", *tokens, "acme/staging-public",
                                 staging.REPOS["staging-public"][1], say=said.append)
            finally:
                for close in (server.shutdown, server.server_close, app.close, accounts.close):
                    close()
            self.assertEqual(code, 0, said)

    def test_the_pdf_and_word_file_can_be_read(self):
        self.assertIn("works (once)", text_of("a.pdf", staging.pdf(["A link works (once)"])))
        self.assertIn("runs out", text_of("a.docx", staging.docx(["A link", "It runs out"])))

    def test_an_account_without_its_id_is_refused(self):
        for bad in ("maya", "maya:", "maya:x", "-maya:1", "a b:1"):
            with self.assertRaises(argparse.ArgumentTypeError):
                staging.account(bad)


if __name__ == "__main__":
    unittest.main()
