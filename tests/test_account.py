"""Your own account: deleting it, joining your Slack account to your web one and splitting them again,
and the Slack tokens kept sealed at rest."""

import json
import sqlite3
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from test_api import Browser
from test_auth import ENV, FakeProviders
from test_members import SHOP
from test_slack import SLACK, FakeSlack, signed

from whoknows.accounts import AccountError, Accounts
from whoknows.api import App
from whoknows.auth import SignIn
from whoknows.notify import LogMailer
from whoknows.seal import Seal

APP_URL = "https://app.example.com/app/"


class SealTests(unittest.TestCase):
    def test_a_token_is_stored_sealed_and_comes_back_the_same(self):
        seal = Seal(b"s" * 32)
        stored = seal.close("xoxb-secret-token")
        self.assertTrue(stored.startswith("enc1:"))
        self.assertNotIn("xoxb", stored)
        self.assertEqual(seal.open(stored), "xoxb-secret-token")
        self.assertIsNone(Seal(b"t" * 32).open(stored))  # another server's secret can't open it
        self.assertEqual(seal.open("plain-from-before"), "plain-from-before")
        self.assertIsNone(seal.close(None))

    def test_the_database_file_never_holds_the_token(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "accounts.db"
            accounts = Accounts(path, seal=Seal(b"s" * 32))
            maya = accounts.sign_in("slack", "T1:U1", "Maya Chen", "maya@example.com")
            accounts.save_slack_workspace("T1", "Acme", "xoxb-secret-token", maya["id"])
            self.assertEqual(accounts.slack_workspace("T1")["bot_token"], "xoxb-secret-token")
            accounts.close()
            raw = sqlite3.connect(path).execute("SELECT bot_token FROM slack_workspaces").fetchone()[0]
            self.assertNotIn("xoxb", raw)

    def test_tokens_saved_before_sealing_get_sealed_on_start(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "accounts.db"
            plain = Accounts(path)
            maya = plain.sign_in("slack", "T1:U1", "Maya Chen")
            plain.save_slack_workspace("T1", "Acme", "xoxb-old", maya["id"])
            plain.close()
            sealed = Accounts(path, seal=Seal(b"s" * 32))
            self.assertEqual(sealed.slack_workspace("T1")["bot_token"], "xoxb-old")
            sealed.close()
            self.assertNotIn("xoxb", sqlite3.connect(path).execute("SELECT bot_token FROM slack_workspaces").fetchone()[0])


class DeleteTests(unittest.TestCase):
    def setUp(self):
        self.accounts = Accounts(":memory:")
        self.maya = self.accounts.sign_in("github", "1", "Maya Chen", "maya@example.com", "mayac")
        self.sam = self.accounts.sign_in("google", "2", "Sam Ortiz", "sam@example.com")

    def tearDown(self):
        self.accounts.close()

    def test_deleting_takes_everything_about_you(self):
        shop = self.accounts.create_team(self.maya["id"], "Shop")["id"]
        self.accounts.join(self.accounts.invite(shop, self.maya["id"])["code"], self.sam["id"])
        self.accounts.set_note(shop, self.maya["id"], "I own uploads")
        self.accounts.set_sharing(shop, self.maya["id"], "ask")
        self.accounts.hold(shop, self.maya["id"], self.sam["id"], "q", "notes/commits.md", "words")
        self.accounts.new_session(self.maya["id"])
        gone = self.accounts.delete_user(self.maya["id"])
        self.assertEqual(gone["passed_on"], [{"team": "Shop", "to": "Sam Ortiz"}])
        self.assertIsNone(self.accounts.user(self.maya["id"]))
        self.assertIsNone(self.accounts.user_by_identity("github", "1"))
        self.assertEqual(self.accounts.role(shop, self.sam["id"]), "owner")
        self.assertEqual(self.accounts.notes(shop), {})
        self.assertEqual(self.accounts.rules(shop), {})
        self.assertEqual(self.accounts.requests(shop, self.sam["id"])["yours"], [])
        for table in ("sessions", "identities", "notes", "rules", "requests", "members"):
            rows = self.accounts._all(f"SELECT * FROM {table}")
            self.assertFalse(any(self.maya["id"] in json.dumps(r) for r in rows), table)

    def test_a_team_only_you_were_on_goes_with_you(self):
        solo = self.accounts.create_team(self.maya["id"], "Solo")["id"]
        self.assertEqual(self.accounts.delete_user(self.maya["id"])["deleted_teams"], ["Solo"])
        self.assertIsNone(self.accounts.team(solo))

    def test_linking_slack_moves_everything_to_your_web_account(self):
        slack = self.accounts.sign_in("slack", "T1:U1", "Maya C", "maya@example.com")
        acme = self.accounts.save_slack_workspace("T1", "Acme", "xoxb", slack["id"])["team_id"]
        self.accounts.set_note(acme, slack["id"], "I own billing")
        merged = self.accounts.link_slack(slack["id"], self.maya["id"])
        self.assertEqual({i["provider"] for i in merged["identities"]}, {"github", "slack"})
        self.assertEqual(self.accounts.role(acme, self.maya["id"]), "owner")
        self.assertEqual(self.accounts.notes(acme), {self.maya["id"]: "I own billing"})
        self.assertIsNone(self.accounts.user(slack["id"]))
        self.assertEqual(self.accounts.slack_user_of(self.maya["id"]), ("T1", "U1"))
        with self.assertRaises(AccountError):  # it's linked now; it can't be linked twice
            self.accounts.link_slack(self.sam["id"], self.maya["id"])

    def test_unlinking_keeps_a_way_to_sign_in(self):
        slack = self.accounts.sign_in("slack", "T1:U1", "Maya C")
        self.accounts.link_slack(slack["id"], self.maya["id"])
        with self.assertRaises(AccountError):
            self.accounts.unlink(self.maya["id"], "github")  # the only web sign-in
        user = self.accounts.unlink(self.maya["id"], "slack")
        self.assertEqual([i["provider"] for i in user["identities"]], ["github"])
        self.assertIsNone(self.accounts.user_by_identity("slack", "T1:U1"))


class AccountRouteTests(unittest.TestCase):
    """The same, through the API and through /whoknows in Slack."""

    def setUp(self):
        self.accounts = Accounts(":memory:", seal=Seal(b"s" * 32))
        self.slack = FakeSlack()
        signin = SignIn("https://whoknows.test", b"s" * 32, env=ENV, fetch=FakeProviders())
        self.app = App(self.accounts, signin, "https://whoknows.test", source_for=lambda c: SHOP,
                       mailer=LogMailer(log=False), background=False, slack_env=SLACK, slack_fetch=self.slack,
                       app_url=APP_URL)
        self.maya = Browser(self.app)
        self.maya.sign_in("github")

    def tearDown(self):
        for _, _, team in self.app._built.values():
            team.close()
        self.accounts.close()

    def command(self, user, text):
        body = urllib.parse.urlencode({"team_id": "T1", "user_id": user, "text": text,
                                       "response_url": "https://hooks.slack.com/c"}).encode()
        return self.app.handle("POST", "/slack/commands", {"Content-Type": "application/x-www-form-urlencoded",
                                                           **signed(body)}, body).body

    def install(self):
        start = self.app.handle("GET", "/slack/install", {})
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(dict(start.headers)["Location"]).query))["state"]
        self.app.handle("GET", f"/slack/oauth?code=good&state={urllib.parse.quote(state)}", {})

    def test_deleting_your_account_needs_the_words_and_signs_you_out(self):
        self.assertEqual(self.maya.go("DELETE", "/api/me", {"confirm": "yes"}).status, 400)
        gone = self.maya.go("DELETE", "/api/me", {"confirm": "Delete my account"})
        self.assertTrue(gone.body["deleted"])
        self.assertEqual(self.maya.go("GET", "/api/me").status, 401)

    def test_link_from_slack_then_unlink_from_the_web(self):
        self.install()
        reply = self.command("U1", "link")["text"]
        self.assertIn(APP_URL + "?link_slack=", reply)
        token = urllib.parse.unquote(reply.split("link_slack=")[1].split("|")[0])
        preview = self.maya.go("GET", f"/api/me/link?token={urllib.parse.quote(token)}").body
        self.assertEqual(preview, {"name": "Maya Chen", "workspace": "Acme", "app": "Slack"})
        me = self.maya.go("POST", "/api/me/link", {"token": token}).body["user"]
        self.assertEqual({i["provider"] for i in me["identities"]}, {"github", "slack"})
        self.assertEqual(self.maya.go("POST", "/api/me/link", {"token": token}).status, 400)  # used up
        self.assertEqual(len(self.maya.go("GET", "/api/me").body["teams"]), 1)  # Acme came along
        self.assertEqual(self.maya.go("DELETE", "/api/me/identities/github").status, 400)
        me = self.maya.go("DELETE", "/api/me/identities/slack").body["user"]
        self.assertEqual([i["provider"] for i in me["identities"]], ["github"])

    def test_a_made_up_link_does_nothing(self):
        self.assertEqual(self.maya.go("POST", "/api/me/link", {"token": "made.up"}).status, 400)
        other = self.app.links.make("r_1", "u_x")  # a real token, but for something else
        self.assertEqual(self.maya.go("POST", "/api/me/link", {"token": other}).status, 400)

    def test_unlink_and_delete_from_slack(self):
        self.install()
        self.assertIn("isn't linked", self.command("U1", "unlink")["text"])
        ask = self.command("U1", "delete my account")
        self.assertIn("delete_account", json.dumps(ask["blocks"]))
        payload = {"type": "block_actions", "user": {"id": "U1"}, "team": {"id": "T1"},
                   "response_url": "https://hooks.slack.com/a", "container": {"type": "message"},
                   "actions": [{"action_id": "delete_account", "value": ""}]}
        body = urllib.parse.urlencode({"payload": json.dumps(payload)}).encode()
        self.app.handle("POST", "/slack/actions", {"Content-Type": "application/x-www-form-urlencoded", **signed(body)}, body)
        self.assertIn("Deleted", self.slack.responses[-1]["text"])
        self.assertIsNone(self.accounts.user_by_identity("slack", "T1:U1"))
        self.assertIsNone(self.accounts.slack_workspace("T1"))  # Maya was its only member, so the team went too


class TidyTests(unittest.TestCase):
    """What the privacy page promises: sign-ins and invites go when they run out, requests after 30 days."""

    def test_what_has_run_out_is_deleted(self):
        import time as clock

        accounts = Accounts(":memory:")
        maya = accounts.sign_in("github", "1", "Maya Chen")
        sam = accounts.sign_in("google", "2", "Sam Ortiz")
        team = accounts.create_team(maya["id"], "Shop")["id"]
        accounts.new_session(maya["id"])
        accounts.invite(team, maya["id"])
        accounts.hold(team, maya["id"], sam["id"], "q", "notes/commits.md", "words")
        self.assertEqual(accounts.tidy(), {"sessions": 0, "invites": 0, "requests": 0, "notices": 0, "ai": 0, "codes": 0, "apps": 0})
        later = clock.time() + 31 * 86400
        self.assertEqual(accounts.tidy(now=later), {"sessions": 1, "invites": 1, "requests": 1, "notices": 0, "ai": 0, "codes": 0, "apps": 0})
        self.assertIsNotNone(accounts.user(maya["id"]))  # the people and the team stay
        self.assertIsNotNone(accounts.team(team))
        accounts.close()
