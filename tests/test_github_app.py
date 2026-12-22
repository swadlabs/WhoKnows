"""Private repos through WhoKnows' GitHub App, against a stand-in for GitHub: the app's signed proof, installing it
for one team (and only when GitHub says the installer can get at it), one-repo read-only tokens, and uninstalling."""

import base64
import hashlib
import hmac
import json
import unittest
import urllib.parse

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from test_api import Browser
from test_auth import ENV, FakeProviders

from whoknows.accounts import Accounts
from whoknows.api import App
from whoknows.auth import SignIn
from whoknows.github_app import GitHubApp
from whoknows.notify import LogMailer
from whoknows.clones import Clone

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption()).decode()
APP_ENV = {"WHOKNOWS_GH_APP_ID": "123", "WHOKNOWS_GH_APP_SLUG": "whoknows-test", "WHOKNOWS_GH_APP_CLIENT_ID": "Iv1.abc",
           "WHOKNOWS_GH_APP_CLIENT_SECRET": "client-secret", "WHOKNOWS_GH_APP_PRIVATE_KEY": PEM.replace("\n", "\\n"),
           "WHOKNOWS_GH_APP_WEBHOOK_SECRET": "hook-secret"}


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class FakeGitHub:
    """Installation 77 is on acme and was given acme/secret. Maya's code lists 77; Sam's lists nothing."""

    def __init__(self):
        self.calls = []

    def __call__(self, method, url, headers, data=None):
        self.calls.append((method, url, headers, data))
        if url.endswith("/login/oauth/access_token"):
            code = dict(urllib.parse.parse_qsl(data.decode()))["code"]
            return 200, {"access_token": {"maya-code": "u-maya", "sam-code": "u-sam"}.get(code)}
        if url.endswith("/user/installations?per_page=100"):
            mine = {"Bearer u-maya": [{"id": 77, "account": {"login": "acme"}}]}.get(headers["Authorization"], [])
            return 200, {"installations": mine}
        if "/applications/" in url and method == "DELETE":
            return 204, {}
        if "/access_tokens" in url:
            jwt = headers["Authorization"].removeprefix("Bearer ")
            head, body, sig = jwt.split(".")
            KEY.public_key().verify(_unb64(sig), f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
            asked = json.loads(data)
            if "/installations/77/" in url and asked == {"permissions": {"metadata": "read"}}:
                return 201, {"token": "ghs_list_only", "expires_at": "2099-01-01T00:00:00Z"}
            if "/installations/77/" in url and asked.get("repositories") == ["secret"]:
                return 201, {"token": "ghs_secret_only", "expires_at": "2099-01-01T00:00:00Z"}
            return 422, {"message": "not in this installation"}
        if url.endswith("/installation/repositories?per_page=100") and headers["Authorization"] == "Bearer ghs_list_only":
            return 200, {"repositories": [{"full_name": "acme/secret"}, {"full_name": "acme/infra"}]}
        return 404, {}

    def made(self, part):
        return [c for c in self.calls if part in c[1]]


class AppTokenTests(unittest.TestCase):
    def test_the_app_proves_itself_with_a_short_rs256_token(self):
        app = GitHubApp(APP_ENV, fetch=FakeGitHub(), now=lambda: 1_000_000)
        head, body, sig = app._jwt().split(".")
        claims = json.loads(_unb64(body))
        self.assertEqual(json.loads(_unb64(head))["alg"], "RS256")
        self.assertEqual(claims["iss"], "123")
        self.assertLessEqual(claims["exp"] - claims["iat"], 600)
        KEY.public_key().verify(_unb64(sig), f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())

    def test_a_token_is_for_one_repo_read_only_and_reused_until_it_nearly_runs_out(self):
        fake = FakeGitHub()
        app = GitHubApp(APP_ENV, fetch=fake)
        self.assertEqual(app.repo_token(77, "secret"), "ghs_secret_only")
        app.repo_token(77, "secret")
        self.assertEqual(len(fake.made("/access_tokens")), 1)
        asked = json.loads(fake.made("/access_tokens")[0][3])
        self.assertEqual(asked, {"repositories": ["secret"], "permissions": {"contents": "read", "metadata": "read"}})

    def test_without_all_its_settings_private_repos_are_off(self):
        self.assertFalse(GitHubApp({k: v for k, v in APP_ENV.items() if k != "WHOKNOWS_GH_APP_PRIVATE_KEY"}).on)
        self.assertFalse(GitHubApp({**APP_ENV, "WHOKNOWS_GH_APP_PRIVATE_KEY": "not a key"}).on)


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.accounts = Accounts(":memory:")
        self.github = FakeGitHub()
        signin = SignIn("https://whoknows.test", b"s" * 32, env=ENV, fetch=FakeProviders())
        self.app = App(self.accounts, signin, "https://whoknows.test", mailer=LogMailer(log=False), background=False,
                       gh_app_env=APP_ENV, gh_app_fetch=self.github)
        self.app.reader.want = lambda *a, **k: None  # these tests are about who may read what: no real reading
        self.maya, self.sam = Browser(self.app), Browser(self.app)
        self.maya.sign_in("github")
        self.sam.sign_in("google")
        self.team = self.maya.go("POST", "/api/teams", {"name": "Shop"}).body["id"]
        self.sam.go("POST", "/api/join", {"code": self.maya.go("POST", f"/api/teams/{self.team}/invites").body["code"]})

    def tearDown(self):
        self.app.close()
        self.accounts.close()

    def install(self, who="maya", installation=77):
        url = self.maya.go("POST", f"/api/teams/{self.team}/github/install").body["url"]
        self.assertTrue(url.startswith("https://github.com/apps/whoknows-test/installations/new?state="))
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["state"]
        query = urllib.parse.urlencode({"code": f"{who}-code", "installation_id": installation, "setup_action": "install",
                                        "state": state})
        return self.app.handle("GET", f"/github/setup?{query}", {})

    def test_an_owner_installs_it_and_the_team_can_connect_that_private_repo(self):
        page = self.install()
        self.assertEqual(page.status, 200)
        self.assertIn("acme", page.body)
        self.assertEqual(self.accounts.installations(self.team), [{"installation_id": 77, "account": "acme"}])
        self.assertEqual(len(self.github.made("/applications/")), 1)  # the installer's own token is revoked at once
        c = self.maya.go("POST", f"/api/teams/{self.team}/connections", {"repo": "acme/secret"}).body
        self.assertEqual(c["kind"], "github-app")
        key, make = self.app._source(self.team, c)
        source = make("/nowhere", None)
        self.assertIsInstance(source, Clone)
        self.assertEqual((source.token, source.api.token), ("ghs_secret_only",) * 2)
        self.assertEqual(key, ("app", 77, "acme/secret"))
        self.assertEqual(self.maya.go("GET", f"/api/teams/{self.team}").body["installations"], [{"account": "acme"}])

    def test_a_repo_the_app_wasnt_given_cant_be_connected_through_it(self):
        self.install()
        reply = self.maya.go("POST", f"/api/teams/{self.team}/connections", {"repo": "acme/other"})
        self.assertEqual(reply.status, 400)
        self.assertIn("can't see that repo", reply.body["error"])

    def test_typing_in_someone_elses_installation_id_does_nothing(self):
        self.assertEqual(self.install(who="sam").status, 403)  # Sam's code doesn't list 77
        self.assertEqual(self.accounts.installations(self.team), [])

    def test_only_owners_get_an_install_link_and_a_made_up_state_is_refused(self):
        self.assertEqual(self.sam.go("POST", f"/api/teams/{self.team}/github/install").status, 403)
        query = urllib.parse.urlencode({"code": "maya-code", "installation_id": 77, "state": "made.up"})
        self.assertEqual(self.app.handle("GET", f"/github/setup?{query}", {}).status, 400)
        self.assertEqual(self.accounts.installations(self.team), [])

    def test_another_team_cant_borrow_the_installation(self):
        self.install()
        other = self.sam.go("POST", "/api/teams", {"name": "Elsewhere"}).body["id"]
        c = self.sam.go("POST", f"/api/teams/{other}/connections", {"repo": "acme/secret"}).body
        self.assertEqual(c["kind"], "github")  # treated as a public repo
        key, make = self.app._source(other, c)
        self.assertIsNone(make("/nowhere", None).token)  # no token at all, so a private repo just isn't there
        self.assertEqual(key, ("public", "acme/secret"))  # and never the reading made with the installation

    def test_uninstalling_on_github_takes_it_away_with_its_repos(self):
        self.install()
        self.maya.go("POST", f"/api/teams/{self.team}/connections", {"repo": "acme/secret"})
        body = json.dumps({"action": "deleted", "installation": {"id": 77}}).encode()
        forged = self.app.handle("POST", "/github/webhook", {"X-GitHub-Event": "installation",
                                                             "X-Hub-Signature-256": "sha256=0"}, body)
        self.assertEqual(forged.status, 401)
        self.assertEqual(len(self.accounts.installations(self.team)), 1)
        sig = "sha256=" + hmac.new(b"hook-secret", body, hashlib.sha256).hexdigest()
        self.app.handle("POST", "/github/webhook", {"X-GitHub-Event": "installation", "X-Hub-Signature-256": sig}, body)
        self.assertEqual(self.accounts.installations(self.team), [])
        self.assertEqual(self.accounts.connections(self.team), [])

    def test_deleting_the_team_forgets_its_installations(self):
        self.install()
        self.accounts.delete_team(self.team, self.maya.go("GET", "/api/me").body["user"]["id"])
        self.assertEqual(self.accounts._all("SELECT * FROM gh_installations"), [])


class PickRepoTests(InstallTests):
    """After installing, the owner comes back to the app and picks from the repos the installation was given."""

    def test_back_to_the_app_then_the_owner_picks_a_repo(self):
        self.app.app_url = "https://app.example/app/"
        back = self.install()
        self.assertEqual(back.status, 302)
        self.assertEqual(dict(back.headers)["Location"], f"https://app.example/app/?team={self.team}&tab=team&private=1")
        repos = self.maya.go("GET", f"/api/teams/{self.team}/github/repos")
        self.assertEqual(repos.body["repos"], ["acme/infra", "acme/secret"])
        self.assertEqual(self.sam.go("GET", f"/api/teams/{self.team}/github/repos").status, 403)
        self.maya.go("POST", f"/api/teams/{self.team}/connections", {"repo": "acme/secret"})
        self.assertEqual(self.maya.go("GET", f"/api/teams/{self.team}/github/repos").body["repos"], ["acme/infra"])
