"""tools/smoke.py itself: it passes on a server that works, says what's wrong on one that doesn't, and tidies up."""

import sys
import threading
import unittest
from pathlib import Path

from test_api import SHOP
from test_auth import ENV, FakeProviders

from whoknows.accounts import Accounts
from whoknows.api import App, serve
from whoknows.auth import SignIn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import smoke  # noqa: E402


class SmokeTests(unittest.TestCase):
    def setUp(self):
        self.accounts = Accounts(":memory:")
        self.app = App(self.accounts, SignIn("https://whoknows.test", b"s" * 32, env=ENV, fetch=FakeProviders()),
                       "https://whoknows.test", source_for=lambda c: SHOP)
        people = (("9", "Pat Tester", "pat@example.com", "pat"), ("7", "Maya Chen", "maya@example.com", "mayac"))
        self.tokens = [self.accounts.new_session(self.accounts.sign_in("github", *p)["id"]) for p in people]
        self.server = serve(self.app, port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.said = []

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.app.close()
        self.accounts.close()

    def run_it(self, question="who knows the upload retry?", **options):
        return smoke.run(self.base, *self.tokens, "acme/shop", question, say=self.said.append, **options)

    def test_a_server_that_works_passes_and_nothing_is_left_behind(self):
        self.assertEqual(self.run_it(), 0, self.said)
        for table in ("teams", "members", "connections", "requests", "rules"):
            self.assertEqual(self.accounts._all(f"SELECT * FROM {table}"), [], table)
        self.assertEqual(self.run_it(delete_accounts=True), 0, self.said)
        self.assertEqual(self.accounts._all("SELECT * FROM users"), [])

    def test_a_wrong_answer_fails_says_which_and_still_tidies_up(self):
        self.assertEqual(self.run_it("who knows quantum gardening?"), 1)
        self.assertIn("nobody named Maya Chen", self.said[-1] if "WRONG" in self.said[-1] else "\n".join(self.said))
        self.assertEqual(self.accounts._all("SELECT * FROM teams"), [])


if __name__ == "__main__":
    unittest.main()
