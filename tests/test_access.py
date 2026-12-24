"""Who may do what, on every route there is, and nonsense sent to all of them.

The list of team routes is checked against api.py itself, so a new route that isn't here fails the first test."""

import inspect
import json
import re
import unittest

from test_api import SHOP, Browser
from test_auth import ENV, FakeProviders

from whoknows.accounts import Accounts
from whoknows.api import LIMITS, App, Limits
from whoknows.auth import SignIn

SOMEONE = "u_0123456789abcdef"
SOMETHING = {"/connections": "c_0123456789abcdef", "/requests": "r_0123456789abcdef", "/sharing": SOMEONE}
TEAM_ROUTES = [
    ("GET", "", {}), ("POST", "/invites", {}), ("POST", "/connections", {"repo": "acme/shop"}),
    ("DELETE", "/connections/<id>", {}), ("POST", "/leave", {}), ("POST", "/ask", {"question": "who knows retry?"}),
    ("GET", "/notes", {}), ("POST", "/notes", {"text": "mine now"}), ("GET", "/sharing", {}),
    ("POST", "/sharing", {"default": "share"}), ("DELETE", "/sharing/<id>", {}), ("GET", "/requests", {}),
    ("POST", "/requests/<id>", {"choice": "always"}), ("POST", "/votes", {"ticket": "x", "said": "yes"}),
]
OWNER_ROUTES = [("POST", "/github/install", {}), ("GET", "/github/repos", {})]
MY_ROUTES = [
    ("GET", "/api/me", {}), ("DELETE", "/api/me", {"confirm": "x"}), ("POST", "/api/me/notice", {}),
    ("GET", "/api/me/link", {}), ("POST", "/api/me/link", {"token": "x"}), ("DELETE", "/api/me/identities/slack", {}),
    ("GET", "/api/me/ai-apps", {}), ("DELETE", "/api/me/ai-apps/" + "0" * 24, {}), ("GET", "/api/me/busy", {}),
    ("POST", "/api/me/busy", {"quiet": None, "minutes": 5}), ("GET", "/api/me/email", {}),
    ("POST", "/api/me/email", {"requests": True}), ("POST", "/api/teams", {"name": "T"}), ("POST", "/api/join", {"code": "x"}),
]
NONSENSE = [None, True, 0, -1, 1e400, 10 ** 30, "", " ", "x" * 5000, "\x00", "\ud800", "'; DROP TABLE users; --", "../../etc/passwd",
            [], [1], {}, {"a": {"b": []}}, {"from": 5, "to": [], "tz": {}}, {"from": "18:00", "to": "09:00", "tz": "../../etc/passwd"}]


class AccessTests(unittest.TestCase):
    def setUp(self):
        self.accounts = Accounts(":memory:")
        self.app = App(self.accounts, SignIn("https://whoknows.test", b"s" * 32, env=ENV, fetch=FakeProviders()),
                       "https://whoknows.test", source_for=lambda c: SHOP, limits=Limits({}))
        self.maya, self.sam = Browser(self.app), Browser(self.app)
        self.maya.sign_in("github")
        self.sam.sign_in("google")
        self.team = "/api/teams/" + self.maya.go("POST", "/api/teams", {"name": "Shop"}).body["id"]
        self.maya.go("POST", f"{self.team}/connections", {"repo": "acme/shop"})
        self.maya.go("POST", f"{self.team}/notes", {"text": "Ask me about refunds"})

    def tearDown(self):
        self.app.close()
        self.accounts.close()

    def dump(self):
        """The whole database, but for sign-ins, so a test can see that nothing moved."""
        return [line for line in self.accounts.db.iterdump() if 'INTO "sessions"' not in line]

    def at(self, route):
        return self.team + re.sub(r"/<id>$", lambda _: "/" + SOMETHING[route.split("/<")[0]], route)

    def test_this_list_has_every_team_route(self):
        source = inspect.getsource(App._route)
        found = {(method, rest + ("/<id>" if cid == "cid" else "")) for rest, method, cid in
                 re.findall(r'if rest == "([^"]*)" and method == "(\w+)"(?: and (not cid|cid))?:', source)}
        self.assertEqual(found, {(m, r) for m, r, _ in TEAM_ROUTES})
        mine = set(re.findall(r'path == "(/api/(?:me|teams|join)[^"]*)"', source))
        self.assertLessEqual(mine, {p for _, p, _ in MY_ROUTES})

    def test_signed_out_gets_nothing_anywhere(self):
        before = self.dump()
        nobody = Browser(self.app)
        for method, route, body in [(m, self.at(r), b) for m, r, b in TEAM_ROUTES + OWNER_ROUTES] + MY_ROUTES:
            with self.subTest(method=method, route=route):
                self.assertEqual(nobody.go(method, route, body).status, 401)
        self.assertEqual(self.dump(), before)

    def test_to_someone_not_on_it_the_team_doesnt_exist_and_nothing_changes(self):
        before = self.dump()
        for method, route, body in TEAM_ROUTES:
            with self.subTest(method=method, route=route):
                reply = self.sam.go(method, self.at(route), body)
                self.assertEqual((reply.status, reply.body), (404, {"error": "Nothing here."}))
        for method, route, body in OWNER_ROUTES:
            self.assertIn(self.sam.go(method, self.team + route, body).status, (403, 404))
        self.assertEqual(self.dump(), before)

    def test_things_from_another_team_cant_be_touched_through_your_own(self):
        """Sam has a team of his own, and puts Maya's ids in its addresses."""
        other = "/api/teams/" + self.sam.go("POST", "/api/teams", {"name": "Sams"}).body["id"]
        connection = self.maya.go("GET", self.team).body["connections"][0]["id"]
        before = self.dump()
        self.assertIn(self.sam.go("DELETE", f"{other}/connections/{connection}").status, (400, 404))
        self.assertEqual(self.dump(), before)

    def test_only_the_owner_of_a_request_can_answer_it(self):
        code = self.maya.go("POST", f"{self.team}/invites").body["code"]
        self.sam.go("POST", "/api/join", {"code": code})
        self.maya.go("POST", f"{self.team}/sharing", {"default": "ask"})
        waiting = self.sam.go("POST", f"{self.team}/ask", {"question": "who knows the upload retry?"}).body["waiting"]
        rid = waiting[0]["request"]
        self.assertEqual(self.sam.go("POST", f"{self.team}/requests/{rid}", {"choice": "always"}).status, 404)
        mine = self.sam.go("GET", f"{self.team}/requests").body["yours"][0]
        self.assertEqual(mine["status"], "pending")
        self.assertNotIn("quote", mine)

    def test_nonsense_is_refused_politely_everywhere(self):
        routes = [(m, self.at(r), b) for m, r, b in TEAM_ROUTES if b] + [r for r in MY_ROUTES if r[2]]
        for method, route, body in routes:
            for key in body:
                for value in NONSENSE:
                    with self.subTest(route=route, key=key, value=repr(value)[:40]):
                        reply = self.maya.go(method, route, {**body, key: value})
                        self.assertLess(reply.status, 500)
                        if reply.status >= 400:
                            self.assertNotRegex(str(reply.body), r"Traceback|sqlite|Error:|object has no")
        self.assertEqual(self.maya.go("GET", "/api/me").status, 200)

    def test_bodies_that_arent_json_objects_are_a_400(self):
        token = {"Authorization": "Bearer " + self.maya.cookies["wk_session"], "Content-Type": "application/json"}
        for raw in (b"{", b"\xff\xfe", b"[1]", b'"x"', b"null", b"[" * 60000, b'{"name": NaN'):
            with self.subTest(raw=raw[:12]):
                self.assertEqual(self.app.handle("POST", "/api/teams", token, raw).status, 400)

    def test_strange_headers_and_addresses_arent_a_crash(self):
        for headers in ({"Cookie": "wk_session"}, {"Cookie": "=;;=\x00"}, {"Authorization": "Bearer"}, {"Authorization": "Bearer \x00"},
                        {"Origin": "null"}):
            self.assertEqual(self.app.handle("GET", "/api/me", headers).status, 401)
        for path in ("//evil.example", "/api/teams/t_" + "0" * 16 + "/ask/../../x", "/%00", "/api/me?x=%ff", "/answer/" + "a" * 50,
                     "/github/setup?state=x&installation_id=abc", "/oauth/authorize?client_id=%00"):
            with self.subTest(path=path):
                self.assertLess(self.app.handle("GET", path, {}).status, 500)

    def test_every_action_that_costs_something_has_a_limit(self):
        self.assertLessEqual({"ask", "team", "invite", "connect", "join", "share", "mail", "register", "oauth"}, set(LIMITS))


if __name__ == "__main__":
    unittest.main()
