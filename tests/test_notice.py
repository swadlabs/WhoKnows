"""Telling each person once, before what WhoKnows reads changes, wherever they use it next."""

import unittest

from test_api import ENV, Browser, FakeProviders
from test_files import SHOP as SHOP_WITH_FILES

from whoknows.accounts import Accounts
from whoknows.api import App
from whoknows.auth import SignIn
from whoknows.msteams import answer_card
from whoknows.notice import FILES_FROM, NOTICE, notice
from whoknows.slack import answer_blocks


class NoticeTests(unittest.TestCase):
    def setUp(self):
        self.clock = FILES_FROM - 3600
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
        for _, _, team in self.app._built.values():
            team.close()
        self.accounts.close()

    def test_the_web_app_shows_it_until_got_it(self):
        self.assertEqual(self.maya.go("GET", "/api/me").body["notice"]["id"], NOTICE["id"])
        self.maya.go("POST", "/api/me/notice")
        self.assertNotIn("notice", self.maya.go("GET", "/api/me").body)

    def test_the_next_answer_carries_it_once(self):
        ask = lambda: self.maya.go("POST", f"{self.team}/ask", {"question": "which header does each retry send?"}).body
        self.assertEqual(ask()["notice"]["title"], NOTICE["title"])
        self.assertNotIn("notice", ask())
        self.assertNotIn("notice", self.maya.go("GET", "/api/me").body)

    def test_files_are_read_only_from_the_date_in_the_notice(self):
        before = self.app.team_agents(self.team_id)
        self.assertFalse(any(p.startswith("files/") for a in before.net.agents.values() for p in a.ws.files()))
        self.clock = FILES_FROM + 16 * 60  # past the date, and past REBUILD_AFTER
        after = self.app.team_agents(self.team_id)
        self.assertTrue(any(p.startswith("files/") for a in after.net.agents.values() for p in a.ws.files()))

    def test_deleting_an_account_forgets_it_was_told(self):
        me = self.maya.go("GET", "/api/me").body["user"]["id"]
        self.maya.go("POST", "/api/me/notice")
        self.maya.go("DELETE", "/api/me", {"confirm": "delete my account"})
        self.assertEqual(self.accounts._all("SELECT * FROM seen_notices WHERE user_id = ?", (me,)), [])


class ChatTests(unittest.TestCase):
    RESULT = {"asked": 2, "know": 0, "who": [], "quotes": [], "notified": 0, "waiting": [], "notice": notice({})}

    def test_slack_shows_it_under_the_answer_with_the_link(self):
        text = str(answer_blocks(self.RESULT))
        self.assertIn(NOTICE["title"], text)
        self.assertIn("swadlabs.github.io/WhoKnows/next/privacy/", text)

    def test_teams_shows_it_too(self):
        self.assertIn(NOTICE["title"], str(answer_card("q", self.RESULT)))

    def test_the_privacy_link_can_point_elsewhere(self):
        self.assertEqual(notice({"WHOKNOWS_PRIVACY_URL": "https://x.test/privacy"})["link"], "https://x.test/privacy")


if __name__ == "__main__":
    unittest.main()
