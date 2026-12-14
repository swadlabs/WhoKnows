"""WhoKnows in Microsoft Teams: only real Bot Framework tokens get in, answers stay private, requests come as cards."""

import base64
import json
import time
import unittest
import urllib.parse

from cryptography.hazmat.primitives import hashes, serialization  # noqa: F401
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from test_api import SHOP
from test_auth import ENV, FakeProviders
from whoknows.accounts import Accounts
from whoknows.api import App
from whoknows.auth import SignIn
from whoknows.msteams import TeamsAuthError, check_token, trusted_service
from whoknows.notify import LogMailer

APP_ID = "11111111-2222-3333-4444-555555555555"
TENANT = "tenant-acme"
SERVICE = "https://smba.trafficmanager.net/amer/"
ENV_TEAMS = {"TEAMS_APP_ID": APP_ID, "TEAMS_APP_PASSWORD": "app-secret", "TEAMS_TENANT_ID": "our-tenant"}
PEOPLE = {"29:maya": ("Maya Chen", "maya@example.com", "aad-maya"), "29:sam": ("Sam Ortiz", "sam@example.com", "aad-sam")}
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def jwk(key, kid, endorsements=("msteams",)):
    n = key.public_key().public_numbers()
    return {"kty": "RSA", "kid": kid, "n": _b64(n.n.to_bytes(256, "big")), "e": _b64(n.e.to_bytes(3, "big")),
            "endorsements": list(endorsements)}


def token(key=KEY, kid="k1", alg="RS256", **claims):
    now = int(time.time())
    body = {"iss": "https://api.botframework.com", "aud": APP_ID, "nbf": now - 10, "exp": now + 3600,
            "serviceurl": SERVICE, **claims}
    head = _b64(json.dumps({"alg": alg, "kid": kid, "typ": "JWT"}).encode())
    payload = _b64(json.dumps(body).encode())
    sig = key.sign(f"{head}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"Bearer {head}.{payload}.{_b64(sig)}"


class FakeMicrosoft:
    """Microsoft's login, its signing keys, and the Teams service: every call kept, every message the bot sent."""

    def __init__(self):
        self.calls, self.sent, self.updated = [], [], []
        self.keys = [jwk(KEY, "k1"), jwk(OTHER_KEY, "k-not-teams", endorsements=("skype",))]
        self.convs = 0

    def __call__(self, method, url, headers, data):
        self.calls.append((method, url, headers.get("Authorization", "")))
        if url == "https://login.botframework.com/v1/.well-known/openidconfiguration":
            return 200, {"jwks_uri": "https://login.botframework.com/v1/.well-known/keys"}
        if url == "https://login.botframework.com/v1/.well-known/keys":
            return 200, {"keys": self.keys}
        if url.startswith("https://login.microsoftonline.com/"):
            return 200, {"access_token": "bot-token", "expires_in": 3600}
        if "/members/" in url:
            name, email, aad = PEOPLE[urllib.parse.unquote(url.rsplit("/", 1)[1])]
            return 200, {"name": name, "email": email, "aadObjectId": aad}
        if url.endswith("/v3/conversations") and method == "POST":
            self.convs += 1
            member = json.loads(data)["members"][0]["id"]
            return 200, {"id": f"a:dm-{member}"}
        if method == "PUT":
            self.updated.append(json.loads(data))
            return 200, {}
        if url.endswith("/activities") and method == "POST":
            conv = urllib.parse.unquote(url.split("/v3/conversations/")[1].split("/")[0])
            self.sent.append((conv, json.loads(data)))
            return 201, {"id": f"act{len(self.sent)}"}
        return 404, {}

    def to(self, conv):
        return [a for c, a in self.sent if c == conv]


def activity(who, text="", kind="message", conv="a:dm-29:maya", conv_type="personal", **more):
    name, _, aad = PEOPLE[who]
    return {"type": kind, "id": f"in-{time.time()}", "channelId": "msteams", "serviceUrl": SERVICE, "text": text,
            "from": {"id": who, "name": name, "aadObjectId": aad}, "recipient": {"id": f"28:{APP_ID}"},
            "conversation": {"id": conv, "conversationType": conv_type, "tenantId": TENANT},
            "channelData": {"tenant": {"id": TENANT}}, "localTimezone": "America/Phoenix", **more}


def text_of(a):
    """Everything a person would read in a message: its text and every TextRun in its card."""
    out = [a.get("text", "")]
    for att in a.get("attachments", []):
        def walk(x):
            if isinstance(x, dict):
                if x.get("type") == "TextRun":
                    out.append(x["text"])
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk(att["content"])
    return " ".join(out)


class TokenTests(unittest.TestCase):
    def setUp(self):
        from whoknows.msteams import Keys
        self.keys = Keys(FakeMicrosoft())

    def check(self, auth, service=SERVICE):
        return check_token(auth, APP_ID, service, self.keys)

    def test_a_good_token_gets_in(self):
        self.assertEqual(self.check(token())["aud"], APP_ID)

    def test_everything_else_is_refused(self):
        for bad in (token(key=OTHER_KEY),  # signed by someone else, with Microsoft's key ID
                    token(kid="k-not-teams", key=OTHER_KEY),  # a real key, but not one for Teams
                    token(kid="nobody"), token(alg="none"), token(iss="https://evil.example"), token(aud="other-bot"),
                    token(exp=int(time.time()) - 3600), token(nbf=int(time.time()) + 3600),
                    "Bearer x.y.z", "", token().replace("Bearer ", "Basic ")):
            with self.assertRaises(TeamsAuthError):
                self.check(bad)
        with self.assertRaises(TeamsAuthError):  # good token, but for another service address than the activity's
            self.check(token(), "https://smba.trafficmanager.net/emea/")

    def test_only_teams_own_addresses_are_trusted(self):
        self.assertTrue(trusted_service(SERVICE))
        for url in ("http://smba.trafficmanager.net/amer/", "https://evil.example/", "https://trafficmanager.net.evil.example/",
                    "https://evil.example/?x=.botframework.com"):
            self.assertFalse(trusted_service(url))


class TeamsTests(unittest.TestCase):
    def setUp(self):
        self.accounts = Accounts(":memory:")
        self.ms = FakeMicrosoft()
        signin = SignIn("https://whoknows.test", b"s" * 32, env=ENV, fetch=FakeProviders())
        self.mail = LogMailer(log=False)
        self.app = App(self.accounts, signin, "https://whoknows.test", source_for=lambda c: SHOP, mailer=self.mail,
                       background=False, teams_env=ENV_TEAMS, teams_fetch=self.ms)

    def tearDown(self):
        for _, _, team in self.app._built.values():
            team.close()
        self.accounts.close()

    def send(self, act, auth=None):
        return self.app.handle("POST", "/teams/messages", {"content-type": "application/json",
                                                           "authorization": auth or token()}, json.dumps(act).encode())

    def say(self, who, text, **kw):
        conv = kw.pop("conv", f"a:dm-{who}")
        self.send(activity(who, text, conv=conv, **kw))
        return text_of(self.ms.to(conv)[-1]) if self.ms.to(conv) else ""

    def ready(self):
        """Maya added the app first, so she owns the team; Sam asks first; Sam's request waits on Maya."""
        self.send(activity("29:maya", kind="conversationUpdate", membersAdded=[{"id": f"28:{APP_ID}"}]))
        self.say("29:maya", "connect acme/shop")
        self.say("29:sam", "ask first")
        self.say("29:maya", "ask first")
        return self.say("29:sam", "who knows the upload retry?")

    def test_without_its_keys_teams_isnt_there(self):
        app = App(self.accounts, self.app.signin, "https://whoknows.test", background=False)
        self.assertEqual(app.handle("POST", "/teams/messages", {}, b"{}").status, 404)

    def test_a_request_without_a_good_token_does_nothing(self):
        self.assertEqual(self.send(activity("29:maya", "help"), auth=token(aud="other-bot")).status, 401)
        self.assertEqual(self.send(activity("29:maya", "help", serviceUrl="https://smba.trafficmanager.net/emea/")).status, 401)
        self.assertEqual(self.send(activity("29:maya", "help", channelId="slack")).status, 403)
        self.assertEqual(self.ms.sent, [])
        self.assertIsNone(self.accounts.user_by_identity("msteams", f"{TENANT}:aad-maya"))

    def test_the_first_person_owns_the_team_and_everyone_joins_by_using_it(self):
        self.ready()
        maya = self.accounts.user_by_identity("msteams", f"{TENANT}:aad-maya")
        sam = self.accounts.user_by_identity("msteams", f"{TENANT}:aad-sam")
        team = self.accounts.ms_tenant(TENANT)["team_id"]
        self.assertEqual(self.accounts.role(team, maya["id"]), "owner")
        self.assertEqual(self.accounts.role(team, sam["id"]), "member")
        self.assertEqual(maya["email"], "maya@example.com")

    def test_a_request_comes_as_a_card_with_three_buttons_and_only_maya_can_press_them(self):
        answer = self.ready()
        self.assertIn("Waiting on Maya Chen", answer)
        self.assertNotIn("backoff", answer)
        request = self.ms.to("a:dm-29:maya")[-1]
        buttons = request["attachments"][0]["content"]["actions"]
        self.assertEqual([b["title"] for b in buttons], ["Always allow", "Allow once", "Deny"])
        self.assertIn("backoff", text_of(request))
        self.assertEqual(self.mail.sent, [])
        once = buttons[1]["data"]
        self.send(activity("29:sam", conv="a:dm-29:sam", value=once, replyToId="act9"))  # Sam can't answer for Maya
        self.assertEqual(self.accounts.request(once["request"])["status"], "pending")
        self.send(activity("29:maya", value=once, replyToId="act9"))
        self.assertIn("Allow once", text_of(self.ms.updated[-1]))
        self.assertIn("backoff", text_of(self.ms.to("a:dm-29:sam")[-1]))  # Sam hears, with the quote

    def test_asked_in_a_channel_the_answer_goes_to_a_private_chat(self):
        self.ready()
        self.send(activity("29:sam", "<at>WhoKnows</at> who knows the upload retry?", conv="19:general@thread.tacv2",
                           conv_type="channel"))
        in_channel = text_of(self.ms.to("19:general@thread.tacv2")[-1])
        self.assertIn("answered you in your chat", in_channel)
        self.assertNotIn("Maya", in_channel)
        self.assertIn("Waiting on Maya Chen", text_of(self.ms.to("a:dm-29:sam")[-1]))

    def test_words_from_people_stay_plain_text_in_cards(self):
        self.ready()
        self.say("29:maya", "notes [click me](https://evil.example) **owns** refunds")
        shown = self.ms.to("a:dm-29:maya")
        self.say("29:maya", "notes")
        card = json.dumps(self.ms.to("a:dm-29:maya")[-1]["attachments"])
        self.assertIn('"type": "TextRun", "text": "[click me](https://evil.example) **owns** refunds"', card)
        self.assertNotIn('"type": "TextBlock"', card)  # a TextBlock would read markdown
        self.assertTrue(shown)

    def test_busy_and_quiet_from_teams(self):
        self.send(activity("29:maya", kind="conversationUpdate", membersAdded=[{"id": f"28:{APP_ID}"}]))
        self.say("29:maya", "connect acme/shop")
        self.say("29:maya", "ask first")
        maya = self.accounts.user_by_identity("msteams", f"{TENANT}:aad-maya")
        self.assertIn("(America/Phoenix)", self.say("29:maya", "quiet 18:00-09:00"))
        self.assertEqual(self.accounts.busy(maya["id"])["quiet"]["tz"], "America/Phoenix")
        self.say("29:maya", "quiet off")
        self.assertIn("Busy for 2h", self.say("29:maya", "busy 2h"))
        before = len(self.ms.to("a:dm-29:maya"))
        self.say("29:sam", "who knows the upload retry?")
        self.assertEqual(len(self.ms.to("a:dm-29:maya")), before)  # it waits
        self.say("29:maya", "busy off")
        self.app.tick()
        self.assertIn("While you were busy, 1 request", " ".join(text_of(a) for a in self.ms.to("a:dm-29:maya")[-3:]))

    def test_delete_my_account_and_team_data(self):
        self.ready()
        sam = self.accounts.user_by_identity("msteams", f"{TENANT}:aad-sam")
        self.assertIn("Delete your WhoKnows account?", self.say("29:sam", "delete my account"))
        self.send(activity("29:sam", conv="a:dm-29:sam", value={"whoknows": "delete_account"}, replyToId="act5"))
        self.assertIsNone(self.accounts.user(sam["id"]))
        self.assertIsNone(self.accounts.ms_person(sam["id"]))
        self.assertIn("Only the team's owner", self.say("29:sam", "delete team data"))  # Sam's back, as a new member
        self.say("29:maya", "delete team data")
        self.send(activity("29:maya", value={"whoknows": "delete_team"}, replyToId="act6"))
        self.assertIsNone(self.accounts.ms_tenant(TENANT))

    def test_removing_the_app_from_a_chat_stops_messages_there(self):
        self.ready()
        maya = self.accounts.user_by_identity("msteams", f"{TENANT}:aad-maya")
        self.send(activity("29:maya", kind="installationUpdate", action="remove"))
        self.assertIsNone(self.accounts.ms_person(maya["id"])["conversation_id"])

    def test_settings_card_changes_in_place(self):
        self.ready()
        self.assertIn("It asks you first", self.say("29:maya", "settings"))
        self.send(activity("29:maya", value={"whoknows": "mode", "mode": "share"}, replyToId="act3"))
        self.assertIn("It quotes your commits, files and notes on its own", text_of(self.ms.updated[-1]))
        self.send(activity("29:maya", value={"whoknows": "busy", "minutes": 60}, replyToId="act3"))
        self.assertIn("Busy for about 60 more minutes", text_of(self.ms.updated[-1]))
        maya = self.accounts.user_by_identity("msteams", f"{TENANT}:aad-maya")
        self.send(activity("29:sam", conv="a:dm-29:sam", value={"whoknows": "mode", "mode": "ask"}, replyToId="act3"))
        team = self.accounts.ms_tenant(TENANT)["team_id"]
        self.assertEqual(self.accounts.sharing(team, maya["id"])["default"], "share")  # a press only ever changes your own

    def test_link_to_a_web_account_shows_whose_first_then_unlink(self):
        from test_api import Browser
        self.app.app_url = "https://app.example/app/"
        self.ready()
        self.say("29:maya", "link")
        url = self.ms.to("a:dm-29:maya")[-1]["attachments"][0]["content"]["actions"][0]["url"]
        self.assertTrue(url.startswith("https://app.example/app/?link_slack="))
        token = urllib.parse.unquote(url.split("=", 1)[1])
        web = Browser(self.app)
        web.sign_in("github")
        preview = web.go("GET", f"/api/me/link?token={urllib.parse.quote(token)}").body
        self.assertEqual(preview, {"name": "Maya Chen", "workspace": "Teams", "app": "Microsoft Teams"})
        user = web.go("POST", "/api/me/link", {"token": token}).body["user"]
        self.assertEqual(sorted(i["provider"] for i in user["identities"]), ["github", "msteams"])
        team = self.accounts.ms_tenant(TENANT)["team_id"]
        self.assertEqual(self.accounts.role(team, user["id"]), "owner")
        self.assertIsNotNone(self.accounts.ms_person(user["id"]))  # requests still reach her in Teams
        self.assertIn("Unlinked", self.say("29:maya", "unlink"))
        self.assertIsNone(self.accounts.ms_person(user["id"]))

    def test_secrets_only_go_where_they_belong(self):
        self.ready()
        for method, url, auth in self.ms.calls:
            if auth:
                self.assertTrue(url.startswith(SERVICE), url)
                self.assertEqual(auth, "Bearer bot-token")
        logins = [u for m, u, _ in self.ms.calls if u.startswith("https://login.microsoftonline.com/")]
        self.assertEqual(logins, ["https://login.microsoftonline.com/our-tenant/oauth2/v2.0/token"])  # one, then kept


if __name__ == "__main__":
    unittest.main()
