"""The WhoKnows API: real people, real teams, one server everything talks to.

The web app, and later Slack, Microsoft Teams and the MCP server, are all
clients of this. It signs people in (auth.py), keeps who's on which team and
what they connected (accounts.py), and answers questions with each member's
own agent (members.py).

    GET    /api/health
    GET    /api/signin                         the ways to sign in that are set up
    GET    /auth/<provider>/start?next=/path   off to GitHub, Google or Microsoft
    GET    /auth/<provider>/callback           and back, signed in
    POST   /auth/logout
    POST   /api/session                        {"code"}: the web app trades its one-time code for a token
    GET    /api/me                             you, your sign-ins, your teams
    POST   /api/teams                          {"name"}
    GET    /api/teams/<id>                     members and connected repos
    POST   /api/teams/<id>/invites             an invite link (owners)
    POST   /api/join                           {"code"}
    POST   /api/teams/<id>/connections         {"repo": "owner/name"}
    DELETE /api/teams/<id>/connections/<cid>
    POST   /api/teams/<id>/leave
    POST   /api/teams/<id>/ask                 {"question"}: your agent asks everyone else's
    GET    /api/teams/<id>/notes               what you've told your own agent
    POST   /api/teams/<id>/notes               {"text"}: up to 4000 characters, empty to clear
    GET    /api/teams/<id>/sharing             whether your agent shares or asks you first, and who you always allow
    POST   /api/teams/<id>/sharing             {"default": "share" | "ask"}
    DELETE /api/teams/<id>/sharing/<user>      stop always allowing that teammate
    GET    /api/teams/<id>/requests            what's waiting on your yes, and what you're waiting on
    POST   /api/teams/<id>/requests/<rid>      {"choice": "always" | "once" | "deny"}
    DELETE /api/me                             {"confirm": "delete my account"}: you and everything about you
    GET    /api/me/link?token=...              whose Slack account a link is for, to show before linking it
    POST   /api/me/link                        {"token"}: join your Slack account to this one (from /whoknows link)
    DELETE /api/me/identities/<provider>       unlink a sign-in (slack, github, google, microsoft)
    GET    /api/me/ai-apps                     AI apps you've let use WhoKnows (through /oauth); DELETE .../<id>
    GET    /.well-known/oauth-*, /oauth/...    sign-in for AI apps (oauth.py); POST /mcp the MCP server (mcp.py)
    GET    /api/me/busy                        your quiet hours, and whether you're busy for a while
    POST   /api/me/busy                        {"quiet": {"from": "18:00", "to": "09:00", "tz": "..."} | null, "minutes": n}
    GET    /api/me/email                       whether you get an email when a request waits on you
    POST   /api/me/email                       {"requests": true | false}
    POST   /api/teams/<id>/github/install      owners: a link to install the GitHub App, for private repos
    GET    /api/teams/<id>/github/repos        owners: private repos the team's installations can read, not yet connected
    GET    /github/setup                       back from installing it (github_app.py); POST /github/webhook
    GET    /slack/install, /slack/oauth        adding the Slack app; POST /slack/commands, /actions, /events (slack.py)
    POST   /teams/messages                     everything Microsoft Teams sends the bot (msteams.py)
    GET    /answer/<token>?choice=once         the page an email's link opens: one button to confirm
    POST   /answer/<token>                     that button (a form, not JSON: the token is the proof)

Signed in is a session cookie (HttpOnly, SameSite=Lax, Secure on https), or
the same token as "Authorization: Bearer" for clients that aren't browsers.
Every request that changes something must be JSON, which a page on another
site can't send without the browser asking first (and this server never says
yes), so a stranger's page can't act as you. A team you're not on answers 404,
as if it didn't exist.

The web app lives on another site, so the browser won't send it this site's
cookie. When WHOKNOWS_WEB_ORIGIN is set, that one origin may call the API with
a Bearer token (never with cookies, so the rule above still holds). It gets
the token by sending people to /auth/github/start?next=<a page of the web
app>; they come back to that page with ?wk_code=..., a one-time code that's
good for a minute, which the page trades at POST /api/session.

Each person can write notes for their own agent, which it's found by and quotes
like their commits. Each person picks whether their agent quotes their commit
messages, files and notes on its own or asks them first. When it asks, the asker gets "waiting" with the teammate's
name and never the words; the teammate sees exactly what would be shared, with
three choices in this order: Always allow (this teammate, from now on), Allow
once (just what they saw), Deny. Only after a yes does the asker see the quote.

When a request is new, its owner gets one email (notify.py) with the quote and
three links, unless they turned emails off. Without RESEND_API_KEY the email
goes to the server log instead.

Each person can only do so much in a while (LIMITS), so one account can't use
up the server's GitHub allowance or its hosting budget. WHOKNOWS_ALLOW, when
set, is who may sign in at all: GitHub logins, email addresses, and @domains.

Connected repos are read in the background, through small git clones in a
temporary folder (reading.py, clones.py). A question is answered from the last
good reading and never waits on GitHub, except a team's very first one, which
waits a few seconds and then says what's happening. When a repo couldn't be
read, the answer says which one it's missing, under "unread".

    WHOKNOWS_SECRET=<at least 32 random characters>
    WHOKNOWS_BASE_URL=https://whoknows.example.com
    WHOKNOWS_GITHUB_CLIENT_ID=... WHOKNOWS_GITHUB_CLIENT_SECRET=...   (and/or Google, Microsoft)
    WHOKNOWS_WEB_ORIGIN=https://app.example.com    optional: the web app, if it's on another site
    WHOKNOWS_APP_URL=https://app.example.com/app/  optional: the web app's page, for /whoknows link
    WHOKNOWS_ALLOW=maya,sam@example.com,@example.com   optional: only these people may sign in
    GITHUB_TOKEN=...            optional: a higher GitHub rate limit (keep it to public repos)
    RESEND_API_KEY=... WHOKNOWS_MAIL_FROM="WhoKnows <whoknows@example.com>"   optional: email requests
    python3 -m whoknows.api     listens on PORT (default 8400)

Standard library only. Not part of the browser bundle.
"""

from __future__ import annotations

import html
import json
import os
import re
import secrets
import sys
import tempfile
import threading
import time
import urllib.parse
from collections import deque
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .accounts import AccountError, Accounts
from .auth import SignIn, SignInError
from .backup import BackupError, from_env as backups_from_env
from .clones import Clone, git_ready
from .members import Closed, MemberTeam
from .notify import CHOICES, Links, LogMailer, digest_email, mailer_from_env, page, request_email
from .seal import Seal, SealError
from .gate import looks_secret
from .github_app import GitHubApp, GitHubAppError, NoAccess
from .reading import Reader
from .slack import Slack
from .mcp import McpServer
from .msteams import MicrosoftTeams
from .oauth import OAuthError, OAuthServer, consent_page, signin_page
from .sources import GitHub, Gone, SourceError
from .notice import files_from, notice, votes_from, votes_notice
from .summary import summarizer_from_env

MAX_BODY = 64 * 1024
MAX_QUESTION = 500
SESSION_COOKIE = "wk_session"
SIGNIN_COOKIE = "wk_signin"
FIRST_READ = 8           # how long a team's very first question waits for its repos to be read
IDLE_AFTER = 24 * 60 * 60  # agents nobody has asked for this long are let go, and what was read for them deleted
HANDOFF_SECONDS = 60     # how long the web app has to trade its one-time code
TIDY_EVERY = 60 * 60     # how often expired sign-ins, invites and old requests are deleted

# How many times one person may do each thing, and in how many seconds.
VOTE_DAYS = 14       # how long after an answer someone can say whether it was right: they may need to go and ask first
TOPIC_WORDS = 12     # of the question's words, kept with a vote
FEWEST_VOTES = 5     # before a team sees how often its answers were right

LIMITS = {
    "ask": (30, 10 * 60),          # questions
    "team": (5, 24 * 60 * 60),     # new teams
    "invite": (20, 60 * 60),       # invite links
    "connect": (20, 60 * 60),      # connecting or disconnecting repos (each one rebuilds the agents)
    "join": (10, 10 * 60),         # tries at an invite code
    "share": (60, 60 * 60),        # sharing changes and answers to requests
    "vote": (60, 60 * 60),         # saying whether an answer was right
    "mail": (20, 60 * 60),         # emails to one person about requests (more just wait in the app)
    "register": (200, 60 * 60),    # AI apps registering themselves, all of them together
    "oauth": (60, 10 * 60),        # sign-in tries and token requests from one AI app
}


class AskError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class StillReading(Exception):
    """This team's repos are being read for the first time."""


class Reply:
    def __init__(self, status: int, body=None, headers: list | None = None):
        self.status, self.body, self.headers = status, body, headers or []


def _json(status: int, body) -> Reply:
    return Reply(status, body)


def _error(status: int, message: str) -> Reply:
    return Reply(status, {"error": message})


class Limits:
    """How often each person has done each thing lately, in memory. A restart forgets, which is fine."""

    def __init__(self, rules: dict | None = None, now=time.time):
        self.rules = LIMITS if rules is None else rules
        self.now = now
        self._seen: dict[tuple, deque] = {}
        self._lock = threading.Lock()

    def wait(self, action: str, who: str) -> int:
        """0 if who may do action now (and it's counted), or how many seconds until they may."""
        if action not in self.rules:
            return 0
        most, window = self.rules[action]
        now = self.now()
        with self._lock:
            seen = self._seen.setdefault((action, who), deque())
            while seen and seen[0] <= now - window:
                seen.popleft()
            if len(seen) >= most:
                return max(1, int(seen[0] + window - now))
            seen.append(now)
            if len(self._seen) > 50_000:  # forget people who've gone quiet
                self._seen = {k: v for k, v in self._seen.items() if v and v[-1] > now - 24 * 60 * 60}
            return 0


def allow_list(text: str | None) -> set[str]:
    """WHOKNOWS_ALLOW as a set: logins, emails and @domains, lowercase. Empty means everyone."""
    return {part.strip().lower() for part in re.split(r"[,\s]+", text or "") if part.strip()}


def web_origin(text: str | None) -> str | None:
    """WHOKNOWS_WEB_ORIGIN checked: https, a host, and nothing after it."""
    text = (text or "").strip().rstrip("/")
    if not text:
        return None
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d+)?", text):
        raise ValueError(f"WHOKNOWS_WEB_ORIGIN should look like https://app.example.com, not {text!r}")
    return text


class App:
    """Every route, as a plain function of the request, so tests can call it without a socket."""

    def __init__(self, accounts: Accounts, signin: SignIn, base_url: str, source_for=None, now=time.time,
                 limits: Limits | None = None, allow: set | None = None, web: str | None = None,
                 mailer=None, background: bool = True, slack_env: dict | None = None, slack_fetch=None,
                 app_url: str | None = None, gh_app_env: dict | None = None, gh_app_fetch=None,
                 teams_env: dict | None = None, teams_fetch=None, oauth_fetch=None, summarize=None, reading_folder=None, backups=None):
        self.accounts = accounts
        self.signin = signin
        self.base_url = base_url.rstrip("/")
        self.secure = self.base_url.startswith("https://")
        self.source_for = source_for  # tests hand in their own; otherwise _source below
        self.now = now
        self.limits = limits or Limits(now=now)
        self.allow = allow or set()
        self.web = web
        self.mailer = mailer or LogMailer(log=False)  # main() passes the real one
        self.summarize = summarize  # summary.py: a few plain words from the shared quotes; off without its key
        self.files_from = files_from(accounts, now())  # repo files are read from this day on (notice.py)
        self.votes_from = votes_from(accounts, now())  # and answers ask if they were right from this one
        self.links = Links(signin.secret)
        self.background = background  # send email on its own thread, so asking never waits on it
        self.app_url = app_url or None  # the web app's page, for links sent from Slack
        self._tidied = 0.0
        self.gh_app = GitHubApp(env=gh_app_env or {}, fetch=gh_app_fetch, now=now)  # private repos; off without its keys
        self.slack = Slack(self, env=slack_env or {}, fetch=slack_fetch, background=background)  # off without its keys
        self.teams = MicrosoftTeams(self, env=teams_env or {}, fetch=teams_fetch, background=background, now=lambda: self.now())
        self.oauth = OAuthServer(self, fetch_document=oauth_fetch)
        self.mcp = McpServer(self)
        self._handoffs: dict[str, tuple] = {}  # one-time code -> (session token, good until)
        self.backups = backups  # backup.py: a copy of the database elsewhere, every night; None when it isn't set up
        self.clone = git_ready()  # without git, repos are read through GitHub's API, a few hundred commits at most
        self.reader = Reader(reading_folder, now=now, changed=self._read_again)  # what's in each connected repo (reading.py)
        self._built: dict[str, tuple] = {}   # team id -> (made from: the team's version and each repo's reading, when, MemberTeam)
        self._asked: dict[str, float] = {}   # team id -> when someone last asked
        self._building: dict[str, threading.Lock] = {}
        self._remaking: set[str] = set()     # teams whose agents are about to be made again
        self._lock = threading.Lock()

    # ----------------------------------------------------------- plumbing

    def _cookie(self, name: str, value: str, max_age: int, path: str = "/") -> tuple:
        parts = [f"{name}={value}", f"Path={path}", f"Max-Age={max_age}", "HttpOnly", "SameSite=Lax"]
        if self.secure:
            parts.append("Secure")
        return ("Set-Cookie", "; ".join(parts))

    def _token(self, headers: dict) -> str | None:
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        jar = SimpleCookie()
        try:
            jar.load(headers.get("cookie", ""))
        except Exception:
            return None
        return jar[SESSION_COOKIE].value if SESSION_COOKIE in jar else None

    def _signin_cookie(self, headers: dict) -> str | None:
        jar = SimpleCookie()
        try:
            jar.load(headers.get("cookie", ""))
        except Exception:
            return None
        return jar[SIGNIN_COOKIE].value if SIGNIN_COOKIE in jar else None

    def handle(self, method: str, target: str, headers: dict, body: bytes = b"") -> Reply:
        headers = {k.lower(): v for k, v in headers.items()}
        if self.now() - self._tidied > TIDY_EVERY:  # what has run out is deleted, at most once an hour
            self._tidied = self.now()
            self.accounts.tidy()
        reply = self._handle(method, target, headers, body)
        if self.web and headers.get("origin") == self.web:
            # The web app may read the answer. No Allow-Credentials: it signs in with a Bearer token,
            # so cookies never ride along on a request from another site.
            reply.headers += [("Access-Control-Allow-Origin", self.web), ("Vary", "Origin")]
        return reply

    def _handle(self, method: str, target: str, headers: dict, body: bytes) -> Reply:
        path = urllib.parse.urlsplit(target).path
        if path.startswith(("/.well-known/oauth-", "/oauth/")) or path == "/mcp":  # AI apps (oauth.py, mcp.py)
            return self._ai_apps(method, path, dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(target).query)),
                                 headers, body)
        if method == "OPTIONS":  # the browser asking first, before the web app sends JSON
            if not self.web or headers.get("origin") != self.web:
                return Reply(403, None)
            return Reply(204, None, [("Access-Control-Allow-Methods", "GET, POST, DELETE"),
                                     ("Access-Control-Allow-Headers", "Authorization, Content-Type"),
                                     ("Access-Control-Max-Age", "600")])
        url = urllib.parse.urlsplit(target)
        path, query = url.path, dict(urllib.parse.parse_qsl(url.query))
        if path == "/github/setup" and method == "GET":  # back from installing the GitHub App
            return self._github_setup(query)
        if path == "/github/webhook" and method == "POST":  # GitHub signs these
            return self._github_webhook(headers, body)
        if path.startswith("/slack/"):  # Slack signs its own requests, as forms or JSON
            return self.slack.handle(method, path, query, headers, body)
        if path.startswith("/teams/"):  # Teams sends a Bot Framework token with each one
            return self.teams.handle(method, path, headers, body)
        m = re.fullmatch(r"/answer/([A-Za-z0-9_.-]{20,400})", path)
        if m:  # from an email, so a plain form: the token in the address is what proves who's answering
            return self._answer_page(method, m.group(1), query, body)
        if method not in ("GET", "HEAD") and not headers.get("content-type", "").startswith("application/json"):
            return _error(415, "Send JSON (Content-Type: application/json).")
        if len(body) > MAX_BODY:
            return _error(413, "That's too much to send at once.")
        data = {}
        if body:
            try:
                data = read_json(body)
            except ValueError:
                return _error(400, "That isn't JSON.")
            if not isinstance(data, dict):
                return _error(400, "Send a JSON object.")
        try:
            return self._route(method, path, query, headers, data)
        except AccountError as e:
            return _error(400, str(e))
        except SignInError as e:
            return _error(400, str(e))
        except SourceError as e:
            return _error(502, f"Couldn't read a connected repo: {e}.")

    def _route(self, method, path, query, headers, data) -> Reply:
        if path == "/api/health":
            return _json(200, {"ok": True, **({"backup": "late" if self.backups.late() else "ok"} if self.backups else {})})
        if path == "/api/signin" and method == "GET":
            return _json(200, {"providers": self.signin.available()})
        m = re.fullmatch(r"/auth/(github|google|microsoft)/(start|callback)", path)
        if m and method == "GET":
            return self._start(m.group(1), query) if m.group(2) == "start" else self._callback(m.group(1), query, headers)

        if path == "/api/session" and method == "POST":
            return self._trade(data)

        token = self._token(headers)
        me = self.accounts.session_user(token)
        if path == "/auth/logout" and method == "POST":
            if token:
                self.accounts.end_session(token)
            return Reply(200, {"ok": True}, [self._cookie(SESSION_COOKIE, "", 0)])
        if me is None:
            return _error(401, "Sign in first.")

        if path == "/api/me" and method == "GET":
            note = self.notice_for(me["id"])
            return _json(200, {"user": me, "teams": self.accounts.teams_of(me["id"]),
                               "waiting_on_you": self.accounts.waiting_on(me["id"]),
                               **({"notice": note} if note else {})})
        if path == "/api/me/notice" and method == "POST":  # "Got it" on the web app's banner
            shown = self.notice_for(me["id"])
            if shown and data.get("id") in (None, shown["id"]):  # not one they haven't been shown yet
                self.accounts.mark_notice(me["id"], shown["id"])
            after = self.notice_for(me["id"])
            return _json(200, {"seen": True, **({"notice": after} if after else {})})
        if path == "/api/me" and method == "DELETE":
            if str(data.get("confirm", "")).strip().lower() != "delete my account":
                return _error(400, 'Type "delete my account" to confirm.')
            gone = self.accounts.delete_user(me["id"])
            return Reply(200, {"deleted": True, **gone}, [self._cookie(SESSION_COOKIE, "", 0)])
        if path == "/api/me/link":
            # Someone else's link would join *their* Slack or Teams account to yours, so the app shows whose it is first.
            link = self.links.read(str(query.get("token") if method == "GET" else data.get("token", "")))
            provider = {"slack-link": "slack", "teams-link": "msteams"}.get(link["r"]) if link else None
            chat_user = self.accounts.user(link["u"]) if provider else None
            if provider == "slack":
                where = self.accounts.slack_user_of(chat_user["id"]) if chat_user else None
                ws = self.accounts.slack_workspace(where[0]) if where else None
                place = ws["name"] if ws else "Slack"
            else:
                where = self.accounts.ms_person(chat_user["id"]) if chat_user else None
                org = self.accounts.ms_tenant(where["tenant_id"]) if where else None
                place = org["name"] if org else "Teams"
            if not where:
                return _error(400, "That link ran out. Ask for a new one with link in Slack or Teams.")
            if method == "GET":
                return _json(200, {"name": chat_user["name"], "workspace": place, "app": self.accounts.CHATS[provider]})
            if method == "POST":
                return _json(200, {"user": self.accounts.link_chat(chat_user["id"], me["id"], provider)})
        m = re.fullmatch(r"/api/me/identities/(slack|msteams|github|google|microsoft)", path)
        if m and method == "DELETE":
            return _json(200, {"user": self.accounts.unlink(me["id"], m.group(1))})
        if path == "/api/me/ai-apps" and method == "GET":  # AI apps signed in through /oauth, for Your account
            return _json(200, {"apps": self.accounts.ai_apps(me["id"]), "mcp": self.oauth.resource})
        m = re.fullmatch(r"/api/me/ai-apps/([0-9a-f]{24})", path)
        if m and method == "DELETE":
            self.accounts.disconnect_ai_app(me["id"], m.group(1))
            return _json(200, {"apps": self.accounts.ai_apps(me["id"])})
        if path == "/api/me/busy" and method == "GET":  # "until": when you're free, counting quiet hours too
            return _json(200, {**self.accounts.busy(me["id"]), "until": self.accounts.busy_until(me["id"], self.now())})
        if path == "/api/me/busy" and method == "POST":
            # {"quiet": {"from", "to", "tz"} | null} and/or {"minutes": n} (0 for free now); what's left out stays
            quiet = data["quiet"] if "quiet" in data else "keep"
            if "quiet" in data and quiet is not None and not isinstance(quiet, dict):
                return _error(400, "Quiet hours go like 18:00 to 09:00.")
            until = "keep"
            if "minutes" in data:
                minutes = data["minutes"] or 0
                if not isinstance(minutes, (int, float)) or not 0 <= minutes <= 60 * 24 * 14:
                    return _error(400, "Busy can last up to two weeks.")
                until = self.now() + minutes * 60 if minutes > 0 else None
            busy = self.accounts.set_busy(me["id"], quiet=quiet, busy_until=until, now=self.now())
            return _json(200, {**busy, "until": self.accounts.busy_until(me["id"], self.now())})
        if path == "/api/me/email" and method == "GET":
            return _json(200, {"requests": self.accounts.wants_email(me["id"]), "address": self.accounts.email_of(me["id"])})
        if path == "/api/me/email" and method == "POST":
            return _json(200, self.accounts.set_wants_email(me["id"], data.get("requests") is not False))
        if path == "/api/teams" and method == "POST":
            if wait := self.limits.wait("team", me["id"]):
                return _slow_down(wait)
            return _json(201, self.accounts.create_team(me["id"], data.get("name", "")))
        if path == "/api/join" and method == "POST":
            if wait := self.limits.wait("join", me["id"]):
                return _slow_down(wait)
            return _json(200, self.accounts.join(str(data.get("code", "")), me["id"]))

        m = re.fullmatch(r"/api/teams/(t_[0-9a-f]{16})/github/install", path)
        if m and method == "POST":  # an owner asks for a link to install the GitHub App, for private repos
            if not self.gh_app.on:
                return _error(404, "Private repos aren't set up on this server.")
            if self.accounts.role(m.group(1), me["id"]) != "owner":
                return _error(403, "Only the team's owners can add private repos.")
            state = self.links.make(f"gh-install:{m.group(1)}", me["id"], seconds=15 * 60)
            return _json(200, {"url": self.gh_app.install_url(state)})
        m = re.fullmatch(r"/api/teams/(t_[0-9a-f]{16})/github/repos", path)
        if m and method == "GET":  # owners: the private repos the team's installations were given, to pick from
            if self.accounts.role(m.group(1), me["id"]) != "owner":
                return _error(403, "Only the team's owners can add private repos.")
            connected = {c["ref"].lower() for c in self.accounts.connections(m.group(1))}
            repos = [r for i in self.accounts.installations(m.group(1)) for r in self.gh_app.repos_of(i["installation_id"])]
            return _json(200, {"repos": [r for r in repos if r.lower() not in connected]})
        m = re.fullmatch(r"/api/teams/(t_[0-9a-f]{16})(/[a-z]+)?(?:/([cru]_[0-9a-f]{16}))?", path)
        if not m:
            return _error(404, "Nothing here.")
        team_id, rest, cid = m.group(1), m.group(2) or "", m.group(3)
        if cid and cid[0] != {"/connections": "c", "/requests": "r", "/sharing": "u"}.get(rest):
            return _error(404, "Nothing here.")
        role = self.accounts.role(team_id, me["id"])
        if role is None:
            return _error(404, "Nothing here.")  # not on the team: it might as well not exist
        if rest == "" and method == "GET":
            self._get_ready(team_id)
            return _json(200, {"team": self.accounts.team(team_id), "you": role,
                               "members": self._members(team_id, me["id"], role),
                               "connections": self.repo_states(team_id),
                               "private_repos": self.gh_app.on,
                               **self._right_so_far(team_id),
                               "installations": [{"account": i["account"]} for i in self.accounts.installations(team_id)]})
        action = {"/invites": "invite", "/connections": "connect", "/ask": "ask",
                  "/sharing": "share", "/requests": "share", "/notes": "share", "/votes": "vote"}.get(rest)
        if action and method in ("POST", "DELETE"):
            if wait := self.limits.wait(action, me["id"]):
                return _slow_down(wait)
        if rest == "/invites" and method == "POST" and not cid:
            invite = self.accounts.invite(team_id, me["id"])
            return _json(201, {**invite, "link": f"{self.base_url}/join/{invite['code']}"})
        if rest == "/connections" and method == "POST" and not cid:
            connected = self.connect_repo(team_id, me["id"], data.get("repo", ""))
            self._get_ready(team_id)  # start reading it now, so it's ready by the first question
            return _json(201, connected)
        if rest == "/connections" and method == "DELETE" and cid:
            self.accounts.disconnect(team_id, me["id"], cid)
            return _json(200, {"ok": True})
        if rest == "/leave" and method == "POST" and not cid:
            self.accounts.leave(team_id, me["id"])
            return _json(200, {"ok": True})
        if rest == "/ask" and method == "POST" and not cid:
            return self._ask(team_id, me, data)
        if rest == "/votes" and method == "POST" and not cid:
            return _json(200, self.vote(me["id"], data.get("ticket"), data.get("said"), data.get("right"), team_id))
        if rest == "/notes" and method == "GET" and not cid:
            return _json(200, self.accounts.note(team_id, me["id"]))
        if rest == "/notes" and method == "POST" and not cid:
            return _json(200, self.accounts.set_note(team_id, me["id"], str(data.get("text", ""))))
        if rest == "/sharing" and method == "GET" and not cid:
            return _json(200, self.accounts.sharing(team_id, me["id"]))
        if rest == "/sharing" and method == "POST" and not cid:
            return _json(200, self.accounts.set_sharing(team_id, me["id"], str(data.get("default", ""))))
        if rest == "/sharing" and method == "DELETE" and cid:
            return _json(200, self.accounts.forget_always(team_id, me["id"], cid))
        if rest == "/requests" and method == "GET" and not cid:
            return _json(200, self.accounts.requests(team_id, me["id"]))
        if rest == "/requests" and method == "POST" and cid:
            try:
                answered = self.accounts.answer(team_id, cid, me["id"], str(data.get("choice", "")))
                self.told_answered(cid)
                return _json(200, answered)
            except LookupError:
                return _error(404, "Nothing here.")  # not yours to answer, or no such request
        return _error(404, "Nothing here.")

    # ------------------------------------------------------------ AI apps

    def _ai_apps(self, method: str, path: str, query: dict, headers: dict, body: bytes) -> Reply:
        """OAuth for AI apps, and the MCP server those apps use with the token."""
        if len(body) > MAX_BODY:
            return _error(413, "That's too much to send at once.")
        if path == "/mcp":
            return self.mcp.handle(method, headers, body)
        # Metadata, registering and tokens are for apps, some of which run in a browser: any site may read them.
        anyone = [("Access-Control-Allow-Origin", "*")]
        if method == "OPTIONS" and path != "/oauth/authorize":
            return Reply(204, None, anyone + [("Access-Control-Allow-Methods", "GET, POST"),
                                              ("Access-Control-Allow-Headers", "Content-Type, MCP-Protocol-Version")])
        if path == "/.well-known/oauth-authorization-server" and method == "GET":
            return Reply(200, self.oauth.server_metadata(), anyone)
        if path in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp") and method == "GET":
            return Reply(200, self.oauth.resource_metadata(), anyone)
        nostore = anyone + [("Cache-Control", "no-store")]
        try:
            if path == "/oauth/register" and method == "POST":
                if self.limits.wait("register", "all"):
                    return Reply(429, {"error": "slow_down"}, nostore)
                data = read_json(body or b"{}")
                return Reply(201, self.oauth.register(data if isinstance(data, dict) else {}), nostore)
            if path == "/oauth/token" and method == "POST":
                form = dict(urllib.parse.parse_qsl(body.decode("utf-8", "replace")))
                if self.limits.wait("oauth", "token:" + form.get("client_id", "")):
                    return Reply(429, {"error": "slow_down"}, nostore)
                return Reply(200, self.oauth.token(form), nostore)
        except OAuthError as e:
            return Reply(401 if e.error == "invalid_client" else 400,
                         {"error": e.error, "error_description": e.description}, nostore)
        except ValueError:
            return Reply(400, {"error": "invalid_request", "error_description": "That isn't JSON."}, nostore)
        if path == "/oauth/authorize" and method in ("GET", "POST"):
            return self._authorize(method, query, headers, body)
        return _error(404, "Nothing here.")

    def _authorize(self, method: str, query: dict, headers: dict, body: bytes) -> Reply:
        """Sign in, see what the app wants, Allow or Don't allow. Nothing goes back to the app until its
        client_id and back-address check out; after that, problems go back to it as OAuth errors."""
        safe = [("X-Frame-Options", "DENY"), ("Content-Security-Policy", "frame-ancestors 'none'"),
                ("Referrer-Policy", "no-referrer"), ("Cache-Control", "no-store")]
        q = query if method == "GET" else dict(urllib.parse.parse_qsl(body.decode("utf-8", "replace")))
        if self.limits.wait("oauth", "authorize:" + str(q.get("client_id", ""))):
            return Reply(429, page("Slow down", "<p>Too many tries from that app. Try again in a few minutes.</p>"), safe)
        try:
            client, redirect = self.oauth.check(q)
        except OAuthError as e:
            return Reply(400, page("That app can't sign in here", f"<p>{html.escape(e.description)}</p>"), safe)
        problem = self.oauth.problem(q)
        if problem:
            return Reply(302, None, [("Location", self.oauth.back(redirect, q, error=problem)), *safe])
        me = self.accounts.session_user(self._token({"cookie": headers.get("cookie", "")}))
        if not me:
            here = "/oauth/authorize?" + urllib.parse.urlencode({k: v for k, v in q.items() if k not in ("choice", "consent")})
            return Reply(200, signin_page(client["name"], self.signin.available(), here), safe)
        fields = {k: q[k] for k in ("response_type", "client_id", "redirect_uri", "code_challenge",
                                     "code_challenge_method", "scope", "resource", "state") if q.get(k)}
        if method == "GET":
            fields["consent"] = self.oauth.consent_token(fields, me["id"])
            return Reply(200, consent_page(client, redirect, me, fields), safe)
        if not self.oauth.consent_ok(fields, str(q.get("consent", "")), me["id"]):
            return Reply(400, page("That didn't work", "<p>Start again from the app.</p>"), safe)
        if q.get("choice") != "allow":
            return Reply(302, None, [("Location", self.oauth.back(redirect, q, error="access_denied")), *safe])
        code = self.accounts.new_code(client, me["id"], redirect, q["code_challenge"], "whoknows:ask", self.oauth.resource)
        return Reply(302, None, [("Location", self.oauth.back(redirect, q, code=code)), *safe])

    # ------------------------------------------------------------ sign-in

    def _start(self, provider: str, query: dict) -> Reply:
        location, cookie = self.signin.start(provider, query.get("next", "/"), self.web)
        return Reply(302, None, [("Location", location), self._cookie(SIGNIN_COOKIE, cookie, 600, path="/auth")])

    def _callback(self, provider: str, query: dict, headers: dict) -> Reply:
        profile, next_path = self.signin.finish(provider, query, self._signin_cookie(headers))
        if not self._allowed(profile):
            return Reply(403, {"error": "WhoKnows is invite-only for now. Ask whoever runs it to add you."},
                         [self._cookie(SIGNIN_COOKIE, "", 0, path="/auth")])
        if not next_path.startswith("/"):
            return self._hand_off(profile, next_path)
        current = self.accounts.session_user(self._token(headers))
        user = self.accounts.sign_in(profile["provider"], profile["subject"], profile["name"], profile["email"],
                                     profile["login"], user_id=current["id"] if current else None)
        out = [self._cookie(SIGNIN_COOKIE, "", 0, path="/auth"), ("Location", next_path)]
        if not current:
            out.append(self._cookie(SESSION_COOKIE, self.accounts.new_session(user["id"]), 30 * 86400))
        return Reply(302, None, out)

    def _allowed(self, profile: dict) -> bool:
        if not self.allow:
            return True
        login = (profile.get("login") or "").lower()
        email = (profile.get("email") or "").lower()
        return (login and login in self.allow) or (email and (email in self.allow or
                                                              "@" + email.rpartition("@")[2] in self.allow))

    def _hand_off(self, profile: dict, page: str) -> Reply:
        """Back to the web app with a one-time code, never the token itself: URLs end up in history."""
        user = self.accounts.sign_in(profile["provider"], profile["subject"], profile["name"], profile["email"],
                                     profile["login"])
        code = secrets.token_urlsafe(24)
        with self._lock:
            now = self.now()
            self._handoffs = {c: h for c, h in self._handoffs.items() if h[1] > now}
            self._handoffs[code] = (self.accounts.new_session(user["id"]), now + HANDOFF_SECONDS)
        page, _, fragment = page.partition("#")
        page += ("&" if "?" in page else "?") + "wk_code=" + code + ("#" + fragment if fragment else "")
        return Reply(302, None, [self._cookie(SIGNIN_COOKIE, "", 0, path="/auth"), ("Location", page)])

    def _trade(self, data: dict) -> Reply:
        with self._lock:
            handoff = self._handoffs.pop(str(data.get("code", "")), None)
        if not handoff or handoff[1] < self.now():
            return _error(400, "That sign-in code is used up or too old. Sign in again.")
        return _json(200, {"token": handoff[0], "expires_in": 30 * 86400})

    # -------------------------------------------------------------- email

    def _tell(self, owner_id: str, request_id: str) -> None:
        """Tell the request's owner: a Slack DM if they use WhoKnows from Slack, else one email,
        if they want one and haven't had too many this hour. If they're busy, it waits for their digest."""
        if self.accounts.busy_until(owner_id, self.now()):
            self.accounts.hold_notice(request_id, owner_id)
            return
        if self.slack.tell(owner_id, request_id) or self.teams.tell(owner_id, request_id):
            return
        address = self.accounts.email_of(owner_id)
        if not address or not self.accounts.wants_email(owner_id) or self.limits.wait("mail", owner_id):
            return
        req = self.accounts.request(request_id)
        subject, text, html_body = request_email(req["asker_name"], req["team_name"], req["question"], req["path"],
                                                 req["quote"], self._answer_links(req))
        self._send_mail(address, subject, text, html_body)

    def _answer_links(self, req: dict) -> dict:
        token = self.links.make(req["id"], req["owner_id"])
        return {c: f"{self.base_url}/answer/{token}?choice={c}" for c, _ in CHOICES}

    def tick(self) -> None:
        """Once a minute: people who were busy and are free now get one digest of what came in meanwhile, and
        what was read for teams that are gone, or quiet, is deleted."""
        self._let_go()
        for owner_id, request_ids in self.accounts.notices_due(self.now()).items():
            self.accounts.clear_notices(owner_id)
            try:
                self._digest(owner_id, request_ids)
            except Exception as e:  # one person's Slack failing doesn't keep the next person's digest
                print(f"Couldn't send a digest: {type(e).__name__}: {e}", file=sys.stderr)

    def _digest(self, owner_id: str, request_ids: list) -> None:
        """What waited for one person, all at once, wherever they use WhoKnows."""
        requests = [r for r in (self.accounts.request(rid) for rid in request_ids) if r and r["status"] == "pending"]
        for chat in (self.slack, self.teams):  # the ones from a Slack or Teams team go there; the rest by email
            sent = {r["id"] for r in chat.digest(owner_id, requests)}
            requests = [r for r in requests if r["id"] not in sent]
        address = self.accounts.email_of(owner_id)
        if requests and address and self.accounts.wants_email(owner_id):
            self._send_mail(address, *digest_email([(r, self._answer_links(r)) for r in requests]))

    def told_answered(self, request_id: str) -> None:
        """Whoever asked hears how it went, wherever they asked from."""
        for chat in (self.slack, self.teams):
            try:
                chat.answered(request_id)
            except Exception as e:  # the answer is saved, and the asker sees it under Requests either way
                print(f"Couldn't tell someone their request was answered: {type(e).__name__}: {e}", file=sys.stderr)

    def _send_mail(self, address: str, subject: str, text: str, html_body: str) -> None:
        send = lambda: self.mailer.send(address, subject, text, html_body)
        if self.background:
            threading.Thread(target=send, daemon=True).start()
        else:
            send()

    # ------------------------------------------------------- GitHub App

    def _github_setup(self, query: dict) -> Reply:
        """Back from installing the app. The installation only joins the team if GitHub says this person can get at it."""
        safe = [("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer")]
        link = self.links.read(query.get("state", ""))
        team_id = link["r"].removeprefix("gh-install:") if link and link["r"].startswith("gh-install:") else None
        if not self.gh_app.on or not team_id or self.accounts.role(team_id, link["u"]) != "owner":
            return Reply(400, page("That didn't work", "<p>Start again from WhoKnows, with Connect private repos.</p>"), safe)
        if query.get("setup_action") == "request":
            return Reply(200, page("Waiting on your organization",
                                   "<p>An owner of the organization has to approve the install. Once they do, start again "
                                   "from WhoKnows.</p>"), safe)
        try:
            mine = self.gh_app.installations_of(query.get("code", ""))
            installation = int(query.get("installation_id", "0"))
        except (GitHubAppError, ValueError) as e:
            return Reply(400, page("That didn't work", f"<p>{html.escape(str(e))}</p>"), safe)
        if installation not in mine:
            return Reply(403, page("That isn't yours", "<p>GitHub says you can't get at that installation.</p>"), safe)
        self.accounts.add_installation(team_id, installation, mine[installation], link["u"])
        if self.app_url:  # back to the app, where the owner picks which repo to connect
            back = f"{self.app_url}?team={urllib.parse.quote(team_id)}&tab=team&private=1"
            return Reply(302, None, [("Location", back), *safe])
        team = self.accounts.team(team_id)
        return Reply(200, page("Private repos are ready", (
            f"<p>{html.escape(team['name'])} can now connect private repos from <strong>{html.escape(mine[installation])}"
            "</strong> that you gave the app, the same way as public ones: owner/name.</p><p>WhoKnows reads their commit "
            "messages, which files changed, and CODEOWNERS. Nothing else.</p>")), safe)

    def _github_webhook(self, headers: dict, body: bytes) -> Reply:
        if not self.gh_app.on or not self.gh_app.verify(headers, body):
            return Reply(401, {"error": "That isn't from GitHub."})
        event = json.loads(body or b"{}")
        if headers.get("x-github-event") == "installation" and event.get("action") in ("deleted", "suspend"):
            installation = event.get("installation", {}).get("id")
            if installation:
                self.gh_app.forget(installation)
                for team_id in self.accounts.drop_installation(installation):
                    self.forget_team(team_id)
        if headers.get("x-github-event") == "installation_repositories" and event.get("action") == "removed":
            installation = event.get("installation", {}).get("id")
            if installation:
                self.gh_app.forget(installation)  # the tokens we hold, then see for ourselves what's still ours to read
                for repo in event.get("repositories_removed") or []:
                    self.reader.again(str(repo.get("full_name", "")))
        return Reply(200, {"ok": True})

    def _answer_page(self, method: str, token: str, query: dict, body: bytes) -> Reply:
        """Opening the link only shows the request; the button on the page answers it."""
        safe = [("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer")]
        link = self.links.read(token)
        req = self.accounts.request(link["r"]) if link else None
        if not req or req["owner_id"] != link["u"]:
            return Reply(404, page("That link doesn't work", "<p>It may have run out. Open WhoKnows to see what's waiting.</p>"),
                         safe)
        labels = dict(CHOICES)
        if method == "POST":
            choice = dict(urllib.parse.parse_qsl(body.decode("utf-8", "replace"))).get("choice", "")
            if choice not in labels:
                return Reply(400, page("Pick one", "<p>Go back to the email and pick a choice.</p>"), safe)
            try:
                self.accounts.answer(req["team_id"], req["id"], req["owner_id"], choice)
                self.told_answered(req["id"])
            except AccountError as e:
                return Reply(409, page("Already answered", f"<p>{html.escape(str(e))}</p>"), safe)
            done = {"always": f"{req['asker_name']} sees the quote, and their agent quotes you from now on.",
                    "once": f"{req['asker_name']} sees that one quote. Next time their agent asks again.",
                    "deny": f"Nothing was shared. {req['asker_name']} sees that you declined."}[choice]
            return Reply(200, page(f"{labels[choice]}: done", f"<p>{html.escape(done)}</p>"), safe)
        if req["status"] != "pending" or req["expired"]:
            return Reply(200, page("Already answered", "<p>This one's settled, or too old. They can ask again.</p>"), safe)
        choice = query.get("choice") if query.get("choice") in labels else "once"
        e = html.escape
        message = (f"<p><strong>{e(req['asker_name'])}</strong> asked in {e(req['team_name'])}: "
                   f"&ldquo;{e(req['question'])}&rdquo;</p><p>Their agent would like to share this:</p>"
                   f"<blockquote style=\"margin:0 0 24px;padding:14px 18px;border-radius:14px;background:#e9e8e3\">"
                   f"&ldquo;{e(req['quote'])}&rdquo;</blockquote>")
        buttons = "".join(
            f'<button name="choice" value="{c}" style="margin:0 8px 8px 0;min-height:44px;padding:0 20px;border-radius:999px;'
            + ("border:1px solid #0f0f0f;background:#0f0f0f;color:#f2f1ed;" if c == choice else
               "border:1px solid #0f0f0f;background:transparent;color:#0f0f0f;")
            + f'font:500 15px system-ui,sans-serif;cursor:pointer">{e(label)}</button>' for c, label in CHOICES)
        form = f'<form method="post" action="/answer/{e(token)}">{buttons}</form>'
        return Reply(200, page(f"{labels[choice]}?", message, form), safe)

    # ---------------------------------------------------------- the agents

    def _ask(self, team_id: str, me: dict, data: dict) -> Reply:
        try:
            return _json(200, self.ask_for(team_id, me["id"], str(data.get("question", ""))))
        except AskError as e:
            return _error(e.status, str(e))

    def notice_for(self, user_id: str) -> dict | None:
        """The first change this person hasn't been told about yet, one at a time."""
        return next((n for n in (notice(self.files_from), votes_notice(self.votes_from))
                     if not self.accounts.saw_notice(user_id, n["id"])), None)

    # -------------------------------------------------- was this the right person?

    def _votable(self, team_id: str, user_id: str, question: str, topic: list[str], first: str | None) -> dict:
        """What an answer needs to be voted on: a signed ticket that says what it was about and who it named first, so
        nobody can vote on an answer they never got, and who else it could be. Nothing before the day in the notice,
        or when the question has a key in it, whose pieces would be kept with the topic."""
        others = [{"id": m["id"], "name": m["name"]} for m in self.accounts.members(team_id) if m["id"] != user_id]
        kept = " ".join(sorted(w[:40] for w in topic if not w.isdigit())[:TOPIC_WORDS])  # never a number someone pasted
        if self.now() < self.votes_from or not kept or not others or looks_secret(question):
            return {}
        named = next((m for m in others if m["id"] == first), None)
        ticket = self.links.make(f"vote:{team_id}:{named['id'] if named else ''}:{kept}", user_id, now=self.now(),
                                 seconds=VOTE_DAYS * 24 * 3600)
        return {"vote": {"ticket": ticket, "named": named, "others": [m for m in others if m != named]}}

    def vote(self, user_id: str, ticket, said, right=None, team_id: str | None = None) -> dict:
        """What someone says about an answer they got: yes, no (and who was right, if they know), or undo."""
        link = self.links.read(ticket if isinstance(ticket, str) else "", self.now())
        kind, _, rest = str((link or {}).get("r", "")).partition(":")
        if kind != "vote" or link["u"] != user_id:
            raise AccountError("Ask again to say who was right. This answer is too old, or it isn't yours.")
        team, named, topic = rest.split(":", 2)
        if team_id not in (None, team) or self.accounts.role(team, user_id) is None:
            raise AccountError("You're not on that team.")
        if said not in ("yes", "no", "undo") or not isinstance(right, (str, type(None))) or (said == "yes" and not named):
            raise AccountError("Say yes, no or undo.")
        if said == "undo":
            self.accounts.unvote(team, user_id, topic.split())
        else:
            person = named if said == "yes" else right or None
            if said == "no" and person == named:
                raise AccountError("That's who the answer named.")
            self.accounts.vote(team, user_id, topic.split(), named or None, person)
        others = [{"id": m["id"], "name": m["name"]} for m in self.accounts.members(team) if m["id"] not in (user_id, named)]
        return {"said": said, "others": others, **self._right_so_far(team)}

    def _right_so_far(self, team_id: str) -> dict:
        """How often the team's answers were right. Not until there are enough votes that a new one doesn't give away
        what somebody just said."""
        so_far = self.accounts.right_so_far(team_id)
        return {"right_so_far": so_far} if so_far["votes"] >= FEWEST_VOTES else {}

    def ask_for(self, team_id: str, user_id: str, question: str, summary: bool = True) -> dict:
        """One member's agent asks everyone else's: the answer, with anything held back turned into requests.
        The web app, Slack, Teams and MCP all come through here. With a summarizer, the answer also gets a few
        plain words written from the quotes its owners shared (never from what's held back)."""
        question = " ".join(question.split())
        if not question:
            raise AskError(400, "Ask something.")
        if len(question) > MAX_QUESTION:
            raise AskError(400, f"Keep it under {MAX_QUESTION} characters.")
        if not self.accounts.connections(team_id):
            raise AskError(409, "Connect a repo first, so the agents have something to know.")
        now = {"rules": self.accounts.rules(team_id), "notes": self.accounts.notes(team_id), "votes": self.accounts.votes(team_id)}
        try:
            try:
                result = self.team_agents(team_id).ask(user_id, question, **now)
            except Closed:  # newer agents took over between finding these and asking them
                result = self.team_agents(team_id).ask(user_id, question, **now)
        except StillReading:
            raise AskError(503, "Your agents are reading your repos for the first time. Ask again in a minute.") from None
        except SourceError as e:
            raise AskError(502, f"Couldn't read a connected repo: {e}.") from None
        result.update(self._votable(team_id, user_id, question, result.pop("topic"), result.pop("first")))
        unread = [{"repo": c["ref"], "why": c.get("error", "still being read for the first time")}
                  for c in self.repo_states(team_id) if c["state"] != "ready"]
        if unread:  # the others answered, so say what this answer is missing
            result["unread"] = unread
        # What an ask-first teammate's agent wanted to share waits for their yes. The asker only learns who.
        waiting = []
        for held in result.pop("held"):
            rid, new = self.accounts.hold(team_id, held["owner"], user_id, question, held["path"], held["text"])
            free_at = self.accounts.busy_until(held["owner"], self.now())
            waiting.append({"person": held["person"], "request": rid, **({"busy_until": free_at} if free_at else {})})
            result["notified"] += new
            if new:
                try:
                    self._tell(held["owner"], rid)
                except Exception as e:  # Slack is down, say. The answer still goes out, and tick() tells them soon
                    print(f"Couldn't tell someone about a request, trying again: {type(e).__name__}: {e}", file=sys.stderr)
                    self.accounts.hold_notice(rid, held["owner"])
        result["waiting"] = waiting
        # Anyone not yet told about a change hears it here, once, in whatever app they asked from.
        if note := self.notice_for(user_id):
            result["notice"] = note
            self.accounts.mark_notice(user_id, note["id"])
        if summary and self.summarize and result["quotes"]:
            try:
                text = self.summarize(question, result["quotes"])
            except Exception as e:  # an extra, never worth losing the answer over
                print(f"No short answer: {type(e).__name__}: {e}", file=sys.stderr)
                text = None
            if text:
                result["summary"] = text
        return result

    def _source(self, team_id: str, connection: dict) -> tuple:
        """Where a connected repo is read from: a key for its readings, and what makes the source when it's time to.
        A private one only through this team's own installation, which is part of the key: a team without that
        installation can't come across what was read with it."""
        ref = connection["ref"]
        if self.source_for:
            return ("test", ref.lower()), lambda folder, last: self.source_for(connection)
        if connection["kind"] != "github-app":  # public: a clone with no token at all, so it can't be a private one
            return ("public", ref.lower()), lambda folder, last: (last or Clone(folder, ref, now=self.now) if self.clone
                                                                  else GitHub(ref))
        owner, _, name = ref.partition("/")
        installation = self.accounts.installation_for(team_id, owner)

        def private(folder, last):
            if installation is None:
                raise Gone(f"{ref} came through a GitHub App installation this team no longer has")
            try:
                token = self.gh_app.repo_token(installation, name)
            except GitHubAppError as e:
                raise (Gone if isinstance(e, NoAccess) else SourceError)(str(e).rstrip(".")) from None
            if not self.clone:
                return GitHub(ref, token=token)
            if last:
                last.token = last.api.token = token
            return last or Clone(folder, ref, token=token, now=self.now)

        return ("app", installation, ref.lower()), private

    def connect_repo(self, team_id: str, user_id: str, repo: str) -> dict:
        """Connect owner/repo: through the team's GitHub App installation for that owner if it has one
        (and the app can see the repo), otherwise as a public repo."""
        ref = str(repo or "").strip().removeprefix("https://github.com/").removesuffix(".git").strip("/")
        owner, _, name = ref.partition("/")
        installation = self.accounts.installation_for(team_id, owner) if self.gh_app.on and name else None
        if installation is not None and self.accounts.role(team_id, user_id) is not None:
            try:
                self.gh_app.repo_token(installation, name)
            except GitHubAppError as e:
                raise AccountError(str(e)) from None
            return self.accounts.connect(team_id, user_id, "github-app", ref)
        return self.accounts.connect(team_id, user_id, "github", ref)

    def forget_team(self, team_id: str) -> None:
        """Drop a team's built agents, when its data is deleted."""
        with self._lock:
            built = self._built.pop(team_id, None)
            self._asked.pop(team_id, None)
        if built:
            built[2].close()

    def close(self) -> None:
        """Finish reading, and delete everything read from connected repos."""
        self.reader.close()
        for team_id in list(self._built):
            self.forget_team(team_id)

    def _let_go(self) -> None:
        """Agents of teams that were deleted or have gone quiet, and readings no team has connected anymore."""
        teams = self.accounts.connected()
        for team_id in {*self._built, *self._asked}:
            if team_id not in teams or self.now() - self._asked.get(team_id, 0) > IDLE_AFTER:
                self.forget_team(team_id)
        self.reader.keep_only({self._source(t, c)[0] for t, conns in teams.items() for c in conns}, IDLE_AFTER)

    def want(self, team_id: str) -> list[tuple]:
        """Say this team's repos are needed, which reads any that are due in the background. Returns their keys."""
        # Files are read only once everyone has had a week's notice (notice.py).
        files, keys = self.now() >= self.files_from, []
        for c in self.accounts.connections(team_id):
            key, make = self._source(team_id, c)
            self.reader.want(key, make, files)
            keys.append(key)
        return keys

    def _made_from(self, team_id: str, keys: list) -> tuple:
        return (self.accounts.team(team_id)["version"], tuple((k, self.reader.rev(k)) for k in keys))

    def team_agents(self, team_id: str) -> MemberTeam:
        """The team's agents, as of the last good reading of its repos. Never waits on GitHub, but for the very
        first reading (and then only FIRST_READ seconds). Someone joining or leaving, or a repo connected or taken
        away, counts right away; new commits count once they've been read and the agents remade, in the background."""
        self._asked[team_id] = self.now()
        keys = self.want(team_id)
        if not any(self.reader.rev(k) > 0 for k in keys):
            self.reader.wait(keys, FIRST_READ)
        made_from = self._made_from(team_id, keys)
        if not any(rev > 0 for _, rev in made_from[1]):
            states = [self.reader.state(k) for k in keys]
            problem = next((st["error"] for st in states if st["state"] == "error"), None)
            if problem:
                raise SourceError(problem)
            raise StillReading()
        built = self._built.get(team_id)
        if built and built[0] == made_from:
            return built[2]
        readable = lambda made: {k for k, rev in made[1] if rev > 0}
        if built and built[0][0] == made_from[0] and readable(built[0]) == readable(made_from):
            self._remake(team_id)  # only newer commits, so these will do until the new ones are made
            return built[2]
        return self._build(team_id)

    def _read_again(self, key: tuple) -> None:
        """A repo has news: remake the agents of the teams that have it, on the reading thread. Until they're
        ready, questions are answered by the ones there are."""
        for team_id in list(self._asked):
            if self.accounts.team(team_id) and any(self._source(team_id, c)[0] == key for c in self.accounts.connections(team_id)):
                self._remake(team_id)

    def _remake(self, team_id: str) -> None:
        """Make a team's agents on a reading thread, unless that's already waiting to happen. If it fails, the next
        question tries again."""
        with self._lock:
            if team_id in self._remaking:
                return
            self._remaking.add(team_id)

        def work():
            with self._lock:
                self._remaking.discard(team_id)  # first, so news that comes in from here on isn't missed
            self._build(team_id)

        self.reader.soon(work)

    def _get_ready(self, team_id: str) -> None:
        """Someone's looking at this team: read what's due, and have its agents made before anyone asks."""
        self._asked[team_id] = self.now()
        if any(self.reader.rev(k) > 0 for k in self.want(team_id)) and team_id not in self._built:
            self._remake(team_id)

    def _build(self, team_id: str) -> MemberTeam:
        with self._lock:
            lock = self._building.setdefault(team_id, threading.Lock())
        with lock:  # one build per team at a time; other teams aren't held up
            keys = [self._source(team_id, c)[0] for c in self.accounts.connections(team_id)]
            made_from = self._made_from(team_id, keys)
            built = self._built.get(team_id)
            if built and built[0] == made_from:
                return built[2]
            members = []
            for m in self.accounts.members(team_id):
                logins, emails = self.accounts.handles(m["id"])
                members.append({"id": m["id"], "name": m["name"], "logins": logins, "emails": emails})
            read = [r for r in (self.reader.load(k) for k in keys) if r is not None]
            team = MemberTeam(members, read)
            with self._lock:
                if team_id not in self._asked:  # deleted, or let go, while its agents were being made
                    return team
                self._built[team_id] = (made_from, self.now(), team)
        if built:
            built[2].close()
        return team

    def _members(self, team_id: str, user_id: str, role: str) -> list[dict]:
        """Who's on the team, with how many commits each agent knows: your own, and everyone's if you're an owner,
        since a 0 is something to fix (usually someone who commits with an address GitHub doesn't know is theirs)."""
        built = self._built.get(team_id)
        known = built[2].commits if built and any(rev > 0 for _, rev in built[0][1]) else {}
        return [{**m, **({"commits": known[m["id"]]} if m["id"] in known and (role == "owner" or m["id"] == user_id) else {})}
                for m in self.accounts.members(team_id)]

    def repo_states(self, team_id: str) -> list[dict]:
        """Each connected repo, with whether it's been read yet and what went wrong if it couldn't be."""
        return [{**c, **self.reader.state(self._source(team_id, c)[0])} for c in self.accounts.connections(team_id)]


def read_json(body: bytes):
    """A request's JSON, or ValueError: also for brackets nested past what Python can follow, and for halves of
    characters ("\\ud800"), which are JSON but not text and can't be stored."""
    try:
        data = json.loads(body)
        json.dumps(data, ensure_ascii=False).encode()
        return data
    except RecursionError:
        raise ValueError("nested too deep") from None


def _slow_down(seconds: int) -> Reply:
    minutes = (seconds + 59) // 60
    when = f"{minutes} minute{'s' if minutes != 1 else ''}" if minutes < 120 else f"{(minutes + 59) // 60} hours"
    return Reply(429, {"error": f"That's a lot at once. Try again in {when}."}, [("Retry-After", str(seconds))])


def serve(app: App, host: str = "127.0.0.1", port: int = 8400) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        server_version = "WhoKnows"
        sys_version = ""
        timeout = 30  # a connection that says nothing is let go, so idle ones can't pile up

        def _go(self):
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 <= length <= MAX_BODY:
                reply = _error(413, "That's too much to send at once.")
            else:
                try:
                    reply = app.handle(self.command, self.path, dict(self.headers.items()), self.rfile.read(length))
                except Exception as e:  # never a stack trace to the client
                    print(f"Request failed: {type(e).__name__}: {e}", file=sys.stderr)
                    reply = _error(500, "Something went wrong on our side.")
            page_html = isinstance(reply.body, str)  # the answer pages; everything else is JSON
            data = b"" if reply.body is None else reply.body.encode() if page_html else json.dumps(reply.body).encode()
            self.send_response(reply.status)
            for name, value in reply.headers:
                self.send_header(name, value)
            if reply.body is not None:
                self.send_header("Content-Type", "text/html; charset=utf-8" if page_html else "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            try:
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)
            except ConnectionError:
                self.close_connection = True  # they closed the tab; nothing to say and no one to say it to

        do_GET = do_POST = do_DELETE = do_HEAD = do_OPTIONS = _go

        def log_message(self, fmt, *args):
            pass  # no request log: URLs carry sign-in codes

    class Server(ThreadingHTTPServer):
        request_queue_size = 128  # Python's own is 5: a whole team asking in the same second got dropped connections

    return Server((host, port), Handler)


def main() -> int:
    secret = os.environ.get("WHOKNOWS_SECRET", "")
    if len(secret) < 32:
        print("Set WHOKNOWS_SECRET to at least 32 random characters first.", file=sys.stderr)
        return 1
    base = os.environ.get("WHOKNOWS_BASE_URL", "http://localhost:8400")
    try:
        seal = Seal(secret.encode())
    except SealError as e:
        print(e, file=sys.stderr)
        return 1
    accounts = Accounts(os.environ.get("WHOKNOWS_ACCOUNTS_DB", "data/accounts.db"), seal=seal)
    signin = SignIn(base, secret.encode())
    if not signin.available():
        print("No way to sign in is set up: set WHOKNOWS_GITHUB_CLIENT_ID and _SECRET (or Google, Microsoft).",
              file=sys.stderr)
        return 1
    if not base.startswith(("https://", "http://localhost", "http://127.0.0.1")):
        print(f"WHOKNOWS_BASE_URL should start with https:// (it's {base!r}), or sign-in can't come back.",
              file=sys.stderr)
        return 1
    try:
        web = web_origin(os.environ.get("WHOKNOWS_WEB_ORIGIN"))
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    allow = allow_list(os.environ.get("WHOKNOWS_ALLOW"))
    try:
        backups = backups_from_env()
    except BackupError as e:  # half set up would look like it's on until the day it's needed
        print(f"Can't start: {e}.", file=sys.stderr)
        return 1
    mailer = mailer_from_env()
    app = App(accounts, signin, base, allow=allow, web=web, mailer=mailer, slack_env=dict(os.environ),
              app_url=os.environ.get("WHOKNOWS_APP_URL"), gh_app_env=dict(os.environ), teams_env=dict(os.environ),
              summarize=summarizer_from_env(), reading_folder=Path(tempfile.gettempdir()) / "whoknows-api", backups=backups)
    host, port = os.environ.get("WHOKNOWS_HOST", "127.0.0.1"), int(os.environ.get("PORT", "8400"))
    server = serve(app, host, port)
    for team_id in accounts.connected():  # read everyone's repos now, so nobody's first question after a restart waits
        app.want(team_id)
    print(f"WhoKnows API on http://{host}:{port} (public address {base}). "
          f"Sign in with: {', '.join(p['name'] for p in signin.available())}. "
          f"{f'Only {len(allow)} people or domains may sign in.' if allow else 'Anyone may sign up.'}"
          f"{f' Web app: {web}.' if web else ''}"
          f"{' Emails go through Resend.' if not isinstance(mailer, LogMailer) else ' Emails go to this log (no RESEND_API_KEY).'}"
          f"{' Slack is on.' if app.slack.on else ''}{' Microsoft Teams is on.' if app.teams.on else ''}"
          f"{' Private repos are on (GitHub App).' if app.gh_app.on else ''}"
          f"{' The database is backed up every night.' if backups else ' The database is NOT backed up (docs/hosting.md, Backups).'}")

    def ticking():  # digests for people who were busy and are free now
        while True:
            time.sleep(60)
            try:
                app.tick()
            except Exception as e:  # keep ticking; the log says what broke
                print(f"tick failed: {type(e).__name__}: {e}", file=sys.stderr)
            try:
                if backups and (made := backups.tick(accounts.copy_to)):
                    print(f"Backed up the database: {made}")
            except Exception as e:
                print(f"BACKUP FAILED, trying again in an hour: {e}", file=sys.stderr)

    threading.Thread(target=ticking, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    # `python -m whoknows.api` runs this file as __main__, a second copy of the module. mcp.py, slack.py and
    # msteams.py import whoknows.api, so their `except AskError` would never match the AskError this copy
    # raises: the error escaped as a 500 instead of the readable message. Run the real module's main instead.
    from whoknows.api import main as _main

    raise SystemExit(_main())
