"""The Slack app, against a stand-in for Slack: installing, the slash command, request DMs and their buttons,
the Home tab, deleting a team's data, and the signatures that keep anyone else out."""

import hashlib
import hmac
import json
import time
import unittest
import urllib.parse

from test_auth import ENV, FakeProviders
from test_members import SHOP

from whoknows.accounts import Accounts
from whoknows.api import App
from whoknows.auth import SignIn
from whoknows.notify import LogMailer
from whoknows.slack import verify

SECRET = "slack-signing-secret"
SLACK = {"SLACK_CLIENT_ID": "1.2", "SLACK_CLIENT_SECRET": "client-secret", "SLACK_SIGNING_SECRET": SECRET}
PEOPLE = {"U1": ("Maya Chen", "maya@example.com"), "U2": ("Sam Ortiz", "sam@example.com"),
          "U3": ("Lee Park", "lee@example.com")}


class FakeSlack:
    """Answers the few Slack API calls WhoKnows makes, and keeps every call and response_url message."""

    def __init__(self):
        self.calls, self.responses = [], []

    def __call__(self, url, headers, data):
        if url.startswith("https://hooks.slack.com/"):
            self.responses.append(json.loads(data))
            return 200, {"ok": True}
        method = url.rsplit("/", 1)[1]
        if method == "oauth.v2.access":
            form = dict(urllib.parse.parse_qsl(data.decode()))
            if form.get("code") != "good" or form.get("client_secret") != "client-secret":
                return 200, {"ok": False, "error": "invalid_code"}
            return 200, {"ok": True, "access_token": "xoxb-token", "team": {"id": "T1", "name": "Acme"},
                         "authed_user": {"id": "U1"}}
        args = json.loads(data)
        self.calls.append((method, args, headers.get("Authorization")))
        if method == "users.info":
            name, email = PEOPLE[args["user"]]
            return 200, {"ok": True, "user": {"id": args["user"], "profile": {"real_name": name, "email": email}}}
        return 200, {"ok": True}

    def sent(self, method):
        return [args for m, args, _ in self.calls if m == method]


def signed(body: bytes, secret=SECRET, when=None):
    stamp = str(int(when or time.time()))
    sig = "v0=" + hmac.new(secret.encode(), f"v0:{stamp}:".encode() + body, hashlib.sha256).hexdigest()
    return {"X-Slack-Request-Timestamp": stamp, "X-Slack-Signature": sig}


class SlackTests(unittest.TestCase):
    def setUp(self):
        self.accounts = Accounts(":memory:")
        self.slack = FakeSlack()
        signin = SignIn("https://whoknows.test", b"s" * 32, env=ENV, fetch=FakeProviders())
        self.mail = LogMailer(log=False)
        self.app = App(self.accounts, signin, "https://whoknows.test", source_for=lambda c: SHOP, mailer=self.mail,
                       background=False, slack_env=SLACK, slack_fetch=self.slack)

    def tearDown(self):
        for _, _, team in self.app._built.values():
            team.close()
        self.accounts.close()

    def install(self):
        start = self.app.handle("GET", "/slack/install", {})
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(dict(start.headers)["Location"]).query))["state"]
        return self.app.handle("GET", f"/slack/oauth?code=good&state={urllib.parse.quote(state)}", {})

    def command(self, user, text, response_url="https://hooks.slack.com/commands/1"):
        body = urllib.parse.urlencode({"team_id": "T1", "user_id": user, "text": text, "response_url": response_url}).encode()
        return self.app.handle("POST", "/slack/commands", {"Content-Type": "application/x-www-form-urlencoded",
                                                           **signed(body)}, body)

    def press(self, user, action_id, value="", container="message"):
        payload = {"type": "block_actions", "user": {"id": user}, "team": {"id": "T1"},
                   "response_url": "https://hooks.slack.com/actions/1", "container": {"type": container},
                   "actions": [{"action_id": action_id, "value": value}]}
        body = urllib.parse.urlencode({"payload": json.dumps(payload)}).encode()
        return self.app.handle("POST", "/slack/actions", {"Content-Type": "application/x-www-form-urlencoded",
                                                          **signed(body)}, body)

    def event(self, event):
        body = json.dumps({"type": "event_callback", "team_id": "T1", "event": event}).encode()
        return self.app.handle("POST", "/slack/events", {"Content-Type": "application/json", **signed(body)}, body)

    def ready(self):
        """Installed by Maya, with Sam asking first, a repo connected and Sam's request waiting on Maya."""
        self.install()
        self.command("U1", "connect acme/shop")
        self.command("U1", "ask first")
        self.command("U2", "who knows the upload retry?")
        return self.accounts.slack_workspace("T1")

    # ------------------------------------------------------------------ install

    def test_installing_makes_a_team_owned_by_whoever_installed_it(self):
        page = self.install()
        self.assertEqual(page.status, 200)
        self.assertIn("WhoKnows is in Acme", page.body)
        ws = self.accounts.slack_workspace("T1")
        self.assertEqual(ws["bot_token"], "xoxb-token")
        maya = self.accounts.user_by_identity("slack", "T1:U1")
        self.assertEqual(maya["email"], "maya@example.com")
        self.assertEqual(self.accounts.role(ws["team_id"], maya["id"]), "owner")
        self.install()  # adding it again keeps the same team
        self.assertEqual(self.accounts.slack_workspace("T1")["team_id"], ws["team_id"])

    def test_a_forged_or_refused_install_does_nothing(self):
        self.assertEqual(self.app.handle("GET", "/slack/oauth?code=good&state=made-up", {}).status, 400)
        self.assertIsNone(self.accounts.slack_workspace("T1"))

    def test_without_its_keys_slack_isnt_there(self):
        app = App(self.accounts, self.app.signin, "https://whoknows.test")
        self.assertEqual(app.handle("GET", "/slack/install", {}).status, 404)

    # ------------------------------------------------------------- signatures

    def test_only_signed_recent_requests_get_in(self):
        body = b"team_id=T1&user_id=U1&text=help"
        self.assertTrue(verify(SECRET, {k.lower(): v for k, v in signed(body).items()}, body))
        self.assertFalse(verify(SECRET, {k.lower(): v for k, v in signed(body, secret="other").items()}, body))
        old = {k.lower(): v for k, v in signed(body, when=time.time() - 600).items()}
        self.assertFalse(verify(SECRET, old, body))
        self.assertFalse(verify(SECRET, {k.lower(): v for k, v in signed(body).items()}, body + b"x"))
        reply = self.app.handle("POST", "/slack/commands", {"Content-Type": "application/x-www-form-urlencoded"}, body)
        self.assertEqual(reply.status, 401)

    def test_slack_checks_the_events_address_once(self):
        body = json.dumps({"type": "url_verification", "challenge": "abc"}).encode()
        reply = self.app.handle("POST", "/slack/events", {"Content-Type": "application/json", **signed(body)}, body)
        self.assertEqual(reply.body, {"challenge": "abc"})

    # ---------------------------------------------------------------- commands

    def test_ask_from_slack_and_get_the_answer_back_only_to_you(self):
        self.install()
        self.assertIn("Connected *acme/shop*", self.command("U1", "connect acme/shop").body["text"])
        first = self.command("U2", "who knows the upload retry?")
        self.assertEqual(first.body["response_type"], "ephemeral")
        self.assertIn("Asking", first.body["text"])
        answer = self.slack.responses[-1]
        self.assertEqual(answer["response_type"], "ephemeral")
        text = json.dumps(answer["blocks"])
        self.assertIn("Maya Chen", text)
        self.assertIn("backoff", text)
        sam = self.accounts.user_by_identity("slack", "T1:U2")
        self.assertEqual(self.accounts.role(self.accounts.slack_workspace("T1")["team_id"], sam["id"]), "member")

    def test_help_notes_and_sharing(self):
        self.install()
        self.assertIn("/whoknows connect", self.command("U1", "").body["text"])
        self.assertIn("Saved", self.command("U2", "notes I own refunds and the Stripe webhooks").body["text"])
        self.assertIn("Stripe", self.command("U2", "notes").body["text"])
        self.assertIn("asks you first", self.command("U2", "ask first").body["text"])
        team_id = self.accounts.slack_workspace("T1")["team_id"]
        sam = self.accounts.user_by_identity("slack", "T1:U2")
        self.assertEqual(self.accounts.sharing(team_id, sam["id"])["default"], "ask")
        self.assertIn("isn't a GitHub repo", self.command("U2", "connect not a repo").body["text"])

    def test_a_workspace_that_never_installed_it_is_told_so(self):
        self.assertIn("isn't set up", self.command("U1", "who knows anything?").body["text"])

    # ---------------------------------------------------------------- requests

    def test_a_request_comes_as_a_dm_with_the_three_buttons_not_an_email(self):
        self.ready()
        dm = self.slack.sent("chat.postMessage")[-1]
        self.assertEqual(dm["channel"], "U1")
        buttons = [e["text"]["text"] for b in dm["blocks"] if b["type"] == "actions" for e in b["elements"]]
        self.assertEqual(buttons, ["Always allow", "Allow once", "Deny"])
        self.assertIn("backoff", json.dumps(dm["blocks"]))
        self.assertEqual(self.mail.sent, [])
        self.assertIn("Waiting on Maya Chen", json.dumps(self.slack.responses[-1]["blocks"]))
        self.assertNotIn("backoff", json.dumps(self.slack.responses[-1]))

    def test_allow_once_from_the_dm_tells_sam_with_the_quote(self):
        self.ready()
        rid = self.slack.sent("chat.postMessage")[-1]["blocks"][-1]["elements"][1]["value"]
        self.press("U1", "answer_once", rid)
        self.assertIn("Allow once", self.slack.responses[-1]["text"])
        to_sam = self.slack.sent("chat.postMessage")[-1]
        self.assertEqual(to_sam["channel"], "U2")
        self.assertIn("backoff", to_sam["text"])

    def test_busy_holds_the_dm_and_one_digest_comes_after(self):
        self.install()
        self.command("U1", "connect acme/shop")
        self.command("U1", "ask first")
        self.assertIn("Busy for 2h", self.command("U1", "busy 2h").body["text"])
        before = len(self.slack.sent("chat.postMessage"))
        self.command("U2", "who knows the upload retry?")
        self.assertEqual(len(self.slack.sent("chat.postMessage")), before)  # nothing for Maya yet
        self.assertIn("busy until", json.dumps(self.slack.responses[-1]))
        self.command("U1", "busy off")
        self.app.tick()
        digest = self.slack.sent("chat.postMessage")[-1]
        self.assertEqual(digest["channel"], "U1")
        self.assertIn("While you were busy, 1 request", json.dumps(digest["blocks"]))
        self.assertIn("answer_once", json.dumps(digest["blocks"]))
        self.assertEqual(self.mail.sent, [])

    def test_quiet_hours_from_slack(self):
        self.install()
        self.assertIn("18:00 to 09:00 (UTC)", self.command("U1", "quiet 18:00-09:00").body["text"])
        maya = self.accounts.user_by_identity("slack", "T1:U1")
        self.assertEqual(self.accounts.busy(maya["id"])["quiet"], {"from": "18:00", "to": "09:00", "tz": "UTC"})
        self.assertIn("Say when", self.command("U1", "quiet nonsense").body["text"])
        self.assertIn("Say how long", self.command("U1", "busy forever").body["text"])
        self.assertIn("No more quiet hours", self.command("U1", "quiet off").body["text"])
        self.assertIsNone(self.accounts.busy(maya["id"])["quiet"])

    def test_only_maya_can_press_her_buttons(self):
        self.ready()
        rid = self.slack.sent("chat.postMessage")[-1]["blocks"][-1]["elements"][0]["value"]
        self.press("U2", "answer_always", rid)
        self.assertEqual(self.accounts.request(rid)["status"], "pending")

    def test_answering_on_the_web_tells_sam_in_slack_too(self):
        self.ready()
        rid = self.slack.sent("chat.postMessage")[-1]["blocks"][-1]["elements"][0]["value"]
        req = self.accounts.request(rid)
        token = self.app.links.make(rid, req["owner_id"])
        self.app.handle("POST", f"/answer/{token}", {"Content-Type": "application/x-www-form-urlencoded"}, b"choice=deny")
        self.assertIn("declined", self.slack.sent("chat.postMessage")[-1]["text"])

    # ---------------------------------------------------------- home, uninstall

    def test_the_home_tab_shows_your_agent_and_what_waits_on_you(self):
        self.ready()
        self.event({"type": "app_home_opened", "tab": "home", "user": "U1"})
        view = self.slack.sent("views.publish")[-1]
        self.assertEqual(view["user_id"], "U1")
        text = json.dumps(view["view"])
        self.assertIn("Waiting on you", text)
        self.assertIn("backoff", text)
        self.assertIn("delete_team", text)  # Maya owns the team
        self.press("U1", "mode_share", container="view")
        team_id = self.accounts.slack_workspace("T1")["team_id"]
        maya = self.accounts.user_by_identity("slack", "T1:U1")
        self.assertEqual(self.accounts.sharing(team_id, maya["id"])["default"], "share")
        self.event({"type": "app_home_opened", "tab": "home", "user": "U2"})
        self.assertNotIn("delete_team", json.dumps(self.slack.sent("views.publish")[-1]["view"]))

    def test_the_owner_deletes_the_teams_data(self):
        ws = self.ready()
        self.press("U2", "delete_team", container="view")  # Sam isn't an owner
        self.assertIsNotNone(self.accounts.team(ws["team_id"]))
        self.press("U1", "delete_team", container="view")
        self.assertIsNone(self.accounts.team(ws["team_id"]))
        self.assertIsNone(self.accounts.slack_workspace("T1"))
        self.assertEqual(self.accounts.connections(ws["team_id"]), [])
        self.assertIn("isn't set up", self.command("U1", "who knows anything?").body["text"])

    def test_uninstalling_forgets_the_token(self):
        self.install()
        self.event({"type": "app_uninstalled"})
        self.assertIsNone(self.accounts.slack_workspace("T1")["bot_token"])
        self.assertIn("isn't set up", self.command("U1", "help").body["text"])

    def test_the_token_never_goes_anywhere_but_the_header(self):
        self.ready()
        for method, args, auth in self.slack.calls:
            self.assertEqual(auth, "Bearer xoxb-token")
            self.assertNotIn("xoxb-token", json.dumps(args))
