"""Telling each person once, before what WhoKnows reads changes, wherever they use it next."""

import unittest

from test_api import ENV, Browser, FakeProviders
from test_files import SHOP as SHOP_WITH_FILES

from whoknows.accounts import Accounts
from whoknows.api import App
from whoknows.auth import SignIn
from whoknows.msteams import answer_card
from whoknows.notice import ID, TEXT, notice, start_after, VOTES_ID
from whoknows.slack import answer_blocks


class NoticeTests(unittest.TestCase):
    def setUp(self):
        self.clock = 1797836400.0  # Monday, December 21, 2026, midnight in Arizona
        self.accounts = Accounts(":memory:")
        signin = SignIn("https://whoknows.test", b"s" * 32, env=ENV, fetch=FakeProviders())
        self.app = App(self.accounts, signin, "https://whoknows.test", source_for=lambda c: SHOP_WITH_FILES,
                       now=lambda: self.clock)
        self.maya = Browser(self.app)
        self.maya.sign_in("github")
        team = self.maya.go("POST", "/api/teams", {"name": "Shop"}).body["id"]
        self.maya.go("POST", f"/api/teams/{team}/connections", {"repo": "acme/shop"})
        self.team, self.team_id = f"/api/teams/{team}", team

    def tearDown(self):
        self.app.close()
        self.accounts.close()

    def test_the_web_app_shows_it_until_got_it(self):
        shown = self.maya.go("GET", "/api/me").body["notice"]
        self.assertEqual(shown["id"], ID)
        self.assertEqual(shown["title"], "What's changing on December 29, 2026")
        self.maya.go("POST", "/api/me/notice")
        self.assertEqual(self.maya.go("GET", "/api/me").body["notice"]["id"], VOTES_ID)
        self.maya.go("POST", "/api/me/notice")
        self.assertNotIn("notice", self.maya.go("GET", "/api/me").body)

    def test_the_next_answer_carries_it_once(self):
        ask = lambda: self.maya.go("POST", f"{self.team}/ask", {"question": "which header does each retry send?"}).body
        self.assertEqual(ask()["notice"]["text"], TEXT)
        self.assertEqual(ask()["notice"]["id"], VOTES_ID)
        self.assertNotIn("notice", ask())
        self.assertNotIn("notice", self.maya.go("GET", "/api/me").body)

    def test_files_are_read_only_from_the_date_in_the_notice(self):
        before = self.app.team_agents(self.team_id)
        self.assertFalse(any(p.startswith("files/") for a in before.net.agents.values() for p in a.ws.files()))
        self.clock = self.app.files_from + 16 * 60  # past the date, and time to read again
        self.app.team_agents(self.team_id)  # asks for it; answered by the agents there are
        self.app.reader.settle()
        after = self.app.team_agents(self.team_id)
        self.assertTrue(any(p.startswith("files/") for a in after.net.agents.values() for p in a.ws.files()))

    def test_the_day_is_picked_once_and_kept(self):
        self.assertGreaterEqual(self.app.files_from - self.clock, 7 * 24 * 3600)
        self.clock += 30 * 24 * 3600  # a restart a month later keeps the same day
        again = App(self.accounts, self.app.signin, "https://whoknows.test", now=lambda: self.clock)
        self.addCleanup(again.close)
        self.assertEqual(again.files_from, self.app.files_from)

    def test_new_words_are_a_new_notice(self):
        import whoknows.notice as n
        self.assertNotEqual(ID, "files-" + n.hashlib.sha256((n.TITLE + TEXT + " More.").encode()).hexdigest()[:10])

    def test_deleting_an_account_forgets_it_was_told(self):
        me = self.maya.go("GET", "/api/me").body["user"]["id"]
        self.maya.go("POST", "/api/me/notice")
        self.maya.go("DELETE", "/api/me", {"confirm": "delete my account"})
        self.assertEqual(self.accounts._all("SELECT * FROM seen_notices WHERE user_id = ?", (me,)), [])


class ChatTests(unittest.TestCase):
    RESULT = {"asked": 2, "know": 0, "who": [],
                  "sure": "nobody", "headline": "Nobody's agent knows of anyone working on that yet.", "quotes": [], "notified": 0, "waiting": [],
              "notice": notice(start_after(0), {})}

    def test_slack_shows_it_under_the_answer_with_the_link(self):
        text = str(answer_blocks(self.RESULT))
        self.assertIn("What's changing on January 9, 1970", text)
        self.assertIn("swadlabs.github.io/WhoKnows/next/privacy/", text)

    def test_teams_shows_it_too(self):
        self.assertIn("What's changing on January 9, 1970", str(answer_card("q", self.RESULT)))

    def test_the_privacy_link_can_point_elsewhere(self):
        self.assertEqual(notice(0, {"WHOKNOWS_PRIVACY_URL": "https://x.test/privacy"})["link"], "https://x.test/privacy")


if __name__ == "__main__":
    unittest.main()
