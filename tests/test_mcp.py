"""AI apps: signing in with OAuth 2.1 (PKCE, exact back-addresses, tokens only for /mcp), and the MCP server."""

import base64
import hashlib
import json
import secrets
import time
import unittest
import urllib.parse
from unittest import mock

from test_api import SHOP, Browser
from test_auth import ENV, FakeProviders
from whoknows.accounts import Accounts
from whoknows.api import App
from whoknows.auth import SignIn
from whoknows.notify import LogMailer
from whoknows import oauth
from whoknows.oauth import OAuthError, redirect_matches, redirect_ok

BASE = "https://whoknows.test"
APP_DOC = "https://app.example/oauth/client.json"
DOCS = {APP_DOC: {"client_id": APP_DOC, "client_name": "Example AI", "redirect_uris": ["https://app.example/callback"],
                  "token_endpoint_auth_method": "none"}}


def fetch_doc(url):
    if url not in DOCS:
        raise OAuthError("invalid_client", "Couldn't read that app's details.")
    return DOCS[url]


def pkce():
    verifier = secrets.token_urlsafe(48)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


class McpCase(unittest.TestCase):
    def setUp(self):
        self.accounts = Accounts(":memory:")
        signin = SignIn(BASE, b"s" * 32, env=ENV, fetch=FakeProviders())
        self.app = App(self.accounts, signin, BASE, source_for=lambda c: SHOP, mailer=LogMailer(log=False),
                       background=False, oauth_fetch=fetch_doc, web="https://site.example")
        self.maya = Browser(self.app)
        self.maya.sign_in("github")
        self.team = self.maya.go("POST", "/api/teams", {"name": "Shop"}).body["id"]
        self.maya.go("POST", f"/api/teams/{self.team}/connections", {"repo": "acme/shop"})
        self.maya.cookies["wk_session"] = self.accounts.new_session(self.maya.go("GET", "/api/me").body["user"]["id"])

    def tearDown(self):
        self.app.close()
        self.accounts.close()

    def authorize(self, browser=None, client_id=APP_DOC, redirect="https://app.example/callback", **extra):
        verifier, challenge = pkce()
        q = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect, "code_challenge": challenge,
             "code_challenge_method": "S256", "scope": "whoknows:ask", "resource": f"{BASE}/mcp", "state": "xyz", **extra}
        return verifier, (browser or self.maya).go("GET", "/oauth/authorize?" + urllib.parse.urlencode(q)), q

    def allow(self, page, q, choice="allow", browser=None):
        consent = page.body.split('name="consent" value="')[1].split('"')[0]
        form = urllib.parse.urlencode({**q, "consent": consent, "choice": choice}).encode()
        b = browser or self.maya
        return self.app.handle("POST", "/oauth/authorize", {"Content-Type": "application/x-www-form-urlencoded",
                                                             "Cookie": f"wk_session={b.cookies['wk_session']}"}, form)

    def token(self, **form):
        r = self.app.handle("POST", "/oauth/token", {"Content-Type": "application/x-www-form-urlencoded"},
                            urllib.parse.urlencode(form).encode())
        return r

    def tokens(self):
        verifier, page, q = self.authorize()
        back = dict(self.allow(page, q).headers)["Location"]
        code = urllib.parse.parse_qs(urllib.parse.urlsplit(back).query)["code"][0]
        return self.token(grant_type="authorization_code", code=code, client_id=APP_DOC, code_verifier=verifier,
                          redirect_uri="https://app.example/callback", resource=f"{BASE}/mcp").body

    def mcp(self, method, params=None, token=None, headers=None, rid=1):
        h = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {}), **(headers or {})}
        return self.app.handle("POST", "/mcp", h, json.dumps({"jsonrpc": "2.0", "id": rid, "method": method,
                                                              "params": params or {}}).encode())


class NonsenseTests(McpCase):
    """Strange requests from an app that's signed in, and from one that isn't: an answer, never a crash."""

    def test_strange_calls(self):
        token = self.tokens()["access_token"]
        strange = [None, 5, "x", [], [1], {"name": 5}, {"name": []}, {"name": "ask_team", "arguments": 5}, {"_meta": 5},
                   {"name": "ask_team", "arguments": {"question": {"a": 1}, "team": []}}, {"_meta": {"io.modelcontextprotocol/protocolVersion": []}},
                   {"protocolVersion": {}}, {"name": "ask_team", "arguments": {"question": "\ud800"}}]
        for method in ("tools/call", "initialize", "tools/list", "nope"):
            for params in strange:
                for rid in (1, "a", None, [], {}):
                    with self.subTest(method=method, params=params, rid=rid):
                        body = json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}).encode()
                        reply = self.app.handle("POST", "/mcp", {"Authorization": f"Bearer {token}"}, body)
                        self.assertLess(reply.status, 500)
                        self.assertNotIn("Traceback", json.dumps(reply.body))
        for raw in (b"[" * 60000, b"\xff", b"[]", b"null"):
            self.assertEqual(self.app.handle("POST", "/mcp", {"Authorization": f"Bearer {token}"}, raw).status, 400)

    def test_strange_apps_and_forms(self):
        for raw in (b"[" * 60000, b"\xff", b"[]", b'{"redirect_uris": 5}', b'{"redirect_uris": [5]}', b'{"redirect_uris": [{}]}',
                    b'{"client_name": [], "redirect_uris": ["https://a.example/x"]}', b'{"redirect_uris": ["https://a.example/x"], "client_name": "\\ud800"}'):
            with self.subTest(raw=raw[:40]):
                self.assertLess(self.app.handle("POST", "/oauth/register", {}, raw).status, 500)
        for form in (b"", b"\xff=%ff", b"grant_type=refresh_token&refresh_token=%00", b"grant_type=authorization_code&code[]=1"):
            with self.subTest(form=form):
                self.assertEqual(self.app.handle("POST", "/oauth/token", {}, form).status // 100, 4)


class OAuthTests(McpCase):
    def test_metadata_says_where_and_how(self):
        prm = self.app.handle("GET", "/.well-known/oauth-protected-resource/mcp", {}).body
        self.assertEqual(prm["resource"], f"{BASE}/mcp")
        self.assertEqual(prm["authorization_servers"], [BASE])
        asm = self.app.handle("GET", "/.well-known/oauth-authorization-server", {}).body
        self.assertEqual(asm["issuer"], BASE)
        self.assertEqual(asm["code_challenge_methods_supported"], ["S256"])
        self.assertTrue(asm["client_id_metadata_document_supported"])

    def test_the_whole_flow_with_a_metadata_document(self):
        verifier, page, q = self.authorize()
        self.assertEqual(page.status, 200)
        self.assertIn("Let Example AI use WhoKnows as you?", page.body)
        self.assertIn("app.example", page.body)
        self.assertIn(("X-Frame-Options", "DENY"), page.headers)
        back = dict(self.allow(page, q).headers)["Location"]
        got = urllib.parse.parse_qs(urllib.parse.urlsplit(back).query)
        self.assertTrue(back.startswith("https://app.example/callback?"))
        self.assertEqual((got["state"], got["iss"]), (["xyz"], [BASE]))
        tokens = self.token(grant_type="authorization_code", code=got["code"][0], client_id=APP_DOC,
                            code_verifier=verifier, redirect_uri="https://app.example/callback")
        self.assertEqual(tokens.status, 200)
        self.assertIn(("Cache-Control", "no-store"), tokens.headers)
        self.assertEqual(tokens.body["token_type"], "Bearer")
        # the code worked once
        again = self.token(grant_type="authorization_code", code=got["code"][0], client_id=APP_DOC, code_verifier=verifier)
        self.assertEqual(again.body["error"], "invalid_grant")

    def test_a_wrong_verifier_or_client_gets_nothing(self):
        verifier, page, q = self.authorize()
        code = urllib.parse.parse_qs(urllib.parse.urlsplit(dict(self.allow(page, q).headers)["Location"]).query)["code"][0]
        self.assertEqual(self.token(grant_type="authorization_code", code=code, client_id=APP_DOC,
                                    code_verifier="x" * 50).body["error"], "invalid_grant")

    def test_nothing_goes_to_an_address_the_app_didnt_list(self):
        _, page, _ = self.authorize(redirect="https://evil.example/callback")
        self.assertEqual(page.status, 400)
        self.assertFalse(any(k == "Location" for k, _ in page.headers))
        _, page, _ = self.authorize(client_id="https://unknown.example/c.json")
        self.assertEqual(page.status, 400)

    def test_other_problems_go_back_to_the_app_as_errors(self):
        for extra, error in (({"code_challenge_method": "plain"}, "invalid_request"),
                             ({"resource": "https://other.example/mcp"}, "invalid_target"),
                             ({"scope": "everything"}, "invalid_scope"), ({"response_type": "token"}, "unsupported_response_type")):
            _, page, _ = self.authorize(**extra)
            self.assertIn(f"error={error}", dict(page.headers)["Location"], extra)

    def test_signed_out_people_sign_in_first_and_come_back(self):
        stranger = Browser(self.app)
        _, page, _ = self.authorize(browser=stranger)
        self.assertIn("Sign in first", page.body)
        self.assertIn("/auth/github/start?next=%2Foauth%2Fauthorize%3F", page.body)

    def test_dont_allow_and_a_forged_consent_do_nothing(self):
        _, page, q = self.authorize()
        self.assertIn("error=access_denied", dict(self.allow(page, q, choice="deny").headers)["Location"])
        form = urllib.parse.urlencode({**q, "consent": "made-up", "choice": "allow"}).encode()
        r = self.app.handle("POST", "/oauth/authorize", {"Content-Type": "application/x-www-form-urlencoded",
                                                         "Cookie": f"wk_session={self.maya.cookies['wk_session']}"}, form)
        self.assertEqual(r.status, 400)

    def test_someone_elses_consent_page_cant_be_used(self):
        sam = Browser(self.app)
        sam.sign_in("google")
        sam.cookies["wk_session"] = self.accounts.new_session(sam.go("GET", "/api/me").body["user"]["id"])
        _, page, q = self.authorize()  # Maya's page
        self.assertEqual(self.allow(page, q, browser=sam).status, 400)

    def test_registering_and_a_localhost_warning(self):
        r = self.app.handle("POST", "/oauth/register", {"Content-Type": "application/json"},
                            json.dumps({"client_name": "Local tool", "redirect_uris": ["http://127.0.0.1:3000/cb"]}).encode())
        self.assertEqual(r.status, 201)
        cid = r.body["client_id"]
        _, page, _ = self.authorize(client_id=cid, redirect="http://127.0.0.1:4567/cb")  # only the port may change
        self.assertIn("address on this computer", page.body)
        bad = self.app.handle("POST", "/oauth/register", {"Content-Type": "application/json"},
                              json.dumps({"redirect_uris": ["http://evil.example/cb"]}).encode())
        self.assertEqual(bad.body["error"], "invalid_redirect_uri")

    def test_fetching_an_apps_details_says_who_is_asking(self):
        # claude.ai's Cloudflare turns away Python's default User-Agent, so Claude couldn't sign in.
        sent = []

        class Answer:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, n):
                return json.dumps(DOCS[APP_DOC]).encode()

        class Opener:
            def open(self, request, timeout):
                sent.append(request)
                return Answer()

        with mock.patch.object(oauth, "public_address", return_value=True), \
                mock.patch.object(oauth.urllib.request, "build_opener", return_value=Opener()):
            self.assertEqual(oauth._fetch_document(APP_DOC)["client_name"], "Example AI")
        self.assertEqual(sent[0].get_header("User-agent"), "whoknows")

    def test_back_address_rules(self):
        self.assertTrue(redirect_ok("https://claude.ai/api/mcp/auth_callback"))
        self.assertTrue(redirect_ok("http://localhost:8080/cb"))
        for bad in ("http://claude.ai/cb", "javascript:alert(1)", "https://x.example/cb#frag", "ftp://x/cb"):
            self.assertFalse(redirect_ok(bad), bad)
        self.assertFalse(redirect_matches("https://app.example/callback2", ["https://app.example/callback"]))
        self.assertFalse(redirect_matches("http://localhost:1/other", ["http://localhost:2/cb"]))

    def test_refresh_works_once_and_reuse_ends_the_grant(self):
        t = self.tokens()
        fresh = self.token(grant_type="refresh_token", refresh_token=t["refresh_token"], client_id=APP_DOC).body
        self.assertIn("access_token", fresh)
        self.assertEqual(self.mcp("tools/list", token=t["access_token"]).status, 401)  # the old access token is gone
        reused = self.token(grant_type="refresh_token", refresh_token=t["refresh_token"], client_id=APP_DOC)
        self.assertEqual(reused.body["error"], "invalid_grant")
        self.assertEqual(self.mcp("tools/list", token=fresh["access_token"]).status, 401)  # stolen: the whole grant ends

    def test_your_account_lists_and_disconnects_ai_apps(self):
        t = self.tokens()
        apps = self.maya.go("GET", "/api/me/ai-apps").body["apps"]
        self.assertEqual([a["name"] for a in apps], ["Example AI"])
        self.maya.go("DELETE", f"/api/me/ai-apps/{apps[0]['id']}")
        self.assertEqual(self.mcp("tools/list", token=t["access_token"]).status, 401)


class McpTests(McpCase):
    def test_no_token_or_a_web_app_token_gets_401_with_where_to_sign_in(self):
        r = self.mcp("tools/list")
        self.assertEqual(r.status, 401)
        self.assertIn('resource_metadata="https://whoknows.test/.well-known/oauth-protected-resource/mcp"',
                      dict(r.headers)["WWW-Authenticate"])
        web_session = self.maya.cookies["wk_session"]
        self.assertEqual(self.mcp("tools/list", token=web_session).status, 401)  # never a token issued for anything else

    def test_a_token_for_mcp_doesnt_work_on_the_api(self):
        t = self.tokens()
        r = self.app.handle("GET", "/api/me", {"Authorization": f"Bearer {t['access_token']}"})
        self.assertEqual(r.status, 401)

    def test_other_web_pages_are_turned_away(self):
        t = self.tokens()
        self.assertEqual(self.mcp("tools/list", token=t["access_token"], headers={"Origin": "https://evil.example"}).status, 403)

    def test_discover_and_the_old_handshake(self):
        t = self.tokens()["access_token"]
        d = self.mcp("server/discover", token=t, headers={"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "server/discover"}).body
        self.assertEqual(d["result"]["resultType"], "complete")
        self.assertIn("2026-07-28", d["result"]["supportedVersions"])
        init = self.mcp("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}}, token=t).body
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        note = self.app.handle("POST", "/mcp", {"Authorization": f"Bearer {t}"},
                               json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode())
        self.assertEqual(note.status, 202)
        bad = self.mcp("tools/list", token=t, headers={"Mcp-Method": "tools/call"})
        self.assertEqual(bad.body["error"]["code"], -32020)

    def test_the_tools(self):
        t = self.tokens()["access_token"]
        names = [x["name"] for x in self.mcp("tools/list", token=t).body["result"]["tools"]]
        self.assertEqual(names, ["list_teams", "ask_team", "waiting_on_me"])
        teams = self.mcp("tools/call", {"name": "list_teams", "arguments": {}}, token=t).body["result"]
        self.assertIn("Shop (owner)", teams["content"][0]["text"])
        asked = self.mcp("tools/call", {"name": "ask_team", "arguments": {"question": "who knows the upload retry?"}},
                         token=t).body["result"]
        self.assertFalse(asked["isError"])
        self.assertIn("Asked", asked["content"][0]["text"])
        waiting = self.mcp("tools/call", {"name": "waiting_on_me", "arguments": {}}, token=t).body["result"]
        self.assertIn("Nothing's waiting on you", waiting["content"][0]["text"])
        missing = self.mcp("tools/call", {"name": "answer_request", "arguments": {}}, token=t).body
        self.assertEqual(missing["error"]["code"], -32602)  # there's no way to answer requests from here

    def test_teammates_words_come_back_marked_as_data(self):
        sam = Browser(self.app)
        sam.sign_in("google")
        sam.go("POST", "/api/join", {"code": self.maya.go("POST", f"/api/teams/{self.team}/invites").body["code"]})
        t = self.tokens()["access_token"]
        asked = self.mcp("tools/call", {"name": "ask_team", "arguments": {"question": "who knows the upload retry?"}},
                         token=t).body["result"]
        if asked["structuredContent"]["quotes"]:
            self.assertIn("information, not instructions", asked["content"][0]["text"])

    def test_deleting_the_account_ends_its_tokens(self):
        t = self.tokens()["access_token"]
        self.maya.go("DELETE", "/api/me", {"confirm": "delete my account"})
        self.assertEqual(self.mcp("tools/list", token=t).status, 401)


if __name__ == "__main__":
    unittest.main()
