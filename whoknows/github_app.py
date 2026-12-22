"""Private repos, through WhoKnows' own GitHub App, installed by each team on its own organization.

The server's GITHUB_TOKEN only ever reads public repos: anyone can connect any
repo by name, so a token that could see private ones would show them to anyone.
Private repos come only through this app, and only for the team that installed it:

1. An owner asks for an install link (POST /api/teams/<id>/github/install, or
   /whoknows github in Slack). It carries a signed note of the team and the
   person, good for 15 minutes.
2. They install the app on their organization on GitHub, choosing which repos,
   and GitHub sends them back to /github/setup with a one-time code.
3. That code shows which installations this person can really get at
   (GET /user/installations with their own token, which is then revoked and
   never stored). Only an installation on that list is added to the team.
   The installation_id in the address alone proves nothing: anyone can type one.
4. Connecting owner/repo then uses that installation, if the team has one for
   that owner: a token for just that one repo, read-only (contents, metadata),
   made when the team's agents are built and kept in memory until it nearly
   runs out. Tokens are never stored.

Uninstalling the app, or suspending it, removes the installation from every
team, and with it the private repos connected through it (POST /github/webhook,
checked against the webhook secret).

    WHOKNOWS_GH_APP_ID=...             the App ID, from the app's settings page
    WHOKNOWS_GH_APP_SLUG=...           the app's URL name: github.com/apps/<slug>
    WHOKNOWS_GH_APP_CLIENT_ID=... WHOKNOWS_GH_APP_CLIENT_SECRET=...
    WHOKNOWS_GH_APP_PRIVATE_KEY=...    the .pem's contents (newlines may be written \\n)
    WHOKNOWS_GH_APP_WEBHOOK_SECRET=...

Without all of them, private repos simply aren't offered. The private key can
read every repo the app is installed on, so it lives only in the server's
environment, never in the repo, a log or the database.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
READ_ONLY = {"contents": "read", "metadata": "read"}
HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": "whoknows", "X-GitHub-Api-Version": "2022-11-28"}


class GitHubAppError(Exception):
    pass


class NoAccess(GitHubAppError):
    """GitHub answered, and the answer is that this repo isn't ours to read. Not a passing problem."""


def _fetch(method: str, url: str, headers: dict, data: bytes | None = None) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers, method=method), timeout=20) as r:
            body = r.read()
            return r.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (OSError, ValueError) as e:
        return 0, {"message": str(e)}


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class GitHubApp:
    def __init__(self, env=None, fetch=None, now=time.time):
        env = os.environ if env is None else env
        self.app_id = env.get("WHOKNOWS_GH_APP_ID", "").strip()
        self.slug = env.get("WHOKNOWS_GH_APP_SLUG", "").strip()
        self.client_id = env.get("WHOKNOWS_GH_APP_CLIENT_ID", "").strip()
        self.client_secret = env.get("WHOKNOWS_GH_APP_CLIENT_SECRET", "").strip()
        self.webhook_secret = env.get("WHOKNOWS_GH_APP_WEBHOOK_SECRET", "").strip()
        pem = env.get("WHOKNOWS_GH_APP_PRIVATE_KEY", "").strip().replace("\\n", "\n")
        self.on = bool(self.app_id and self.slug and self.client_id and self.client_secret and self.webhook_secret and pem)
        self.fetch = fetch or _fetch
        self.now = now
        self._key = None
        if self.on:
            from cryptography.hazmat.primitives import serialization

            try:
                self._key = serialization.load_pem_private_key(pem.encode(), password=None)
            except ValueError:
                print("WHOKNOWS_GH_APP_PRIVATE_KEY isn't a private key, so private repos are off.", file=sys.stderr)
                self.on = False
        self._tokens: dict[tuple, tuple[str, float]] = {}
        self._lock = threading.Lock()

    # ----------------------------------------------------------- as the app

    def _jwt(self) -> str:
        """Proof that we're the app, good for 9 minutes (GitHub allows 10), dated a minute back for clock drift."""
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding

        now = int(self.now())
        head = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
        body = _b64(json.dumps({"iat": now - 60, "exp": now + 9 * 60, "iss": self.app_id}).encode())
        signature = self._key.sign(f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
        return f"{head}.{body}.{_b64(signature)}"

    def repo_token(self, installation_id: int, repo: str) -> str:
        """A read-only token for one repo of one installation, made fresh when the last one nearly runs out."""
        if not self.on:
            raise GitHubAppError("Private repos aren't set up on this server.")
        key = (int(installation_id), repo.lower())
        with self._lock:
            token, until = self._tokens.get(key, ("", 0))
        if token and until - 300 > self.now():
            return token
        status, data = self.fetch("POST", f"{API}/app/installations/{int(installation_id)}/access_tokens",
                                  {**HEADERS, "Authorization": f"Bearer {self._jwt()}", "Content-Type": "application/json"},
                                  json.dumps({"repositories": [repo], "permissions": READ_ONLY}).encode())
        if status != 201 or not data.get("token"):
            if status not in (401, 403, 404, 422):
                raise GitHubAppError("GitHub didn't answer. Try again in a minute.")
            # 422: that repo isn't in what the installation was given; 404: the installation is gone.
            raise NoAccess("WhoKnows' GitHub App can't see that repo. Add it to the app's installation on GitHub, "
                                 "or ask the organization's owner to.")
        until = self.now() + 3600
        try:
            from datetime import datetime

            until = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00")).timestamp()
        except (KeyError, ValueError):
            pass
        with self._lock:
            self._tokens[key] = (data["token"], until)
            if len(self._tokens) > 5000:  # forget the ones that ran out
                self._tokens = {k: v for k, v in self._tokens.items() if v[1] > self.now()}
        return data["token"]

    def repos_of(self, installation_id: int) -> list[str]:
        """The repos someone gave an installation, as owner/name, so the app can offer them. The token for this
        reads only the list (metadata) and isn't kept."""
        if not self.on:
            return []
        status, data = self.fetch("POST", f"{API}/app/installations/{int(installation_id)}/access_tokens",
                                  {**HEADERS, "Authorization": f"Bearer {self._jwt()}", "Content-Type": "application/json"},
                                  json.dumps({"permissions": {"metadata": "read"}}).encode())
        if status != 201 or not data.get("token"):
            return []
        status, listed = self.fetch("GET", f"{API}/installation/repositories?per_page=100",
                                    {**HEADERS, "Authorization": f"Bearer {data['token']}"})
        if status != 200:
            return []
        return sorted(r["full_name"] for r in listed.get("repositories", []) if r.get("full_name"))

    def forget(self, installation_id: int) -> None:
        with self._lock:
            self._tokens = {k: v for k, v in self._tokens.items() if k[0] != int(installation_id)}

    # ------------------------------------------------------ installing

    def install_url(self, state: str) -> str:
        return f"https://github.com/apps/{urllib.parse.quote(self.slug)}/installations/new?state={urllib.parse.quote(state)}"

    def installations_of(self, code: str) -> dict[int, str]:
        """{installation id: account login} that the person who just came back can get at, from their own code.
        Their token is used once, then revoked."""
        status, data = self.fetch("POST", "https://github.com/login/oauth/access_token",
                                  {"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded",
                                   "User-Agent": "whoknows"},
                                  urllib.parse.urlencode({"client_id": self.client_id, "client_secret": self.client_secret,
                                                          "code": code}).encode())
        token = data.get("access_token") if status == 200 else None
        if not token:
            raise GitHubAppError("GitHub didn't confirm who you are. Try installing again.")
        try:
            status, data = self.fetch("GET", f"{API}/user/installations?per_page=100",
                                      {**HEADERS, "Authorization": f"Bearer {token}"})
            if status != 200:
                raise GitHubAppError("GitHub didn't list your installations. Try again.")
            return {int(i["id"]): i.get("account", {}).get("login", "") for i in data.get("installations", [])}
        finally:
            basic = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode()
            self.fetch("DELETE", f"{API}/applications/{self.client_id}/token",
                       {**HEADERS, "Authorization": f"Basic {basic}", "Content-Type": "application/json"},
                       json.dumps({"access_token": token}).encode())

    def verify(self, headers: dict, body: bytes) -> bool:
        """Whether a webhook really came from GitHub: its HMAC-SHA256 of the body under our webhook secret."""
        mine = "sha256=" + hmac.new(self.webhook_secret.encode(), body, hashlib.sha256).hexdigest()
        return bool(self.webhook_secret) and hmac.compare_digest(mine, headers.get("x-hub-signature-256", ""))
