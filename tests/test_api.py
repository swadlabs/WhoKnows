"""The API end to end: sign up, make a team, invite someone, connect a repo, ask.

Sign-in goes to stand-ins for GitHub and Google (from test_auth) and the repo
is a hand-written history (from test_members), so nothing here touches the
network. The last test runs the real HTTP server on localhost.
"""

import json
import time
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

from test_auth import ENV, FakeProviders
from test_members import SHOP, Source

from whoknows.accounts import Accounts
from whoknows.api import App, Limits, allow_list, serve, web_origin
from whoknows.auth import SignIn
from whoknows.notify import Links, LogMailer

JSON = {"Content-Type": "application/json"}


class Browser:
    """Keeps cookies the way a browser would, for one person."""

    def __init__(self, app):
        self.app, self.cookies = app, {}

    def go(self, method, target, body=None, headers=None):
        h = dict(headers or {})
        if self.cookies:
            h["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        if body is not None:
            h.update(JSON)
        elif method not in ("GET", "HEAD"):
            h.update(JSON)
        reply = self.app.handle(method, target, h, json.dumps(body).encode() if body is not None else b"")
        for name, value in reply.headers:
            if name == "Set-Cookie":
                key, _, rest = value.partition("=")
                val = rest.split(";", 1)[0]
                if "Max-Age=0" in value:
                    self.cookies.pop(key, None)
                else:
                    self.cookies[key] = val
        return reply

    def sign_in(self, provider):
        start = self.go("GET", f"/auth/{provider}/start?next=/home")
        location = dict(start.headers)["Location"]
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(location).query))["state"]
        return self.go("GET", f"/auth/{provider}/callback?state={state}&code=good-code")


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.accounts = Accounts(":memory:")
        self.providers = FakeProviders()
        signin = SignIn("https://whoknows.test", b"s" * 32, env=ENV, fetch=self.providers)
        repos = {"acme/shop": SHOP}
        self.app = App(self.accounts, signin, "https://whoknows.test", source_for=lambda c: repos[c["ref"]])
        self.maya = Browser(self.app)  # signs in with GitHub as MayaC, maya@example.com
        self.sam = Browser(self.app)   # signs in with Google as sam@example.com

    def tearDown(self):
        for _, _, team in self.app._built.values():
            team.close()
        self.accounts.close()

    def team_with_both(self):
        self.maya.sign_in("github")
        self.sam.sign_in("google")
        team = self.maya.go("POST", "/api/teams", {"name": "Shop"}).body
        invite = self.maya.go("POST", f"/api/teams/{team['id']}/invites").body
        self.assertTrue(invite["link"].startswith("https://whoknows.test/join/"))
        self.assertEqual(self.sam.go("POST", "/api/join", {"code": invite["code"]}).status, 200)
        return team["id"]

    def test_signing_in_sets_a_secure_session_and_goes_back(self):
        reply = self.maya.sign_in("github")
        self.assertEqual(reply.status, 302)
        self.assertEqual(dict(reply.headers)["Location"], "/home")
        cookie = next(v for k, v in reply.headers if k == "Set-Cookie" and v.startswith("wk_session="))
        for flag in ("HttpOnly", "SameSite=Lax", "Secure"):
            self.assertIn(flag, cookie)
        me = self.maya.go("GET", "/api/me").body
        self.assertEqual(me["user"]["name"], "Maya Chen")

    def test_the_whole_way_from_sign_up_to_an_answer(self):
        team_id = self.team_with_both()
        self.assertEqual(self.maya.go("POST", f"/api/teams/{team_id}/ask", {"question": "who?"}).status, 409)
        self.assertEqual(self.maya.go("POST", f"/api/teams/{team_id}/connections", {"repo": "acme/shop"}).status, 201)
        answer = self.sam.go("POST", f"/api/teams/{team_id}/ask", {"question": "who knows the upload retry?"}).body
        self.assertEqual(answer["who"][0]["person"], "Maya Chen")
        self.assertEqual(answer["notified"], 0)

    def test_sam_signed_up_so_now_his_commits_count(self):
        team_id = self.team_with_both()
        self.maya.go("POST", f"/api/teams/{team_id}/connections", {"repo": "acme/shop"})
        before = self.maya.go("POST", f"/api/teams/{team_id}/ask", {"question": "who knows the CLI export command?"})
        self.assertEqual(before.body["who"][0]["person"], "Sam Ortiz")  # matched by his verified Google address

    def test_a_new_member_or_repo_rebuilds_the_agents(self):
        team_id = self.team_with_both()
        self.maya.go("POST", f"/api/teams/{team_id}/connections", {"repo": "acme/shop"})
        first = self.app.team_agents(team_id)
        self.assertIs(self.app.team_agents(team_id), first)
        lee = self.accounts.sign_in("github", "505", "Lee Park", "lee@example.com", "leep")
        self.accounts.join(self.maya.go("POST", f"/api/teams/{team_id}/invites").body["code"], lee["id"])
        self.assertIsNot(self.app.team_agents(team_id), first)

    def test_a_team_youre_not_on_doesnt_exist(self):
        team_id = self.team_with_both()
        outsider = self.accounts.sign_in("google", "g-999", "Out Sider", "out@example.com")
        bearer = {"Authorization": f"Bearer {self.accounts.new_session(outsider['id'])}"}
        for method, path, body in (("GET", "", None), ("POST", "/ask", {"question": "x"}), ("POST", "/invites", {})):
            with self.subTest(path=path):
                headers = {**bearer, **(JSON if method == "POST" else {})}
                raw = json.dumps(body).encode() if body is not None else b""
                self.assertEqual(self.app.handle(method, f"/api/teams/{team_id}{path}", headers, raw).status, 404)

    def test_bearer_tokens_work_for_clients_that_arent_browsers(self):
        self.maya.sign_in("github")
        token = self.maya.cookies["wk_session"]
        reply = self.app.handle("GET", "/api/me", {"Authorization": f"Bearer {token}"})
        self.assertEqual(reply.body["user"]["name"], "Maya Chen")

    def test_a_page_on_another_site_cant_act_as_you(self):
        self.maya.sign_in("github")
        cookie = "; ".join(f"{k}={v}" for k, v in self.maya.cookies.items())
        forged = self.app.handle("POST", "/api/teams", {"Cookie": cookie, "Content-Type": "text/plain"},
                                 json.dumps({"name": "Evil"}).encode())
        self.assertEqual(forged.status, 415)
        self.assertEqual(self.maya.go("GET", "/api/me").body["teams"], [])

    def test_signing_in_with_github_while_signed_in_links_it(self):
        self.sam.sign_in("google")
        sam_id = self.sam.go("GET", "/api/me").body["user"]["id"]
        self.sam.sign_in("github")
        me = self.sam.go("GET", "/api/me").body["user"]
        self.assertEqual(me["id"], sam_id)
        self.assertEqual({i["provider"] for i in me["identities"]}, {"google", "github"})

    def test_logging_out_ends_the_session(self):
        self.maya.sign_in("github")
        self.maya.go("POST", "/auth/logout")
        self.assertEqual(self.maya.go("GET", "/api/me").status, 401)

    def test_bad_input_is_a_clear_error(self):
        team_id = self.team_with_both()
        self.maya.go("POST", f"/api/teams/{team_id}/connections", {"repo": "acme/shop"})
        cases = [("POST", f"/api/teams/{team_id}/ask", {"question": ""}, 400),
                 ("POST", f"/api/teams/{team_id}/ask", {"question": "x" * 600}, 400),
                 ("POST", f"/api/teams/{team_id}/connections", {"repo": "not a repo"}, 400),
                 ("POST", "/api/join", {"code": "nope"}, 400),
                 ("GET", "/api/teams/t_nothinghere", None, 404)]
        for method, path, body, status in cases:
            with self.subTest(path=path, body=body):
                self.assertEqual(self.maya.go(method, path, body).status, status)
        self.assertEqual(self.app.handle("POST", "/api/teams", JSON, b"x" * 70000).status, 413)
        self.assertEqual(self.app.handle("POST", "/api/teams", JSON, b"[1]").status, 400)

    def test_a_repo_that_cant_be_read_is_a_502_not_a_crash(self):
        team_id = self.team_with_both()
        from whoknows.sources import SourceError

        class Broken(Source):
            def commits(self, days=1825, max_commits=None):
                raise SourceError("GitHub's rate limit is used up until 12:00 UTC")

        self.app.source_for = lambda c: Broken("broken", [])
        self.maya.go("POST", f"/api/teams/{team_id}/connections", {"repo": "acme/broken"})
        reply = self.maya.go("POST", f"/api/teams/{team_id}/ask", {"question": "who knows x?"})
        self.assertEqual(reply.status, 502)
        self.assertIn("rate limit", reply.body["error"])


class SharingTests(unittest.TestCase):
    """Maya asks first. Sam asks, waits, and sees her words only after her yes."""

    QUESTION = {"question": "who knows the upload retry?"}

    def setUp(self):
        self.accounts = Accounts(":memory:")
        signin = SignIn("https://whoknows.test", b"s" * 32, env=ENV, fetch=FakeProviders())
        self.app = App(self.accounts, signin, "https://whoknows.test", source_for=lambda c: SHOP)
        self.maya, self.sam = Browser(self.app), Browser(self.app)
        self.maya.sign_in("github")
        self.sam.sign_in("google")
        team = self.maya.go("POST", "/api/teams", {"name": "Shop"}).body["id"]
        self.sam.go("POST", "/api/join", {"code": self.maya.go("POST", f"/api/teams/{team}/invites").body["code"]})
        self.maya.go("POST", f"/api/teams/{team}/connections", {"repo": "acme/shop"})
        self.team = f"/api/teams/{team}"
        self.sam_id = self.sam.go("GET", "/api/me").body["user"]["id"]

    def tearDown(self):
        for _, _, team in self.app._built.values():
            team.close()
        self.accounts.close()

    def ask(self):
        return self.sam.go("POST", f"{self.team}/ask", self.QUESTION).body

    def waiting_request(self):
        self.maya.go("POST", f"{self.team}/sharing", {"default": "ask"})
        answer = self.ask()
        self.assertEqual([w["person"] for w in answer["waiting"]], ["Maya Chen"])
        return answer, answer["waiting"][0]["request"]

    def test_by_default_maya_shares_and_nobody_waits(self):
        self.assertEqual(self.maya.go("GET", f"{self.team}/sharing").body, {"default": "share", "always": []})
        answer = self.ask()
        self.assertTrue(any("backoff" in q["text"] for q in answer["quotes"]))
        self.assertEqual(answer["waiting"], [])

    def test_sam_waits_and_never_sees_the_words_until_maya_says_yes(self):
        answer, rid = self.waiting_request()
        self.assertNotIn("backoff", json.dumps(answer))
        self.assertEqual(answer["notified"], 1)
        self.assertEqual(self.maya.go("GET", "/api/me").body["waiting_on_you"], 1)
        mine = self.sam.go("GET", f"{self.team}/requests").body["yours"][0]
        self.assertEqual(mine["status"], "pending")
        self.assertNotIn("quote", mine)
        hers = self.maya.go("GET", f"{self.team}/requests").body["for_you"][0]
        self.assertIn("backoff", hers["quote"])
        self.assertEqual(hers["from"]["name"], "Sam Ortiz")
        self.assertEqual([c["label"] for c in hers["choices"]], ["Always allow", "Allow once", "Deny"])
        self.assertEqual(self.ask()["notified"], 0)  # asking again doesn't ping her twice
        self.assertEqual(len(self.maya.go("GET", f"{self.team}/requests").body["for_you"]), 1)

    def test_allow_once_shows_sam_that_quote_and_nothing_more(self):
        _, rid = self.waiting_request()
        self.assertEqual(self.maya.go("POST", f"{self.team}/requests/{rid}", {"choice": "once"}).body["status"],
                         "allowed")
        mine = self.sam.go("GET", f"{self.team}/requests").body["yours"][0]
        self.assertIn("backoff", mine["quote"])
        self.assertEqual(self.maya.go("GET", "/api/me").body["waiting_on_you"], 0)
        self.assertEqual(len(self.ask()["waiting"]), 1)  # the next time, she's asked again

    def test_always_allow_lets_sam_through_from_now_on_until_she_takes_it_back(self):
        _, rid = self.waiting_request()
        reply = self.maya.go("POST", f"{self.team}/requests/{rid}", {"choice": "always"}).body
        self.assertEqual(reply["sharing"]["always"], [{"id": self.sam_id, "name": "Sam Ortiz"}])
        answer = self.ask()
        self.assertEqual(answer["waiting"], [])
        self.assertTrue(any("backoff" in q["text"] for q in answer["quotes"]))
        self.maya.go("DELETE", f"{self.team}/sharing/{self.sam_id}")
        self.assertEqual(len(self.ask()["waiting"]), 1)

    def test_deny_keeps_the_words_and_can_be_answered_only_once(self):
        _, rid = self.waiting_request()
        self.assertEqual(self.maya.go("POST", f"{self.team}/requests/{rid}", {"choice": "deny"}).body["status"],
                         "declined")
        mine = self.sam.go("GET", f"{self.team}/requests").body["yours"][0]
        self.assertEqual(mine["status"], "declined")
        self.assertNotIn("quote", mine)
        self.assertEqual(self.maya.go("POST", f"{self.team}/requests/{rid}", {"choice": "once"}).status, 400)

    def test_only_maya_can_answer_her_requests(self):
        _, rid = self.waiting_request()
        self.assertEqual(self.sam.go("POST", f"{self.team}/requests/{rid}", {"choice": "always"}).status, 404)
        self.assertEqual(self.maya.go("POST", f"{self.team}/requests/{rid}", {"choice": "maybe"}).status, 400)
        self.assertEqual(self.maya.go("POST", f"{self.team}/sharing", {"default": "never"}).status, 400)
        self.assertEqual(self.maya.go("POST", f"{self.team}/requests/r_0000000000000000", {"choice": "once"}).status,
                         404)

    def test_leaving_clears_what_was_waiting(self):
        self.waiting_request()
        self.sam.go("POST", f"{self.team}/leave")
        self.assertEqual(self.maya.go("GET", f"{self.team}/requests").body["for_you"], [])
        self.assertEqual(self.maya.go("GET", "/api/me").body["waiting_on_you"], 0)


class NotesTests(unittest.TestCase):
    """Sam writes notes for his agent; Maya's questions find them."""

    QUESTION = {"question": "who knows the refunds webhooks?"}
    setUp, tearDown = SharingTests.setUp, SharingTests.tearDown  # the same team, without its tests

    def test_notes_are_kept_per_person_and_found_by_teammates(self):
        self.assertEqual(self.sam.go("GET", f"{self.team}/notes").body["text"], "")
        saved = self.sam.go("POST", f"{self.team}/notes", {"text": "  I own refunds and the Stripe webhooks.  "}).body
        self.assertEqual(saved["text"], "I own refunds and the Stripe webhooks.")
        self.assertEqual(self.maya.go("GET", f"{self.team}/notes").body["text"], "")  # each person's own
        answer = self.maya.go("POST", f"{self.team}/ask", self.QUESTION).body
        self.assertEqual([w["person"] for w in answer["who"]], ["Sam Ortiz"])
        self.assertTrue(any("Stripe" in q["text"] for q in answer["quotes"]))

    def test_notes_have_a_limit_and_can_be_cleared(self):
        self.assertEqual(self.sam.go("POST", f"{self.team}/notes", {"text": "x" * 4001}).status, 400)
        self.sam.go("POST", f"{self.team}/notes", {"text": "I own refunds."})
        self.assertEqual(self.sam.go("POST", f"{self.team}/notes", {"text": ""}).body["text"], "")
        self.assertEqual(self.maya.go("POST", f"{self.team}/ask", self.QUESTION).body["who"], [])


class EmailTests(unittest.TestCase):
    """Maya asks first. Sam's question sends her one email, and its links let her answer without the app."""

    QUESTION = {"question": "who knows the upload retry?"}

    def setUp(self):
        self.accounts = Accounts(":memory:")
        signin = SignIn("https://whoknows.test", b"s" * 32, env=ENV, fetch=FakeProviders())
        self.mail = LogMailer()
        self.app = App(self.accounts, signin, "https://whoknows.test", source_for=lambda c: SHOP, mailer=self.mail,
                       background=False)
        self.maya, self.sam = Browser(self.app), Browser(self.app)
        self.maya.sign_in("github")
        self.sam.sign_in("google")
        team = self.maya.go("POST", "/api/teams", {"name": "Shop"}).body["id"]
        self.sam.go("POST", "/api/join", {"code": self.maya.go("POST", f"/api/teams/{team}/invites").body["code"]})
        self.maya.go("POST", f"/api/teams/{team}/connections", {"repo": "acme/shop"})
        self.maya.go("POST", f"/api/teams/{team}/sharing", {"default": "ask"})
        self.team = f"/api/teams/{team}"

    def tearDown(self):
        for _, _, team in self.app._built.values():
            team.close()
        self.accounts.close()

    def ask(self):
        return self.sam.go("POST", f"{self.team}/ask", self.QUESTION).body

    def link(self, choice):
        text = self.mail.sent[-1]["text"]
        return next(l.split(": ", 1)[1] for l in text.splitlines() if l.startswith(dict(once="Allow once", always="Always allow",
                                                                                           deny="Deny")[choice] + ": "))

    def open(self, url, method="GET", form=""):
        target = url.replace("https://whoknows.test", "")
        return self.app.handle(method, target, {"Content-Type": "application/x-www-form-urlencoded"}, form.encode())

    def test_a_new_request_sends_maya_one_email_with_the_quote_and_three_links(self):
        self.ask()
        self.assertEqual(len(self.mail.sent), 1)
        email = self.mail.sent[0]
        self.assertEqual(email["to"], "maya@example.com")
        self.assertIn("Sam Ortiz", email["subject"])
        self.assertIn("backoff", email["text"])
        lines = [l.split(":")[0] for l in email["text"].splitlines() if "/answer/" in l]
        self.assertEqual(lines, ["Always allow", "Allow once", "Deny"])
        self.ask()  # the same thing asked again while it waits: no second email
        self.assertEqual(len(self.mail.sent), 1)

    def test_opening_a_link_only_shows_it_and_the_button_answers(self):
        self.ask()
        url = self.link("once")
        shown = self.open(url)
        self.assertEqual(shown.status, 200)
        self.assertIn("backoff", shown.body)
        self.assertIn('value="once"', shown.body)
        self.assertEqual(self.sam.go("GET", f"{self.team}/requests").body["yours"][0]["status"], "pending")
        token = url.split("/answer/")[1].split("?")[0]
        done = self.open(f"/answer/{token}", "POST", "choice=once")
        self.assertEqual(done.status, 200)
        self.assertIn("Allow once", done.body)
        self.assertIn("backoff", self.sam.go("GET", f"{self.team}/requests").body["yours"][0]["quote"])
        self.assertEqual(self.open(f"/answer/{token}", "POST", "choice=always").status, 409)

    def test_always_allow_from_the_email_is_remembered(self):
        self.ask()
        token = self.link("always").split("/answer/")[1].split("?")[0]
        self.open(f"/answer/{token}", "POST", "choice=always")
        self.assertEqual(self.ask()["waiting"], [])

    def test_a_changed_or_old_link_does_nothing(self):
        self.ask()
        token = self.link("deny").split("/answer/")[1].split("?")[0]
        self.assertEqual(self.open(f"/answer/{token[:-2]}xx", "POST", "choice=always").status, 404)
        links = Links(b"s" * 32)
        self.assertIsNone(links.read(token, now=time.time() + 8 * 86400))
        self.assertIsNone(Links(b"t" * 32).read(token))  # another server's secret

    def test_maya_can_turn_the_emails_off(self):
        self.assertEqual(self.maya.go("GET", "/api/me/email").body, {"requests": True, "address": "maya@example.com"})
        self.assertFalse(self.maya.go("POST", "/api/me/email", {"requests": False}).body["requests"])
        self.assertEqual(len(self.ask()["waiting"]), 1)  # the request still waits in the app
        self.assertEqual(self.mail.sent, [])


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


class GuardTests(unittest.TestCase):
    """What keeps one person, or one other site, from doing too much."""

    WEB = "https://app.example.com"

    def setUp(self):
        self.accounts = Accounts(":memory:")
        self.clock = Clock()

    def tearDown(self):
        self.accounts.close()

    def app(self, **options):
        signin = SignIn("https://whoknows.test", b"s" * 32, env=ENV, fetch=FakeProviders())
        return App(self.accounts, signin, "https://whoknows.test", source_for=lambda c: Source("x", []),
                   now=self.clock, **options)

    def test_too_many_new_teams_is_a_429_that_wears_off(self):
        maya = Browser(self.app())
        maya.sign_in("github")
        for i in range(5):
            self.assertEqual(maya.go("POST", "/api/teams", {"name": f"T{i}"}).status, 201)
        slow = maya.go("POST", "/api/teams", {"name": "one more"})
        self.assertEqual(slow.status, 429)
        self.assertIn("Retry-After", dict(slow.headers))
        self.clock.t += 24 * 60 * 60
        self.assertEqual(maya.go("POST", "/api/teams", {"name": "next day"}).status, 201)

    def test_each_person_has_their_own_allowance(self):
        app = self.app(limits=Limits({"ask": (2, 60), "team": (9, 60), "invite": (9, 60),
                                      "connect": (9, 60), "join": (9, 60)}, now=self.clock))
        maya, sam = Browser(app), Browser(app)
        maya.sign_in("github")
        sam.sign_in("google")
        team = maya.go("POST", "/api/teams", {"name": "Shop"}).body["id"]
        sam.go("POST", "/api/join", {"code": maya.go("POST", f"/api/teams/{team}/invites").body["code"]})
        maya.go("POST", f"/api/teams/{team}/connections", {"repo": "acme/shop"})
        ask = lambda who: who.go("POST", f"/api/teams/{team}/ask", {"question": "who knows x?"}).status
        self.assertEqual([ask(maya), ask(maya), ask(maya)], [200, 200, 429])
        self.assertEqual(ask(sam), 200)

    def test_guessing_invite_codes_is_slowed_down(self):
        maya = Browser(self.app())
        maya.sign_in("github")
        tries = [maya.go("POST", "/api/join", {"code": f"guess{i}"}).status for i in range(11)]
        self.assertEqual(tries[-1], 429)

    def test_only_the_people_on_the_list_get_in(self):
        app = self.app(allow=allow_list("mayac, someone@else.com"))
        self.assertEqual(Browser(app).sign_in("github").status, 302)   # MayaC, by login
        self.assertEqual(Browser(app).sign_in("google").status, 403)   # sam@example.com isn't listed
        self.assertEqual(Browser(self.app(allow=allow_list("@example.com"))).sign_in("google").status, 302)
        self.assertEqual(allow_list(""), set())

    def test_the_web_app_gets_a_one_time_code_then_a_token(self):
        app = self.app(web=self.WEB)
        browser = Browser(app)
        start = browser.go("GET", f"/auth/github/start?next={urllib.parse.quote(self.WEB + '/teams')}")
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(dict(start.headers)["Location"]).query))["state"]
        back = browser.go("GET", f"/auth/github/callback?state={state}&code=good-code")
        page = dict(back.headers)["Location"]
        self.assertTrue(page.startswith(self.WEB + "/teams?wk_code="))
        self.assertNotIn("wk_session", browser.cookies)  # the web app signs in with a token, not this cookie
        code = page.split("wk_code=")[1]
        cross = {"Origin": self.WEB, **JSON}
        traded = app.handle("POST", "/api/session", cross, json.dumps({"code": code}).encode())
        self.assertEqual(dict(traded.headers)["Access-Control-Allow-Origin"], self.WEB)
        me = app.handle("GET", "/api/me", {"Origin": self.WEB, "Authorization": f"Bearer {traded.body['token']}"})
        self.assertEqual(me.body["user"]["name"], "Maya Chen")
        again = app.handle("POST", "/api/session", cross, json.dumps({"code": code}).encode())
        self.assertEqual(again.status, 400)  # one time only

    def test_an_old_code_is_no_good(self):
        app = self.app(web=self.WEB)
        browser = Browser(app)
        start = browser.go("GET", f"/auth/github/start?next={urllib.parse.quote(self.WEB + '/')}")
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(dict(start.headers)["Location"]).query))["state"]
        code = dict(browser.go("GET", f"/auth/github/callback?state={state}&code=good-code").headers)["Location"]
        self.clock.t += 120
        reply = app.handle("POST", "/api/session", JSON, json.dumps({"code": code.split("wk_code=")[1]}).encode())
        self.assertEqual(reply.status, 400)

    def test_only_the_web_app_may_read_answers_and_never_with_cookies(self):
        app = self.app(web=self.WEB)
        ok = app.handle("OPTIONS", "/api/teams", {"Origin": self.WEB})
        self.assertEqual(ok.status, 204)
        headers = dict(ok.headers)
        self.assertEqual(headers["Access-Control-Allow-Origin"], self.WEB)
        self.assertNotIn("Access-Control-Allow-Credentials", headers)
        self.assertEqual(app.handle("OPTIONS", "/api/teams", {"Origin": "https://evil.example"}).status, 403)
        evil = app.handle("GET", "/api/health", {"Origin": "https://evil.example"})
        self.assertNotIn("Access-Control-Allow-Origin", dict(evil.headers))
        self.assertEqual(self.app().handle("OPTIONS", "/api/teams", {"Origin": self.WEB}).status, 403)

    def test_the_web_origin_setting_is_checked(self):
        self.assertEqual(web_origin("https://app.example.com/"), "https://app.example.com")
        self.assertIsNone(web_origin(""))
        for bad in ("http://app.example.com", "https://app.example.com/path", "*"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                web_origin(bad)


class ServerTests(unittest.TestCase):
    def test_the_real_server_answers_over_http(self):
        accounts = Accounts(":memory:")
        app = App(accounts, SignIn("http://127.0.0.1", b"s" * 32, env=ENV, fetch=FakeProviders()), "http://127.0.0.1")
        server = serve(app, "127.0.0.1", 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            with urllib.request.urlopen(base + "/api/health") as r:
                self.assertEqual(json.loads(r.read()), {"ok": True})
                self.assertEqual(r.headers["Cache-Control"], "no-store")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(base + "/api/me")
            self.assertEqual(ctx.exception.code, 401)
            with self.assertRaises(urllib.error.HTTPError) as ctx:  # no web app set, so no other site may ask
                urllib.request.urlopen(urllib.request.Request(base + "/api/me", method="OPTIONS",
                                                              headers={"Origin": "https://evil.example"}))
            self.assertEqual(ctx.exception.code, 403)
        finally:
            server.shutdown()
            server.server_close()
            accounts.close()


if __name__ == "__main__":
    unittest.main()


class BusyTests(EmailTests):
    """Maya can be busy. Requests then wait for her, and she gets one digest when she's free."""

    def setUp(self):
        self.clock = Clock()
        self.clock.t = time.time()
        super().setUp()
        self.app.now = self.clock

    def test_busy_holds_the_email_and_the_digest_comes_after(self):
        busy = self.maya.go("POST", "/api/me/busy", {"minutes": 60}).body
        self.assertEqual((busy["busy_until"], busy["until"]), (self.clock.t + 3600, self.clock.t + 3600))
        waiting = self.ask()["waiting"]
        self.assertEqual(waiting[0]["busy_until"], self.clock.t + 3600)  # Sam sees when she's free
        self.app.tick()
        self.assertEqual(self.mail.sent, [])
        self.clock.t += 3601
        self.app.tick()
        self.assertEqual(len(self.mail.sent), 1)
        self.assertIn("1 request waited", self.mail.sent[0]["subject"])
        self.assertIn("/answer/", self.mail.sent[0]["text"])
        self.app.tick()  # sent once
        self.assertEqual(len(self.mail.sent), 1)

    def test_answered_while_busy_is_left_out_of_the_digest(self):
        self.maya.go("POST", "/api/me/busy", {"minutes": 30})
        self.ask()
        rid = self.maya.go("GET", f"{self.team}/requests").body["for_you"][0]["id"]
        self.maya.go("POST", f"{self.team}/requests/{rid}", {"choice": "deny"})
        self.maya.go("POST", "/api/me/busy", {"minutes": 0})
        self.app.tick()
        self.assertEqual(self.mail.sent, [])

    def test_quiet_hours_wrap_midnight_and_bad_ones_are_refused(self):
        self.maya.go("POST", "/api/me/busy", {"quiet": {"from": "18:00", "to": "09:00", "tz": "UTC"}})
        self.clock.t = self.clock.t - self.clock.t % 86400 + 2 * 3600  # 02:00 UTC today
        self.assertEqual(self.accounts.busy_until(self.maya_id(), self.clock.t), self.clock.t + 7 * 3600)
        self.clock.t += 12 * 3600  # 14:00
        self.assertIsNone(self.accounts.busy_until(self.maya_id(), self.clock.t))
        for bad in ({"from": "25:00", "to": "09:00", "tz": "UTC"}, {"from": "09:00", "to": "09:00", "tz": "UTC"},
                    {"from": "18:00", "to": "09:00", "tz": "Mars/Base"}):
            self.assertEqual(self.maya.go("POST", "/api/me/busy", {"quiet": bad}).status, 400)
        self.assertEqual(self.maya.go("POST", "/api/me/busy", {"minutes": 15 * 24 * 60}).status, 400)

    def test_deleting_the_account_deletes_busy_settings(self):
        me = self.maya_id()
        self.maya.go("POST", "/api/me/busy", {"minutes": 60})
        self.ask()
        self.accounts.delete_user(me)
        self.assertEqual(self.accounts.busy(me)["busy_until"], None)
        self.assertEqual(self.accounts.notices_due(self.clock.t + 99999), {})

    def maya_id(self):
        return self.maya.go("GET", "/api/me").body["user"]["id"]

    # the email tests above still pass for someone who isn't busy
