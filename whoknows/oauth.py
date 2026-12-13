"""Signing AI apps in to WhoKnows, for the MCP server (mcp.py): OAuth 2.1 as the MCP spec asks.

WhoKnows is its own authorization server. An AI app (Claude, an IDE...) sends
the person here; they sign in the usual way, see what the app is asking for,
and say yes or no. The app gets a code, trades it (with its PKCE verifier) for
an access token that only works at /mcp, and a refresh token that works once.

    GET  /.well-known/oauth-authorization-server    what this server supports (RFC 8414)
    GET  /.well-known/oauth-protected-resource[/mcp] where /mcp gets its tokens (RFC 9728)
    GET  /oauth/authorize                           sign in, then Allow or Don't allow
    POST /oauth/authorize                           the answer (a form, with a token only this page has)
    POST /oauth/token                               code or refresh token -> tokens
    POST /oauth/register                            for apps that still register first (RFC 7591)

Apps are known by an HTTPS address of their own metadata document (Client ID
Metadata Documents, what the spec prefers), or by registering. Either way the
address they're sent back to must be one they listed, exactly; an address on the
person's own computer gets a warning. Only PKCE with S256, only public clients,
and only the one scope the MCP server needs.

Standard library only.
"""

from __future__ import annotations

import base64
import hashlib
import html
import ipaddress
import json
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

SCOPE = "whoknows:ask"
CIMD_TTL = 10 * 60      # how long an app's metadata document is kept
CIMD_MAX = 16 * 1024    # and how big it may be
LOOPBACK = ("localhost", "127.0.0.1", "[::1]")


class OAuthError(Exception):
    def __init__(self, error: str, description: str):
        super().__init__(description)
        self.error, self.description = error, description


def s256(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def _loopback(uri: str) -> bool:
    p = urllib.parse.urlsplit(uri)
    return p.scheme == "http" and (p.hostname or "") in ("localhost", "127.0.0.1", "::1")


def redirect_ok(uri: str) -> bool:
    """HTTPS, or http on this computer (an app running here). No fragments, nothing else."""
    try:
        p = urllib.parse.urlsplit(uri)
    except ValueError:
        return False
    return bool(p.netloc) and not p.fragment and (p.scheme == "https" or _loopback(uri))


def redirect_matches(asked: str, listed: list[str]) -> bool:
    """Exactly one the app listed. On this computer only the port may differ (OAuth 2.1, 8.4.2)."""
    if asked in listed:
        return True
    if not _loopback(asked):
        return False
    a = urllib.parse.urlsplit(asked)
    return any(_loopback(u) and (urllib.parse.urlsplit(u).hostname, urllib.parse.urlsplit(u).path,
                                 urllib.parse.urlsplit(u).query) == (a.hostname, a.path, a.query) for u in listed)


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def public_address(host: str) -> bool:
    """Whether every address a name points to is out on the internet: never this machine or its network."""
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            return False
    return bool(infos)


def _fetch_document(url: str) -> dict:
    """An app's metadata document. Guarded: HTTPS to a public address, no redirects, small, quick."""
    host = urllib.parse.urlsplit(url).hostname or ""
    if not public_address(host):
        raise OAuthError("invalid_client", "That app's address isn't one WhoKnows will fetch.")
    opener = urllib.request.build_opener(_NoRedirects)
    try:
        # A User-Agent of our own: Cloudflare (in front of claude.ai, for one) turns away Python's default.
        request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "whoknows"})
        with opener.open(request, timeout=5) as r:
            raw = r.read(CIMD_MAX + 1)
    except (urllib.error.URLError, OSError, ValueError):
        raise OAuthError("invalid_client", "Couldn't read that app's details.") from None
    if len(raw) > CIMD_MAX:
        raise OAuthError("invalid_client", "That app's details are too big.")
    try:
        return json.loads(raw)
    except ValueError:
        raise OAuthError("invalid_client", "That app's details aren't JSON.") from None


class OAuthServer:
    def __init__(self, app, fetch_document=None):
        self.app = app
        self.fetch_document = fetch_document or _fetch_document
        self._cimd: dict[str, tuple] = {}
        self._lock = threading.Lock()

    @property
    def issuer(self) -> str:
        return self.app.base_url

    @property
    def resource(self) -> str:
        return self.app.base_url + "/mcp"

    # ------------------------------------------------------------ metadata

    def server_metadata(self) -> dict:
        b = self.issuer
        return {"issuer": b, "authorization_endpoint": f"{b}/oauth/authorize", "token_endpoint": f"{b}/oauth/token",
                "registration_endpoint": f"{b}/oauth/register", "scopes_supported": [SCOPE],
                "response_types_supported": ["code"], "grant_types_supported": ["authorization_code", "refresh_token"],
                "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"],
                "client_id_metadata_document_supported": True, "authorization_response_iss_parameter_supported": True,
                "service_documentation": "https://github.com/swadlabs/WhoKnows/blob/main/docs/mcp.md"}

    def resource_metadata(self) -> dict:
        return {"resource": self.resource, "authorization_servers": [self.issuer], "scopes_supported": [SCOPE],
                "bearer_methods_supported": ["header"], "resource_name": "WhoKnows"}

    # ------------------------------------------------------------- clients

    def client(self, client_id: str) -> dict:
        """The app behind a client_id: a registered one, or one whose id is the address of its own metadata."""
        if client_id.startswith("https://"):
            return self._document_client(client_id)
        found = self.app.accounts.oauth_client(client_id) if client_id else None
        if not found:
            raise OAuthError("invalid_client", "WhoKnows doesn't know that app.")
        return found

    def _document_client(self, url: str) -> dict:
        p = urllib.parse.urlsplit(url)
        if p.scheme != "https" or not p.hostname or p.path in ("", "/") or p.fragment or p.username:
            raise OAuthError("invalid_client", "An app's address needs https and a path.")
        with self._lock:
            hit = self._cimd.get(url)
        if hit and hit[1] > time.time():
            return hit[0]
        doc = self.fetch_document(url)
        uris = doc.get("redirect_uris") if isinstance(doc, dict) else None
        name = doc.get("client_name") if isinstance(doc, dict) else None
        if doc.get("client_id") != url or not isinstance(name, str) or not name.strip() or \
                not isinstance(uris, list) or not uris or not all(isinstance(u, str) and redirect_ok(u) for u in uris):
            raise OAuthError("invalid_client", "That app's details don't check out.")
        if doc.get("token_endpoint_auth_method", "none") != "none":
            raise OAuthError("invalid_client", "WhoKnows only takes apps that sign in with PKCE alone.")
        found = {"id": url, "name": " ".join(name.split())[:80], "redirect_uris": uris}
        with self._lock:
            self._cimd[url] = (found, time.time() + CIMD_TTL)
            if len(self._cimd) > 1000:
                self._cimd = {k: v for k, v in self._cimd.items() if v[1] > time.time()}
        return found

    def register(self, data: dict) -> dict:
        uris = data.get("redirect_uris")
        if not isinstance(uris, list) or not uris or len(uris) > 10 or \
                not all(isinstance(u, str) and len(u) < 500 and redirect_ok(u) for u in uris):
            raise OAuthError("invalid_redirect_uri", "Send back-addresses that use https, or localhost.")
        if data.get("token_endpoint_auth_method", "none") != "none":
            raise OAuthError("invalid_client_metadata", "WhoKnows only takes apps that sign in with PKCE alone.")
        name = " ".join(str(data.get("client_name") or "An AI app").split())[:80]
        c = self.app.accounts.register_client(name, uris)
        return {"client_id": c["id"], "client_name": name, "redirect_uris": uris, "client_id_issued_at": int(time.time()),
                "token_endpoint_auth_method": "none", "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"]}

    # ----------------------------------------------------------- authorize

    def check(self, q: dict) -> tuple[dict, str]:
        """(client, redirect_uri) when both are good. Until then nothing may be sent back to the app."""
        client = self.client(str(q.get("client_id", "")))
        redirect = str(q.get("redirect_uri", ""))
        if not redirect and len(client["redirect_uris"]) == 1:
            redirect = client["redirect_uris"][0]
        if not redirect_matches(redirect, client["redirect_uris"]):
            raise OAuthError("invalid_request", "That app asked to send you somewhere it didn't list.")
        return client, redirect

    def problem(self, q: dict) -> str | None:
        """What's wrong with the rest of the request, as an OAuth error the app gets back."""
        if q.get("response_type") != "code":
            return "unsupported_response_type"
        if q.get("code_challenge_method") != "S256" or not 43 <= len(q.get("code_challenge", "")) <= 128:
            return "invalid_request"
        if q.get("resource") and q["resource"].rstrip("/") != self.resource:
            return "invalid_target"
        if set(str(q.get("scope") or SCOPE).split()) - {SCOPE}:
            return "invalid_scope"
        return None

    def back(self, redirect: str, q: dict, **params) -> str:
        params = {**params, "iss": self.issuer, **({"state": q["state"]} if q.get("state") else {})}
        sep = "&" if urllib.parse.urlsplit(redirect).query else "?"
        return redirect + sep + urllib.parse.urlencode(params)

    def consent_token(self, q: dict, user_id: str) -> str:
        return self.app.links.make("oauth:" + self._fingerprint(q), user_id, seconds=10 * 60)

    def consent_ok(self, q: dict, token: str, user_id: str) -> bool:
        link = self.app.links.read(token)
        return bool(link) and link["u"] == user_id and link["r"] == "oauth:" + self._fingerprint(q)

    @staticmethod
    def _fingerprint(q: dict) -> str:
        keys = ("client_id", "redirect_uri", "code_challenge", "code_challenge_method", "scope", "resource", "state")
        raw = json.dumps([str(q.get(k, "")) for k in keys])
        return hashlib.sha256(raw.encode()).hexdigest()[:32]

    # --------------------------------------------------------------- token

    def token(self, form: dict) -> dict:
        grant = form.get("grant_type")
        client_id = str(form.get("client_id", ""))
        if grant == "authorization_code":
            code = self.app.accounts.take_code(str(form.get("code", "")))
            if not code or code["client_id"] != client_id or code["redirect_uri"] != form.get("redirect_uri", code["redirect_uri"]):
                raise OAuthError("invalid_grant", "That code isn't good.")
            if not secrets.compare_digest(s256(str(form.get("code_verifier", ""))), code["challenge"]):
                raise OAuthError("invalid_grant", "That code isn't good.")
            if form.get("resource") and form["resource"].rstrip("/") != code["resource"]:
                raise OAuthError("invalid_target", "Tokens here are only for this server's /mcp.")
            return self.app.accounts.issue_tokens(code)
        if grant == "refresh_token":
            tokens = self.app.accounts.refresh_tokens(str(form.get("refresh_token", "")), client_id)
            if not tokens:
                raise OAuthError("invalid_grant", "That refresh token isn't good.")
            return tokens
        raise OAuthError("unsupported_grant_type", "Use authorization_code or refresh_token.")


# --------------------------------------------------------------------- pages

def signin_page(app_name: str, providers: list[dict], authorize_path: str) -> str:
    from .notify import page

    e = html.escape
    buttons = "".join(
        f'<a href="/auth/{e(p["id"])}/start?next={e(urllib.parse.quote(authorize_path, safe=""))}" '
        f'style="display:block;margin:0 0 8px;padding:12px 20px;border-radius:999px;text-align:center;'
        f'text-decoration:none;font-weight:500;{_pill(i == 0)}">Continue with {e(p["name"])}</a>'
        for i, p in enumerate(providers))
    return page("Sign in first", f"<p>{e(app_name)} wants to use WhoKnows as you. Sign in with the account you use "
                "WhoKnows with, then you'll see what it's asking for, and decide.</p>", buttons)


def consent_page(client: dict, redirect: str, user: dict, fields: dict) -> str:
    from .notify import page

    e = html.escape
    host = urllib.parse.urlsplit(redirect).hostname or redirect
    local = _loopback(redirect)
    item = lambda mark, text: f'<p style="margin:0 0 8px">{mark}&nbsp; {text}</p>'
    source = urllib.parse.urlsplit(client["id"]).hostname if client["id"].startswith("https://") else None
    body = (
        (f'<p style="margin:0 0 8px;font:13px ui-monospace,monospace;color:#4a4a47">App details from '
         f'<strong style="color:#0f0f0f">{e(source)}</strong></p>' if source else
         '<p style="margin:0 0 8px;font:13px ui-monospace,monospace;color:#4a4a47">The app registered itself, so its '
         'name is its own word.</p>')
        + f'<p style="margin:0 0 20px;font:13px ui-monospace,monospace;color:#4a4a47">Signed in as {e(user["name"])}'
        f'{" · " + e(user["email"]) if user.get("email") else ""}</p>'
        f'<p style="margin:0 0 8px;font-weight:600">It will be able to</p>'
        + item("+", "See your teams")
        + item("+", "Ask your teams' agents who knows something, the same as you can in the app. Words teammates' "
                    "rules hold back stay held back.")
        + item("+", "See what's waiting on your yes")
        + '<p style="margin:16px 0 8px;font-weight:600">It won\'t be able to</p>'
        + item("&ndash;", "Answer requests, or change your sharing, notes or teams")
        + item("&ndash;", "Read your repos or anyone's files directly")
        + f'<p style="margin:16px 0;font:13px ui-monospace,monospace;color:#4a4a47">After you choose, you go back to '
          f'<strong style="color:#0f0f0f">{e(host)}</strong>. Access lasts until you disconnect it under Your account.</p>'
        + ('<p style="margin:0 0 16px;padding:12px 14px;border-radius:12px;background:#fdeee9;color:#7a1d06">This app '
           'sends you back to an address on this computer (localhost). Only allow it if you just started it yourself.</p>'
           if local else ""))
    hidden = "".join(f'<input type="hidden" name="{e(k)}" value="{e(str(v))}">' for k, v in fields.items())
    form = (f'<form method="post" action="/oauth/authorize">{hidden}'
            f'<button name="choice" value="allow" style="margin:0 8px 8px 0;min-height:44px;padding:0 20px;'
            f'border-radius:999px;font:500 15px system-ui,sans-serif;cursor:pointer;{_pill(True)}">Allow</button>'
            f'<button name="choice" value="deny" style="min-height:44px;padding:0 20px;border-radius:999px;'
            f'font:500 15px system-ui,sans-serif;cursor:pointer;{_pill(False)}">Don\'t allow</button></form>')
    return page(f"Let {client['name']} use WhoKnows as you?", body, form)


def _pill(primary: bool) -> str:
    return ("border:1px solid #0f0f0f;background:#0f0f0f;color:#f2f1ed" if primary else
            "border:1px solid rgba(15,15,15,.3);background:transparent;color:#0f0f0f")


def log(message: str) -> None:
    print(f"oauth: {message}", file=sys.stderr)
