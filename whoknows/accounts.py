"""People, teams and what they connected, for real teams instead of the demo.

Everything a hosted WhoKnows has to remember about who's who lives here, in
SQLite: the people who signed up and the accounts they signed in with
(GitHub, Google, Microsoft), the teams they made, who's on each one, invite
codes, sign-in sessions, the repos a team connected, each person's notes for
their own agent, their sharing rules, the requests waiting on their yes, and
the Slack workspaces WhoKnows is installed in.

Nothing in it is shared between teams. Session tokens are stored only as a
hash, so a copy of the database can't be used to sign in as anyone, and invite
codes expire.

Standard library only. Not part of the browser bundle (no sqlite3 there).
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path

SESSION_DAYS = 30
INVITE_DAYS = 7
REQUEST_DAYS = 7
KEEP_VOTES_DAYS = 365  # then a vote on an answer is deleted (also on the privacy page): who knows what changes
KEEP_REQUESTS_DAYS = 30  # then a request, answered or not, is deleted (the privacy page says so)
MAX_NOTES = 4000  # characters a person's notes for their agent may run to
DAY = 86400

# How a person answers a request, in the order they're shown.
CHOICES = [("always", "Always allow"), ("once", "Allow once"), ("deny", "Deny")]


class AccountError(ValueError):
    """Something a person asked for that can't be done. The text says why, in words for them."""


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS identities (
    provider TEXT NOT NULL, subject TEXT NOT NULL, user_id TEXT NOT NULL REFERENCES users(id),
    login TEXT, email TEXT, PRIMARY KEY (provider, subject));
CREATE TABLE IF NOT EXISTS teams (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, created_by TEXT NOT NULL REFERENCES users(id), created REAL NOT NULL,
    version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS members (
    team_id TEXT NOT NULL REFERENCES teams(id), user_id TEXT NOT NULL REFERENCES users(id),
    role TEXT NOT NULL, joined REAL NOT NULL, PRIMARY KEY (team_id, user_id));
CREATE TABLE IF NOT EXISTS invites (
    code_hash TEXT PRIMARY KEY, team_id TEXT NOT NULL REFERENCES teams(id), created_by TEXT NOT NULL,
    expires REAL NOT NULL, uses_left INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS connections (
    id TEXT PRIMARY KEY, team_id TEXT NOT NULL REFERENCES teams(id), added_by TEXT NOT NULL,
    kind TEXT NOT NULL, ref TEXT NOT NULL, created REAL NOT NULL, UNIQUE (team_id, kind, ref));
CREATE TABLE IF NOT EXISTS rules (
    team_id TEXT NOT NULL REFERENCES teams(id), owner_id TEXT NOT NULL, viewer TEXT NOT NULL,
    choice TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY (team_id, owner_id, viewer));
CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY, team_id TEXT NOT NULL REFERENCES teams(id), owner_id TEXT NOT NULL,
    asker_id TEXT NOT NULL, question TEXT NOT NULL, path TEXT NOT NULL, quote TEXT NOT NULL,
    status TEXT NOT NULL, created REAL NOT NULL, answered REAL);
CREATE TABLE IF NOT EXISTS notes (
    team_id TEXT NOT NULL REFERENCES teams(id), user_id TEXT NOT NULL, text TEXT NOT NULL,
    updated REAL NOT NULL, PRIMARY KEY (team_id, user_id));
CREATE TABLE IF NOT EXISTS votes (
    team_id TEXT NOT NULL REFERENCES teams(id), voter_id TEXT NOT NULL, topic TEXT NOT NULL,
    named_id TEXT, right_id TEXT, created REAL NOT NULL, PRIMARY KEY (team_id, voter_id, topic));
CREATE TABLE IF NOT EXISTS prefs (
    user_id TEXT PRIMARY KEY REFERENCES users(id), email_requests INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS slack_workspaces (
    slack_team TEXT PRIMARY KEY, team_id TEXT NOT NULL REFERENCES teams(id), name TEXT NOT NULL,
    bot_token TEXT, installed_by TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS gh_installations (
    team_id TEXT NOT NULL REFERENCES teams(id), installation_id INTEGER NOT NULL, account TEXT NOT NULL,
    added_by TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY (team_id, installation_id));
CREATE TABLE IF NOT EXISTS ms_tenants (
    tenant_id TEXT PRIMARY KEY, team_id TEXT NOT NULL REFERENCES teams(id), name TEXT NOT NULL,
    installed_by TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS ms_people (
    user_id TEXT PRIMARY KEY REFERENCES users(id), tenant_id TEXT NOT NULL, bf_id TEXT NOT NULL,
    service_url TEXT NOT NULL, conversation_id TEXT);
CREATE TABLE IF NOT EXISTS oauth_clients (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, redirect_uris TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS oauth_codes (
    code_hash TEXT PRIMARY KEY, client_id TEXT NOT NULL, user_id TEXT NOT NULL REFERENCES users(id),
    redirect_uri TEXT NOT NULL, challenge TEXT NOT NULL, scope TEXT NOT NULL, resource TEXT NOT NULL,
    client_name TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS oauth_tokens (
    token_hash TEXT PRIMARY KEY, kind TEXT NOT NULL, family TEXT NOT NULL, client_id TEXT NOT NULL,
    client_name TEXT NOT NULL, user_id TEXT NOT NULL REFERENCES users(id), scope TEXT NOT NULL,
    resource TEXT NOT NULL, expires REAL NOT NULL, created REAL NOT NULL, used INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS busy (
    user_id TEXT PRIMARY KEY REFERENCES users(id), quiet_from TEXT, quiet_to TEXT, tz TEXT, busy_until REAL);
CREATE TABLE IF NOT EXISTS held_notices (
    request_id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS seen_notices (
    user_id TEXT NOT NULL REFERENCES users(id), notice TEXT NOT NULL, seen REAL NOT NULL,
    PRIMARY KEY (user_id, notice));
CREATE INDEX IF NOT EXISTS requests_owner ON requests (team_id, owner_id, status);
"""

REPO = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")


class Accounts:
    def __init__(self, path, seal=None):
        """seal (seal.Seal) encrypts the tokens other services trust us with. The server always passes one."""
        self.seal = seal
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        self._lock = threading.Lock()  # the API server answers from several threads
        if seal:  # tokens saved before sealing existed get sealed now
            for row in self._all("SELECT slack_team, bot_token FROM slack_workspaces WHERE bot_token IS NOT NULL"):
                self._do("UPDATE slack_workspaces SET bot_token = ? WHERE slack_team = ?",
                         (seal.close(row["bot_token"]), row["slack_team"]))

    def close(self) -> None:
        with self._lock:  # closing under a query that's running on another thread crashes Python itself
            self.db.close()

    def copy_to(self, path) -> None:
        """A copy of the whole database as it is this moment, for backup.py. Safe while the server is busy."""
        copy = sqlite3.connect(str(path))
        try:
            with self._lock:
                self.db.backup(copy)
        finally:
            copy.close()

    def _do(self, sql: str, args=()):
        with self._lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    def _all(self, sql: str, args=()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def _one(self, sql: str, args=()) -> dict | None:
        rows = self._all(sql, args)
        return rows[0] if rows else None

    # ------------------------------------------------------------ people

    def sign_in(self, provider: str, subject: str, name: str, email: str | None = None, login: str | None = None,
                user_id: str | None = None) -> dict:
        """The person behind a provider account, made the first time they sign in. With user_id (someone already
        signed in), the account is linked to them instead, so a Google user can add their GitHub."""
        subject = str(subject)
        email = (email or "").strip().lower() or None
        login = (login or "").strip().lower() or None
        known = self._one("SELECT user_id FROM identities WHERE provider = ? AND subject = ?", (provider, subject))
        if known:
            if user_id and known["user_id"] != user_id:
                raise AccountError(f"That {provider} account already belongs to someone else on WhoKnows.")
            self._do("UPDATE identities SET login = ?, email = ? WHERE provider = ? AND subject = ?",
                     (login, email, provider, subject))
            return self.user(known["user_id"])
        if user_id is None:
            user_id = _id("u")
            self._do("INSERT INTO users (id, name, email, created) VALUES (?, ?, ?, ?)",
                     (user_id, (name or login or "Someone").strip()[:80], email, time.time()))
        elif self.user(user_id) is None:
            raise AccountError("Sign in again first.")
        self._do("INSERT INTO identities (provider, subject, user_id, login, email) VALUES (?, ?, ?, ?, ?)",
                 (provider, subject, user_id, login, email))
        return self.user(user_id)

    def user(self, user_id: str) -> dict | None:
        user = self._one("SELECT id, name, email FROM users WHERE id = ?", (user_id,))
        if user:
            user["identities"] = self._all("SELECT provider, login, email FROM identities WHERE user_id = ?", (user_id,))
        return user

    def user_by_identity(self, provider: str, subject: str) -> dict | None:
        row = self._one("SELECT user_id FROM identities WHERE provider = ? AND subject = ?", (provider, str(subject)))
        return self.user(row["user_id"]) if row else None

    def handles(self, user_id: str) -> tuple[set[str], set[str]]:
        """A person's GitHub logins and email addresses, to find their commits by."""
        logins, emails = set(), set()
        user = self.user(user_id) or {"identities": []}
        if user.get("email"):
            emails.add(user["email"])
        for i in user["identities"]:
            if i["provider"] == "github" and i["login"]:
                logins.add(i["login"])
            if i["email"]:
                emails.add(i["email"])
        return logins, emails

    # ---------------------------------------------------------- sessions

    def new_session(self, user_id: str) -> str:
        token = secrets.token_urlsafe(32)
        self._do("INSERT INTO sessions (token_hash, user_id, expires) VALUES (?, ?, ?)",
                 (_hash(token), user_id, time.time() + SESSION_DAYS * DAY))
        return token

    def session_user(self, token: str | None) -> dict | None:
        if not token:
            return None
        row = self._one("SELECT user_id, expires FROM sessions WHERE token_hash = ?", (_hash(token),))
        if not row or row["expires"] < time.time():
            return None
        return self.user(row["user_id"])

    def end_session(self, token: str) -> None:
        self._do("DELETE FROM sessions WHERE token_hash = ?", (_hash(token),))

    # ------------------------------------------------------------- teams

    def create_team(self, user_id: str, name: str) -> dict:
        name = " ".join(str(name or "").split())[:60]
        if not name:
            raise AccountError("Give the team a name.")
        team_id = _id("t")
        now = time.time()
        self._do("INSERT INTO teams (id, name, created_by, created) VALUES (?, ?, ?, ?)", (team_id, name, user_id, now))
        self._do("INSERT INTO members (team_id, user_id, role, joined) VALUES (?, ?, 'owner', ?)", (team_id, user_id, now))
        return self.team(team_id)

    def team(self, team_id: str) -> dict | None:
        return self._one("SELECT id, name, created_by, version FROM teams WHERE id = ?", (team_id,))

    def teams_of(self, user_id: str) -> list[dict]:
        return self._all("SELECT t.id, t.name, m.role FROM teams t JOIN members m ON m.team_id = t.id "
                         "WHERE m.user_id = ? ORDER BY m.joined", (user_id,))

    def role(self, team_id: str, user_id: str) -> str | None:
        row = self._one("SELECT role FROM members WHERE team_id = ? AND user_id = ?", (team_id, user_id))
        return row["role"] if row else None

    def members(self, team_id: str) -> list[dict]:
        return self._all("SELECT u.id, u.name, m.role FROM members m JOIN users u ON u.id = m.user_id "
                         "WHERE m.team_id = ? ORDER BY m.joined", (team_id,))

    def _touch(self, team_id: str) -> None:
        """Bump the team's version, so whatever was built from its old shape is rebuilt."""
        self._do("UPDATE teams SET version = version + 1 WHERE id = ?", (team_id,))

    def leave(self, team_id: str, user_id: str) -> None:
        """A team its only owner leaves passes to whoever joined it first, and one its last member leaves is deleted."""
        self._pass_on(team_id, user_id)
        self._do("DELETE FROM members WHERE team_id = ? AND user_id = ?", (team_id, user_id))
        self._do("DELETE FROM rules WHERE team_id = ? AND (owner_id = ? OR viewer = ?)", (team_id, user_id, user_id))
        self._do("DELETE FROM notes WHERE team_id = ? AND user_id = ?", (team_id, user_id))
        self._do("DELETE FROM requests WHERE team_id = ? AND status = 'pending' AND (owner_id = ? OR asker_id = ?)",
                 (team_id, user_id, user_id))
        self._do("DELETE FROM votes WHERE team_id = ? AND ? IN (voter_id, named_id, right_id)", (team_id, user_id))
        if self.members(team_id):
            self._touch(team_id)
        else:  # nobody could ever get at it again, so it isn't kept
            self._drop_team(team_id)

    def _pass_on(self, team_id: str, user_id: str) -> dict | None:
        """Someone who's going was the team's only owner: whoever joined first after them is the owner now."""
        members = self.members(team_id)  # in the order they joined
        others = [m for m in members if m["id"] != user_id]
        if len(others) == len(members) or not others or any(m["role"] == "owner" for m in others):
            return None
        self._do("UPDATE members SET role = 'owner' WHERE team_id = ? AND user_id = ?", (team_id, others[0]["id"]))
        return others[0]

    # ----------------------------------------------------------- invites

    def invite(self, team_id: str, user_id: str, uses: int = 25) -> dict:
        if self.role(team_id, user_id) != "owner":
            raise AccountError("Only the team's owners can invite people.")
        code = secrets.token_urlsafe(9)
        expires = time.time() + INVITE_DAYS * DAY
        self._do("INSERT INTO invites (code_hash, team_id, created_by, expires, uses_left) VALUES (?, ?, ?, ?, ?)",
                 (_hash(code), team_id, user_id, expires, max(1, min(uses, 200))))
        return {"code": code, "expires": expires}

    def join(self, code: str, user_id: str) -> dict:
        row = self._one("SELECT team_id, expires, uses_left FROM invites WHERE code_hash = ?", (_hash(str(code)),))
        if not row or row["expires"] < time.time() or row["uses_left"] < 1:
            raise AccountError("That invite doesn't work anymore. Ask for a new one.")
        if self.role(row["team_id"], user_id) is None:
            self._do("INSERT INTO members (team_id, user_id, role, joined) VALUES (?, ?, 'member', ?)",
                     (row["team_id"], user_id, time.time()))
            self._do("UPDATE invites SET uses_left = uses_left - 1 WHERE code_hash = ?", (_hash(str(code)),))
            self._touch(row["team_id"])
        return self.team(row["team_id"])

    # ------------------------------------------------------- connections

    def connect(self, team_id: str, user_id: str, kind: str, ref: str) -> dict:
        if self.role(team_id, user_id) is None:
            raise AccountError("You're not on that team.")
        if kind not in ("github", "github-app"):
            raise AccountError("Only GitHub repos can be connected so far.")
        ref = str(ref or "").strip().removeprefix("https://github.com/").removesuffix(".git").strip("/")
        if not REPO.match(ref):
            raise AccountError("That isn't a GitHub repo. Use owner/name, like pallets/flask.")
        try:
            self._do("INSERT INTO connections (id, team_id, added_by, kind, ref, created) VALUES (?, ?, ?, ?, ?, ?)",
                     (_id("c"), team_id, user_id, kind, ref, time.time()))
        except sqlite3.IntegrityError:
            raise AccountError(f"{ref} is already connected.") from None
        self._touch(team_id)
        return next(c for c in self.connections(team_id) if c["ref"] == ref)

    def connections(self, team_id: str) -> list[dict]:
        return self._all("SELECT id, kind, ref, added_by FROM connections WHERE team_id = ? ORDER BY created", (team_id,))

    def connected(self) -> dict[str, list[dict]]:
        """Every team's connected repos: {team: [connection, ...]}, with every team in it."""
        out = {t["id"]: [] for t in self._all("SELECT id FROM teams", ())}
        for c in self._all("SELECT team_id, id, kind, ref, added_by FROM connections ORDER BY created", ()):
            out.setdefault(c.pop("team_id"), []).append(c)
        return out

    def disconnect(self, team_id: str, user_id: str, connection_id: str) -> None:
        row = self._one("SELECT added_by FROM connections WHERE id = ? AND team_id = ?", (connection_id, team_id))
        if not row:
            raise AccountError("No such connection.")
        if row["added_by"] != user_id and self.role(team_id, user_id) != "owner":
            raise AccountError("Only whoever connected it, or an owner, can take it away.")
        self._do("DELETE FROM connections WHERE id = ?", (connection_id,))
        self._touch(team_id)

    # --------------------------------------------------------------- notes

    def notes(self, team_id: str) -> dict:
        """Everyone's notes on a team, the way members.MemberTeam takes them: {user: text}."""
        return {r["user_id"]: r["text"] for r in self._all("SELECT user_id, text FROM notes WHERE team_id = ?", (team_id,))}

    def note(self, team_id: str, user_id: str) -> dict:
        row = self._one("SELECT text, updated FROM notes WHERE team_id = ? AND user_id = ?", (team_id, user_id))
        return {"text": row["text"] if row else "", "updated": row["updated"] if row else None, "max": MAX_NOTES}

    def set_note(self, team_id: str, user_id: str, text: str) -> dict:
        """What this person tells their own agent. Empty clears it."""
        text = text.strip()
        if len(text) > MAX_NOTES:
            raise AccountError(f"Notes can be up to {MAX_NOTES} characters. Yours are {len(text)}.")
        if text:
            self._do("INSERT INTO notes (team_id, user_id, text, updated) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT (team_id, user_id) DO UPDATE SET text = excluded.text, updated = excluded.updated",
                     (team_id, user_id, text, time.time()))
        else:
            self._do("DELETE FROM notes WHERE team_id = ? AND user_id = ?", (team_id, user_id))
        return self.note(team_id, user_id)

    # ------------------------------------------------------------- sharing

    def rules(self, team_id: str) -> dict:
        """Everyone's sharing rules on a team, the way members.MemberTeam takes them: {owner: {viewer: choice}}.
        Viewer "*" is the person's default; any other viewer is a teammate they always allow."""
        out: dict[str, dict] = {}
        for r in self._all("SELECT owner_id, viewer, choice FROM rules WHERE team_id = ?", (team_id,)):
            out.setdefault(r["owner_id"], {})[r["viewer"]] = r["choice"]
        return out

    def sharing(self, team_id: str, user_id: str) -> dict:
        """One person's own settings: whether their agent shares or asks first, and who they always allow."""
        mine = self.rules(team_id).get(user_id, {})
        names = {m["id"]: m["name"] for m in self.members(team_id)}
        always = [{"id": v, "name": names[v]} for v, c in mine.items() if v != "*" and c == "share" and v in names]
        return {"default": mine.get("*", "share"), "always": sorted(always, key=lambda a: a["name"])}

    def set_sharing(self, team_id: str, user_id: str, default: str) -> dict:
        if default not in ("share", "ask"):
            raise AccountError('Pick "share" (your agent quotes your commits on its own) or "ask" (it asks you first).')
        self._rule(team_id, user_id, "*", default)
        return self.sharing(team_id, user_id)

    def forget_always(self, team_id: str, user_id: str, viewer: str) -> dict:
        """Stop always allowing a teammate: from now on they get your default, like everyone else."""
        self._do("DELETE FROM rules WHERE team_id = ? AND owner_id = ? AND viewer = ?", (team_id, user_id, viewer))
        return self.sharing(team_id, user_id)

    def _rule(self, team_id: str, owner_id: str, viewer: str, choice: str) -> None:
        self._do("INSERT INTO rules (team_id, owner_id, viewer, choice, created) VALUES (?, ?, ?, ?, ?) "
                 "ON CONFLICT (team_id, owner_id, viewer) DO UPDATE SET choice = excluded.choice",
                 (team_id, owner_id, viewer, choice, time.time()))

    # ------------------------------------------------------------ requests

    def hold(self, team_id: str, owner_id: str, asker_id: str, question: str, path: str, quote: str) -> tuple[str, bool]:
        """Keep what an agent wanted to share until its person says yes. The same thing asked again while the
        first one is still waiting doesn't make a second request. Returns (request id, whether it's new)."""
        same = self._one("SELECT id FROM requests WHERE team_id = ? AND owner_id = ? AND asker_id = ? AND path = ? "
                         "AND quote = ? AND status = 'pending' AND created > ?",
                         (team_id, owner_id, asker_id, path, quote, time.time() - REQUEST_DAYS * DAY))
        if same:
            return same["id"], False
        rid = _id("r")
        self._do("INSERT INTO requests (id, team_id, owner_id, asker_id, question, path, quote, status, created) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
                 (rid, team_id, owner_id, asker_id, question[:500], path, quote[:4000], time.time()))
        return rid, True

    def requests(self, team_id: str, user_id: str) -> dict:
        """What's waiting on you, and what you asked for: the newest first, from the last REQUEST_DAYS days."""
        since = time.time() - REQUEST_DAYS * DAY
        names = {m["id"]: m["name"] for m in self.members(team_id)}
        rows = self._all("SELECT * FROM requests WHERE team_id = ? AND (owner_id = ? OR asker_id = ?) AND created > ? "
                         "ORDER BY created DESC", (team_id, user_id, user_id, since))
        for_you, yours = [], []
        for r in rows:
            if r["owner_id"] == user_id and r["status"] == "pending" and r["asker_id"] in names:
                for_you.append({"id": r["id"], "from": {"id": r["asker_id"], "name": names[r["asker_id"]]},
                                "question": r["question"], "path": r["path"], "quote": r["quote"],
                                "asked": r["created"], "choices": [{"id": c, "label": l} for c, l in CHOICES]})
            if r["asker_id"] == user_id and r["owner_id"] in names:
                mine = {"id": r["id"], "to": {"id": r["owner_id"], "name": names[r["owner_id"]]},
                        "question": r["question"], "status": r["status"], "asked": r["created"]}
                if r["status"] == "allowed":  # only now does the asker see what was held back
                    mine.update(path=r["path"], quote=r["quote"])
                yours.append(mine)
        return {"for_you": for_you, "yours": yours}

    def request(self, request_id: str) -> dict | None:
        """One request with the names on it, for an answer link's page."""
        row = self._one("SELECT r.*, t.name AS team_name FROM requests r JOIN teams t ON t.id = r.team_id WHERE r.id = ?",
                        (request_id,))
        if not row:
            return None
        asker = self.user(row["asker_id"])
        row["asker_name"] = asker["name"] if asker else "A teammate"
        row["expired"] = row["created"] < time.time() - REQUEST_DAYS * DAY
        return row

    # ------------------------------------------------ was this the right person?

    def vote(self, team_id: str, voter_id: str, topic: list[str], named_id: str | None, right_id: str | None) -> None:
        """What one person said about an answer: who it named first, and who was right (None: not them, and they
        don't know who). Only the topic's words are kept, never the question. Saying it again replaces it."""
        if voter_id in (named_id, right_id):
            raise AccountError("You can't pick yourself. Your notes are the place to say what you own.")
        for person in {named_id, right_id} - {None}:
            if self.role(team_id, person) is None:
                raise AccountError("They're not on this team.")
        self._do("INSERT INTO votes (team_id, voter_id, topic, named_id, right_id, created) VALUES (?, ?, ?, ?, ?, ?) "
                 "ON CONFLICT (team_id, voter_id, topic) DO UPDATE SET named_id = excluded.named_id, "
                 "right_id = excluded.right_id, created = excluded.created",
                 (team_id, voter_id, " ".join(sorted(topic)), named_id, right_id, time.time()))

    def unvote(self, team_id: str, voter_id: str, topic: list[str]) -> None:
        self._do("DELETE FROM votes WHERE team_id = ? AND voter_id = ? AND topic = ?",
                 (team_id, voter_id, " ".join(sorted(topic))))

    def votes(self, team_id: str) -> list[dict]:
        """A team's votes the way ranking.Ranking takes them, newest first. Never sent to anyone: who said what
        about whom stays here."""
        return [{"voter": r["voter_id"], "topic": r["topic"].split(), "named": r["named_id"], "right": r["right_id"]}
                for r in self._all("SELECT voter_id, topic, named_id, right_id FROM votes WHERE team_id = ? "
                                   "ORDER BY created DESC, voter_id", (team_id,))]

    def right_so_far(self, team_id: str) -> dict:
        """How many answers a team said were right, of how many."""
        return self._one("SELECT COUNT(*) AS votes, COALESCE(SUM(named_id = right_id), 0) AS right FROM votes "
                         "WHERE team_id = ?", (team_id,))

    def email_of(self, user_id: str) -> str | None:
        """Where to email someone: the address on their account, else one from a sign-in."""
        user = self.user(user_id)
        if not user:
            return None
        return user["email"] or next((i["email"] for i in user["identities"] if i["email"]), None)

    def wants_email(self, user_id: str) -> bool:
        row = self._one("SELECT email_requests FROM prefs WHERE user_id = ?", (user_id,))
        return bool(row["email_requests"]) if row else True

    def set_wants_email(self, user_id: str, on: bool) -> dict:
        self._do("INSERT INTO prefs (user_id, email_requests) VALUES (?, ?) "
                 "ON CONFLICT (user_id) DO UPDATE SET email_requests = excluded.email_requests", (user_id, int(bool(on))))
        return {"requests": self.wants_email(user_id), "address": self.email_of(user_id)}

    def first_value(self, key: str, value: str) -> str:
        """A server-wide setting: the first value ever given for this key, kept from then on."""
        self._do("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (key, value))
        return self._one("SELECT value FROM settings WHERE key = ?", (key,))["value"]

    def saw_notice(self, user_id: str, notice: str) -> bool:
        return self._one("SELECT 1 FROM seen_notices WHERE user_id = ? AND notice = ?", (user_id, notice)) is not None

    def mark_notice(self, user_id: str, notice: str) -> None:
        """Whoever was told about a change isn't told again (notice.py)."""
        self._do("INSERT OR IGNORE INTO seen_notices (user_id, notice, seen) VALUES (?, ?, ?)",
                 (user_id, notice, time.time()))

    def waiting_on(self, user_id: str) -> int:
        """How many requests are waiting on this person, across all their teams."""
        row = self._one("SELECT COUNT(*) AS n FROM requests r JOIN members m ON m.team_id = r.team_id "
                        "AND m.user_id = r.asker_id WHERE r.owner_id = ? AND r.status = 'pending' AND r.created > ?",
                        (user_id, time.time() - REQUEST_DAYS * DAY))
        return row["n"] if row else 0

    def answer(self, team_id: str, request_id: str, user_id: str, choice: str) -> dict:
        """Always allow (this request, and that teammate from now on), allow once (just what you saw), or deny."""
        if choice not in dict(CHOICES):
            raise AccountError("Answer with always, once or deny.")
        row = self._one("SELECT * FROM requests WHERE id = ? AND team_id = ? AND owner_id = ?",
                        (request_id, team_id, user_id))
        if not row:
            raise LookupError(request_id)
        if row["status"] != "pending" or row["created"] < time.time() - REQUEST_DAYS * DAY:
            raise AccountError("That request was already answered, or it's too old. They can ask again.")
        status = "declined" if choice == "deny" else "allowed"
        self._do("UPDATE requests SET status = ?, answered = ? WHERE id = ?", (status, time.time(), request_id))
        if choice == "always":
            self._rule(team_id, user_id, row["asker_id"], "share")
        return {"id": request_id, "status": status, "sharing": self.sharing(team_id, user_id)}

    # --------------------------------------------------------------- Slack

    def _opened(self, row: dict | None) -> dict | None:
        if row and self.seal:
            row["bot_token"] = self.seal.open(row["bot_token"])
        return row

    def slack_workspace(self, slack_team: str) -> dict | None:
        return self._opened(self._one("SELECT * FROM slack_workspaces WHERE slack_team = ?", (slack_team,)))

    def slack_workspace_of(self, team_id: str) -> dict | None:
        return self._opened(self._one("SELECT * FROM slack_workspaces WHERE team_id = ?", (team_id,)))

    def save_slack_workspace(self, slack_team: str, name: str, bot_token: str, installer_id: str) -> dict:
        """Installing in a workspace gives it a WhoKnows team, owned by whoever installed it.
        Installing again (a new token) keeps the same team."""
        known = self.slack_workspace(slack_team)
        bot_token = self.seal.close(bot_token) if self.seal else bot_token
        if known and self.team(known["team_id"]):
            self._do("UPDATE slack_workspaces SET bot_token = ?, name = ? WHERE slack_team = ?",
                     (bot_token, name, slack_team))
            self.add_member(known["team_id"], installer_id)
        else:
            team = self.create_team(installer_id, name or "Slack")
            self._do("INSERT OR REPLACE INTO slack_workspaces (slack_team, team_id, name, bot_token, installed_by, created) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (slack_team, team["id"], name, bot_token, installer_id, time.time()))
        return self.slack_workspace(slack_team)

    def forget_slack_token(self, slack_team: str) -> None:
        """Uninstalled: the token is no good anymore. The team stays until its owner deletes it."""
        self._do("UPDATE slack_workspaces SET bot_token = NULL WHERE slack_team = ?", (slack_team,))

    def add_member(self, team_id: str, user_id: str) -> None:
        """Someone from the team's Slack workspace: being in the workspace is their invite."""
        if self.role(team_id, user_id) is None:
            self._do("INSERT INTO members (team_id, user_id, role, joined) VALUES (?, ?, 'member', ?)",
                     (team_id, user_id, time.time()))
            self._touch(team_id)

    def slack_user_of(self, user_id: str) -> tuple[str, str] | None:
        """(workspace, Slack user) for someone who uses WhoKnows from Slack."""
        row = self._one("SELECT subject FROM identities WHERE user_id = ? AND provider = 'slack'", (user_id,))
        if not row or ":" not in row["subject"]:
            return None
        team, _, user = row["subject"].partition(":")
        return team, user

    # ------------------------------------------------------ Microsoft Teams

    def ms_tenant(self, tenant_id: str) -> dict | None:
        return self._one("SELECT * FROM ms_tenants WHERE tenant_id = ?", (tenant_id,))

    def save_ms_tenant(self, tenant_id: str, name: str, installer_id: str) -> dict:
        """The first person in a Microsoft 365 organization to use WhoKnows gives it a team, and owns it."""
        known = self.ms_tenant(tenant_id)
        if known and self.team(known["team_id"]):
            return known
        team = self.create_team(installer_id, name or "Teams")
        self._do("INSERT OR REPLACE INTO ms_tenants (tenant_id, team_id, name, installed_by, created) VALUES (?, ?, ?, ?, ?)",
                 (tenant_id, team["id"], name or "Teams", installer_id, time.time()))
        return self.ms_tenant(tenant_id)

    def ms_person(self, user_id: str) -> dict | None:
        """Where to reach someone in Teams: their tenant, Bot Framework ID, service address and 1:1 chat."""
        return self._one("SELECT * FROM ms_people WHERE user_id = ?", (user_id,))

    def save_ms_person(self, user_id: str, tenant_id: str, bf_id: str, service_url: str,
                       conversation_id: str | None = None) -> None:
        known = self.ms_person(user_id)
        conversation_id = conversation_id or (known or {}).get("conversation_id")
        self._do("INSERT OR REPLACE INTO ms_people (user_id, tenant_id, bf_id, service_url, conversation_id) "
                 "VALUES (?, ?, ?, ?, ?)", (user_id, tenant_id, bf_id, service_url, conversation_id))

    def forget_ms_chat(self, conversation_id: str) -> None:
        """They removed the app from their 1:1 chat: we stop messaging them there."""
        self._do("UPDATE ms_people SET conversation_id = NULL WHERE conversation_id = ?", (conversation_id,))

    # -------------------------------------------------- AI apps (OAuth for MCP)
    # Only hashes of codes and tokens are kept, like sign-ins. An access token is good for an hour and only
    # at the resource it was issued for; a refresh token is used once, and using one twice ends the grant.

    OAUTH_CODE_SECONDS = 5 * 60
    OAUTH_ACCESS_SECONDS = 60 * 60
    OAUTH_REFRESH_DAYS = 30

    def register_client(self, name: str, redirect_uris: list[str]) -> dict:
        client = {"id": "wkc_" + secrets.token_hex(12), "name": name, "redirect_uris": redirect_uris}
        self._do("INSERT INTO oauth_clients (id, name, redirect_uris, created) VALUES (?, ?, ?, ?)",
                 (client["id"], name, json.dumps(redirect_uris), time.time()))
        return client

    def oauth_client(self, client_id: str) -> dict | None:
        row = self._one("SELECT * FROM oauth_clients WHERE id = ?", (client_id,))
        return {"id": row["id"], "name": row["name"], "redirect_uris": json.loads(row["redirect_uris"])} if row else None

    def new_code(self, client: dict, user_id: str, redirect_uri: str, challenge: str, scope: str, resource: str) -> str:
        code = secrets.token_urlsafe(32)
        self._do("INSERT INTO oauth_codes (code_hash, client_id, user_id, redirect_uri, challenge, scope, resource, "
                 "client_name, expires) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (_hash(code), client["id"], user_id, redirect_uri, challenge, scope, resource, client["name"],
                  time.time() + self.OAUTH_CODE_SECONDS))
        return code

    def take_code(self, code: str) -> dict | None:
        """A code works once: it's gone as soon as it's read."""
        with self._lock:
            row = self.db.execute("SELECT * FROM oauth_codes WHERE code_hash = ?", (_hash(code or ""),)).fetchone()
            self.db.execute("DELETE FROM oauth_codes WHERE code_hash = ?", (_hash(code or ""),))
            self.db.commit()
        row = dict(row) if row else None
        return row if row and row["expires"] > time.time() and self.user(row["user_id"]) else None

    def issue_tokens(self, grant: dict, family: str | None = None) -> dict:
        """grant: client_id, client_name, user_id, scope, resource."""
        family = family or secrets.token_hex(12)
        access, refresh, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), time.time()
        for token, kind, life in ((access, "access", self.OAUTH_ACCESS_SECONDS),
                                  (refresh, "refresh", self.OAUTH_REFRESH_DAYS * DAY)):
            self._do("INSERT INTO oauth_tokens (token_hash, kind, family, client_id, client_name, user_id, scope, "
                     "resource, expires, created) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (_hash(token), kind, family, grant["client_id"], grant["client_name"], grant["user_id"],
                      grant["scope"], grant["resource"], now + life, now))
        return {"access_token": access, "token_type": "Bearer", "expires_in": self.OAUTH_ACCESS_SECONDS,
                "refresh_token": refresh, "scope": grant["scope"]}

    def refresh_tokens(self, refresh: str, client_id: str) -> dict | None:
        """A new pair for a refresh token, which is then used up. One used twice was stolen or copied, so the
        whole grant ends."""
        row = self._one("SELECT * FROM oauth_tokens WHERE token_hash = ? AND kind = 'refresh'", (_hash(refresh or ""),))
        if not row or row["client_id"] != client_id or row["expires"] < time.time():
            return None
        if row["used"]:
            self._do("DELETE FROM oauth_tokens WHERE family = ?", (row["family"],))
            return None
        self._do("UPDATE oauth_tokens SET used = 1 WHERE token_hash = ?", (row["token_hash"],))
        self._do("DELETE FROM oauth_tokens WHERE family = ? AND kind = 'access'", (row["family"],))
        return self.issue_tokens(row, family=row["family"])

    def token_grant(self, token: str, resource: str) -> dict | None:
        """Who an access token acts for, if it's good and was issued for this resource. Nothing else is accepted."""
        row = self._one("SELECT * FROM oauth_tokens WHERE token_hash = ? AND kind = 'access'", (_hash(token or ""),))
        if not row or row["expires"] < time.time() or row["resource"] != resource:
            return None
        user = self.user(row["user_id"])
        return {"user": user, "scope": row["scope"].split(), "client_name": row["client_name"]} if user else None

    def ai_apps(self, user_id: str) -> list[dict]:
        rows = self._all("SELECT family, client_name, MIN(created) AS since FROM oauth_tokens WHERE user_id = ? "
                         "AND expires > ? GROUP BY family ORDER BY since", (user_id, time.time()))
        return [{"id": r["family"], "name": r["client_name"], "since": r["since"]} for r in rows]

    def disconnect_ai_app(self, user_id: str, family: str) -> None:
        self._do("DELETE FROM oauth_tokens WHERE user_id = ? AND family = ?", (user_id, family))

    def delete_team(self, team_id: str, user_id: str) -> None:
        """Everything a team has here: members, repos, invites, notes, rules, requests, its Slack link. Owners only."""
        if self.role(team_id, user_id) != "owner":
            raise AccountError("Only the team's owners can delete its data.")
        self._drop_team(team_id)

    def _drop_team(self, team_id: str) -> None:
        for table in ("members", "connections", "invites", "notes", "rules", "requests", "votes", "slack_workspaces",
                      "gh_installations", "ms_tenants"):
            self._do(f"DELETE FROM {table} WHERE team_id = ?", (team_id,))
        self._do("DELETE FROM teams WHERE id = ?", (team_id,))

    # ------------------------------------------------------ GitHub App

    def add_installation(self, team_id: str, installation_id: int, account: str, user_id: str) -> None:
        """Private repos of `account` may now be connected to this team, through that installation.
        Only call this once GitHub has said this person can get at the installation (github_app.py)."""
        self._do("INSERT OR REPLACE INTO gh_installations (team_id, installation_id, account, added_by, created) "
                 "VALUES (?, ?, ?, ?, ?)", (team_id, int(installation_id), account, user_id, time.time()))
        self._touch(team_id)

    def installations(self, team_id: str) -> list[dict]:
        return self._all("SELECT installation_id, account FROM gh_installations WHERE team_id = ? ORDER BY created",
                         (team_id,))

    def installation_for(self, team_id: str, owner: str) -> int | None:
        """The installation this team may use for owner's repos, if it has one."""
        row = self._one("SELECT installation_id FROM gh_installations WHERE team_id = ? AND lower(account) = lower(?)",
                        (team_id, owner))
        return row["installation_id"] if row else None

    def drop_installation(self, installation_id: int) -> list[str]:
        """Uninstalled or suspended on GitHub: no team may use it, and its private repos are disconnected.
        Returns the teams it was on."""
        rows = self._all("SELECT team_id, account FROM gh_installations WHERE installation_id = ?", (int(installation_id),))
        for r in rows:
            self._do("DELETE FROM connections WHERE team_id = ? AND kind = 'github-app' AND lower(ref) LIKE lower(?)",
                     (r["team_id"], r["account"] + "/%"))
            self._touch(r["team_id"])
        self._do("DELETE FROM gh_installations WHERE installation_id = ?", (int(installation_id),))
        return [r["team_id"] for r in rows]

    # ----------------------------------------------------------------- busy

    def busy(self, user_id: str) -> dict:
        """When someone doesn't want to be told about requests right away: daily quiet hours, and/or busy until."""
        row = self._one("SELECT * FROM busy WHERE user_id = ?", (user_id,)) or {}
        quiet = {"from": row["quiet_from"], "to": row["quiet_to"], "tz": row["tz"]} if row.get("quiet_from") else None
        until = row.get("busy_until") if (row.get("busy_until") or 0) > time.time() else None
        return {"quiet": quiet, "busy_until": until}

    def set_busy(self, user_id: str, quiet="keep", busy_until="keep", now: float | None = None) -> dict:
        """quiet: {"from": "18:00", "to": "09:00", "tz": "America/Phoenix"}, or None to clear.
        busy_until: a time, or None to clear. Leave either out to keep it."""
        clock, now = now or time.time(), self.busy(user_id)
        if quiet != "keep":
            if quiet:
                for key in ("from", "to"):
                    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(quiet.get(key, ""))):
                        raise AccountError("Quiet hours go like 18:00 to 09:00.")
                if quiet["from"] == quiet["to"]:
                    raise AccountError("Quiet hours need to start and end at different times.")
                try:
                    from zoneinfo import ZoneInfo

                    ZoneInfo(str(quiet.get("tz", "")))
                except Exception:
                    raise AccountError("That isn't a time zone. Use one like America/Phoenix.") from None
            now["quiet"] = quiet or None
        if busy_until != "keep":
            if busy_until is not None and not (clock < float(busy_until) <= clock + 14 * DAY):
                raise AccountError("Busy can last up to two weeks.")
            now["busy_until"] = busy_until
        q = now["quiet"] or {}
        self._do("INSERT OR REPLACE INTO busy (user_id, quiet_from, quiet_to, tz, busy_until) VALUES (?, ?, ?, ?, ?)",
                 (user_id, q.get("from"), q.get("to"), q.get("tz"), now["busy_until"]))
        return self.busy(user_id)

    def busy_until(self, user_id: str, now: float | None = None) -> float | None:
        """When this person is free again, if they're busy now; None if they're free."""
        now = now or time.time()
        b = self._one("SELECT * FROM busy WHERE user_id = ?", (user_id,))
        if not b:
            return None
        ends = []
        if (b["busy_until"] or 0) > now:
            ends.append(b["busy_until"])
        if b["quiet_from"]:
            from datetime import datetime, timedelta
            from zoneinfo import ZoneInfo

            local = datetime.fromtimestamp(now, ZoneInfo(b["tz"]))
            at = lambda hhmm, day: local.replace(hour=int(hhmm[:2]), minute=int(hhmm[3:]), second=0, microsecond=0) + timedelta(days=day)
            for day in (-1, 0):  # a window that started yesterday evening may still be on this morning
                start = at(b["quiet_from"], day)
                end = at(b["quiet_to"], day + (1 if b["quiet_to"] <= b["quiet_from"] else 0))
                if start <= local < end:
                    ends.append(end.timestamp())
        return max(ends) if ends else None

    def hold_notice(self, request_id: str, owner_id: str) -> None:
        """Someone's busy: tell them about this request in their digest, once they're free."""
        self._do("INSERT OR IGNORE INTO held_notices (request_id, owner_id, created) VALUES (?, ?, ?)",
                 (request_id, owner_id, time.time()))

    def notices_due(self, now: float | None = None) -> dict:
        """{owner: [request ids]} for people who are free now and have held requests still waiting on them."""
        due: dict[str, list] = {}
        rows = self._all("SELECT n.owner_id, n.request_id FROM held_notices n JOIN requests r ON r.id = n.request_id "
                         "WHERE r.status = 'pending' ORDER BY n.created", ())
        for r in rows:
            if r["owner_id"] in due or self.busy_until(r["owner_id"], now) is None:
                due.setdefault(r["owner_id"], []).append(r["request_id"])
        return due

    def clear_notices(self, owner_id: str) -> None:
        self._do("DELETE FROM held_notices WHERE owner_id = ?", (owner_id,))

    # --------------------------------------------------------------- tidying

    def tidy(self, now: float | None = None) -> dict:
        """Delete what has run out: sign-ins and invites past their date, and requests older than
        KEEP_REQUESTS_DAYS. The privacy page promises each of these."""
        now = now or time.time()
        counts = {}
        for name, sql, args in (("sessions", "DELETE FROM sessions WHERE expires < ?", (now,)),
                                ("invites", "DELETE FROM invites WHERE expires < ? OR uses_left < 1", (now,)),
                                ("requests", "DELETE FROM requests WHERE created < ?", (now - KEEP_REQUESTS_DAYS * DAY,)),
                                ("votes", "DELETE FROM votes WHERE created < ?", (now - KEEP_VOTES_DAYS * DAY,)),
                                ("notices", "DELETE FROM held_notices WHERE request_id NOT IN "
                                            "(SELECT id FROM requests WHERE status = 'pending')", ()),
                                ("ai", "DELETE FROM oauth_tokens WHERE expires < ?", (now,)),
                                ("codes", "DELETE FROM oauth_codes WHERE expires < ?", (now,)),
                                ("apps", "DELETE FROM oauth_clients WHERE created < ? AND id NOT IN "
                                         "(SELECT client_id FROM oauth_tokens)", (now - 30 * DAY,))):
            counts[name] = self._do(sql, args).rowcount
        return counts

    # ------------------------------------------------------ your own account

    WEB_SIGN_INS = ("github", "google", "microsoft")

    def delete_user(self, user_id: str) -> dict:
        """Everything about one person: their sign-ins, sessions, notes, rules, requests and memberships.
        A team only they were on is deleted with them. A team they alone owned passes to whoever joined
        it first after them. Repos they connected stay with their teams."""
        if not self.user(user_id):
            raise AccountError("No such account.")
        deleted, passed = [], []
        for t in self.teams_of(user_id):
            others = [m for m in self.members(t["id"]) if m["id"] != user_id]
            if not others:
                self._drop_team(t["id"])
                deleted.append(t["name"])
                continue
            heir = self._pass_on(t["id"], user_id)
            if heir:
                passed.append({"team": t["name"], "to": heir["name"]})
            self._do("DELETE FROM members WHERE team_id = ? AND user_id = ?", (t["id"], user_id))
            self._touch(t["id"])
        # Teams they made that live on are credited to their owner now.
        self._do("UPDATE teams SET created_by = (SELECT user_id FROM members WHERE team_id = teams.id AND role = 'owner' "
                 "ORDER BY joined LIMIT 1) WHERE created_by = ?", (user_id,))
        for sql in ("DELETE FROM rules WHERE owner_id = ? OR viewer = ?",
                    "DELETE FROM requests WHERE owner_id = ? OR asker_id = ?"):
            self._do(sql, (user_id, user_id))
        self._do("DELETE FROM votes WHERE ? IN (voter_id, named_id, right_id)", (user_id,))
        for table, column in (("notes", "user_id"), ("prefs", "user_id"), ("sessions", "user_id"),
                              ("busy", "user_id"), ("held_notices", "owner_id"), ("ms_people", "user_id"),
                              ("seen_notices", "user_id"), ("oauth_codes", "user_id"), ("oauth_tokens", "user_id"),
                              ("invites", "created_by"), ("identities", "user_id")):
            self._do(f"DELETE FROM {table} WHERE {column} = ?", (user_id,))
        self._do("DELETE FROM users WHERE id = ?", (user_id,))
        return {"deleted_teams": deleted, "passed_on": passed}

    CHATS = {"slack": "Slack", "msteams": "Microsoft Teams"}

    def link_slack(self, slack_user_id: str, into_id: str) -> dict:
        return self.link_chat(slack_user_id, into_id, "slack")

    def link_chat(self, chat_user_id: str, into_id: str, provider: str) -> dict:
        """Make someone's Slack or Teams account and their web account one: its teams, notes, rules and
        requests move to the web account, and the chat-only account is gone."""
        if chat_user_id == into_id:
            return self.user(into_id)
        name = self.CHATS[provider]
        mine = self.user(into_id)
        chat = self.user(chat_user_id)
        if not mine or not chat:
            raise AccountError("Sign in again first.")
        if not any(i["provider"] == provider for i in chat["identities"]) or \
                any(i["provider"] in self.WEB_SIGN_INS for i in chat["identities"]):
            raise AccountError(f"That {name} account is already linked to a WhoKnows account.")
        if any(i["provider"] == provider for i in mine["identities"]):
            raise AccountError(f"Your account already has a {name} account linked. Unlink it first.")
        a, b = chat_user_id, into_id
        for table, column in (("members", "user_id"), ("notes", "user_id"), ("prefs", "user_id"),
                              ("rules", "owner_id"), ("rules", "viewer"), ("requests", "owner_id"),
                              ("requests", "asker_id"), ("identities", "user_id"), ("connections", "added_by"),
                              ("invites", "created_by"), ("teams", "created_by"), ("slack_workspaces", "installed_by"),
                              ("busy", "user_id"), ("held_notices", "owner_id"), ("ms_tenants", "installed_by"),
                              ("ms_people", "user_id"), ("oauth_tokens", "user_id"), ("seen_notices", "user_id"),
                              ("votes", "voter_id"), ("votes", "named_id"), ("votes", "right_id")):
            # Where both accounts had a row (the same team, say), the web account's stays.
            self._do(f"UPDATE OR IGNORE {table} SET {column} = ? WHERE {column} = ?", (b, a))
        self._do("DELETE FROM votes WHERE voter_id IN (named_id, right_id)")  # one account's vote on the other
        self._do("UPDATE members SET role = 'owner' WHERE user_id = ? AND team_id IN "
                 "(SELECT team_id FROM members WHERE user_id = ? AND role = 'owner')", (b, a))
        for team in self.teams_of(b):
            self._touch(team["id"])
        self.delete_user(a)  # whatever didn't move: only duplicates, and the empty account
        return self.user(b)

    def unlink(self, user_id: str, provider: str) -> dict:
        """Take one sign-in off an account. A web account keeps at least one way to sign in on the web;
        unlinking Slack means the next /whoknows from that Slack account starts a new account."""
        user = self.user(user_id)
        if not any(i["provider"] == provider for i in user["identities"]):
            raise AccountError(f"No {provider} sign-in on your account.")
        web = [i for i in user["identities"] if i["provider"] in self.WEB_SIGN_INS]
        if provider in self.WEB_SIGN_INS and len(web) <= 1:
            raise AccountError("That's your only way to sign in. Add another first, or delete your account.")
        self._do("DELETE FROM identities WHERE user_id = ? AND provider = ?", (user_id, provider))
        if provider == "msteams":  # nothing goes to that Teams chat anymore
            self._do("DELETE FROM ms_people WHERE user_id = ?", (user_id,))
        for team in self.teams_of(user_id):
            self._touch(team["id"])  # their commits may have been found by that sign-in's email
        return self.user(user_id)
