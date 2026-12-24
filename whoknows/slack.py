"""WhoKnows in Slack: ask with /whoknows, answer requests with buttons, and see your agent in its Home tab.

Installing the app in a workspace gives that workspace a WhoKnows team, owned
by whoever installed it. Everyone in the workspace is on the team the first
time they use it: being in the workspace is their invite. Each person gets an
account of their own (provider "slack"), and their Slack email is what their
agent finds their commits by.

    /whoknows who knows the upload retry?    your agent asks everyone else's
    /whoknows connect owner/repo             what the agents learn from (public GitHub repos)
    /whoknows notes I own billing...         tell your own agent what you own
    /whoknows ask first | share              whether your agent asks you before quoting you
    /whoknows requests                       what's waiting on your yes

When someone's agent asks them first, the request comes as a DM with Always
allow, Allow once and Deny. When it's answered, the asker gets a DM too.

Routes, under the API's own address (see docs/slack.md for the app's settings):

    GET  /slack/install     off to Slack to add the app
    GET  /slack/oauth       and back, installed
    POST /slack/commands    the slash command
    POST /slack/actions     buttons
    POST /slack/events      Home tab opened, app uninstalled

Every POST is checked against SLACK_SIGNING_SECRET before anything else.

    SLACK_CLIENT_ID=... SLACK_CLIENT_SECRET=... SLACK_SIGNING_SECRET=...

Standard library only. Without those three, every /slack/ route answers 404.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .members import left_out
from .notify import where_from

API = "https://slack.com/api/"
SCOPES = "commands,chat:write,im:write,users:read,users:read.email"
MAX_AGE = 5 * 60  # how old a signed request from Slack may be
HELP = (
    "*Ask your team's agents:* `/whoknows who knows the upload retry?`\n"
    "*Give them something to know:* `/whoknows connect owner/repo`. Private repos: `/whoknows github` first (owners)\n"
    "*Tell your own agent what you own:* `/whoknows notes I own billing and refunds`\n"
    "*Ask before quoting you:* `/whoknows ask first`, or `/whoknows share` to let it quote you on its own\n"
    "*What's waiting on you:* `/whoknows requests`\n"
    "*Busy:* `/whoknows busy 2h` holds requests for you and sends one digest after (`busy off` to stop); "
    "`/whoknows quiet 18:00-09:00` does it every day\n"
    "*Your account:* `/whoknows link` joins it to your WhoKnows web account, `/whoknows unlink` splits them, "
    "`/whoknows delete my account` deletes it"
)
CHOICES = [("always", "Always allow"), ("once", "Allow once"), ("deny", "Deny")]


def _post(url: str, headers: dict, data: bytes) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers, method="POST"), timeout=15) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}
    except (OSError, ValueError) as e:
        return 0, {"error": str(e)}


def verify(secret: str, headers: dict, body: bytes, now: float | None = None) -> bool:
    """Whether a request really came from Slack: its signature over the timestamp and body, and not too old."""
    stamp = headers.get("x-slack-request-timestamp", "")
    if not stamp.isdigit() or abs((now or time.time()) - int(stamp)) > MAX_AGE:
        return False
    mine = "v0=" + hmac.new(secret.encode(), f"v0:{stamp}:".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(mine, headers.get("x-slack-signature", ""))


def _quote(text: str) -> str:
    """Someone's words as a Slack quote, with Slack's own markup made harmless."""
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return "\n".join("> " + line for line in text.splitlines() or [""])


def _plain(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def answer_blocks(result: dict) -> list[dict]:
    """What came back from asking, as Slack blocks: who knows, what they wrote, who you're waiting on."""
    blocks = [{"type": "context", "elements": [{"type": "mrkdwn", "text": _plain(
        f"Asked {result['asked']} agent{'s' if result['asked'] != 1 else ''} at once. "
        f"People notified: {result['notified']}.")}]},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*{_plain(result['headline'])}*"}}]
    if result["who"]:
        lines = [f"{n}. *{_plain(w['person'])}* {_plain(w['why'])}" for n, w in enumerate(result["who"], 1)]
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lines)}})
    if result.get("summary"):
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*In short*\n{_plain(result['summary'])}"}})
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
                       "Written by AI from the quotes below. Check them before you act on it."}]})
    for q in result["quotes"]:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*What {_plain(q['person'])} wrote* · {_plain(q.get('from', 'their commit messages'))}\n{_quote(q['text'])}"}})
    for w in result.get("waiting", []):
        busy = (f" They're busy until <!date^{int(w['busy_until'])}^{{time}}|later>, so it reaches them then."
                if w.get("busy_until") else "")
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text":
                       f":hourglass_flowing_sand: *Waiting on {_plain(w['person'])}.* Their agent asks them before quoting "
                       f"them.{busy} You'll get a DM when they answer."}})
    if left_out(result):
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": _plain(left_out(result))}]})
    if result.get("vote"):
        blocks += vote_blocks(result["vote"])
    if result.get("notice"):  # once per person (notice.py)
        n = result["notice"]
        blocks += [{"type": "divider"}, {"type": "section", "text": {"type": "mrkdwn", "text":
                    f":information_source: *{_plain(n['title'])}*\n{_plain(n['text'])}\n<{n['link']}|What we read and why>"}}]
    return blocks


def vote_blocks(vote: dict) -> list[dict]:
    """Under an answer: was this the right person? With nobody named, who is it instead."""
    if not vote["named"]:
        return [{"type": "actions", "elements": [{"type": "button", "action_id": "vote_no", "value": vote["ticket"],
                                                  "text": {"type": "plain_text", "text": "I know who to ask"}}]}]
    return [{"type": "section", "text": {"type": "mrkdwn", "text": f"Was {_plain(vote['named']['name'])} the right person?"}},
            {"type": "actions", "elements": [
                {"type": "button", "action_id": f"vote_{said}", "value": vote["ticket"],
                 "text": {"type": "plain_text", "text": label}} for said, label in (("yes", "Yes"), ("no", "No"))]}]


def pick_blocks(ticket: str, others: list[dict]) -> list[dict]:
    """Who was right, then. A row holds 25 buttons, and only a button has room for the ticket."""
    buttons = [{"type": "button", "action_id": f"vote_pick_{n}", "value": f"{ticket} {m['id']}",
                "text": {"type": "plain_text", "text": m["name"][:70]}} for n, m in enumerate(others[:24])]
    more = " If they're not here, ask the same thing in the web app and pick them there." if len(others) > 24 else ""
    return [{"type": "section", "text": {"type": "mrkdwn", "text": f"Thanks. Who's the right person, if you know?{more}"}},
            {"type": "actions", "elements": buttons}]


def request_blocks(req: dict, done: str | None = None) -> list[dict]:
    """A request in someone's DMs: the question, the exact words, and the three choices (or what they chose)."""
    where = where_from(req["path"])
    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text":
               f"*{_plain(req['asker_name'])}* asked: “{_plain(req['question'])}”\n"
               f"Their agent would like to share this from {where}:\n{_quote(req['quote'])}"}}]
    if done:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": done}]})
    else:
        blocks.append({"type": "actions", "elements": [
            {"type": "button", "action_id": f"answer_{c}", "value": req["id"], "text": {"type": "plain_text", "text": label},
             **({"style": "primary"} if c == "always" else {})} for c, label in CHOICES]})
    return blocks


DONE = {"always": "You chose *Always allow*: they see this, and their agent quotes you from now on.",
        "once": "You chose *Allow once*: they see this quote. Next time their agent asks again.",
        "deny": "You chose *Deny*: nothing was shared."}


THANKS = "Thanks. That helps your team's next answers about this."


class Slack:
    def __init__(self, app, env=None, fetch=None, background: bool = True):
        env = os.environ if env is None else env
        self.app = app
        self.client_id = env.get("SLACK_CLIENT_ID", "")
        self.client_secret = env.get("SLACK_CLIENT_SECRET", "")
        self.signing_secret = env.get("SLACK_SIGNING_SECRET", "")
        self.on = bool(self.client_id and self.client_secret and self.signing_secret)
        self.fetch = fetch or _post
        self.background = background

    @property
    def accounts(self):
        return self.app.accounts

    # ------------------------------------------------------------- talking to Slack

    def call(self, token: str, method: str, **args) -> dict:
        status, data = self.fetch(API + method, {"Authorization": f"Bearer {token}",
                                                 "Content-Type": "application/json; charset=utf-8"},
                                  json.dumps(args).encode())
        if status != 200 or not data.get("ok"):
            print(f"Slack {method} failed: {data.get('error') or status}", file=sys.stderr)  # never the token
        return data

    def _later(self, fn) -> None:
        if self.background:
            threading.Thread(target=fn, daemon=True).start()
        else:
            fn()

    def _respond(self, response_url: str, message: dict) -> None:
        """Answer through the response_url Slack gave a command or a button: no token needed, and only to them."""
        if response_url.startswith("https://hooks.slack.com/"):
            self.fetch(response_url, {"Content-Type": "application/json"}, json.dumps(message).encode())

    # ---------------------------------------------------------------------- routes

    def handle(self, method: str, path: str, query: dict, headers: dict, body: bytes):
        from .api import Reply  # api imports this module; Reply is only needed once a request comes in

        if not self.on:
            return Reply(404, {"error": "Slack isn't set up on this server."})
        if path == "/slack/install" and method == "GET":
            state = self.app.links.make("slack-install", "-")
            url = "https://slack.com/oauth/v2/authorize?" + urllib.parse.urlencode(
                {"client_id": self.client_id, "scope": SCOPES, "state": state,
                 "redirect_uri": f"{self.app.base_url}/slack/oauth"})
            return Reply(302, None, [("Location", url)])
        if path == "/slack/oauth" and method == "GET":
            return Reply(*self._installed(query))
        if method != "POST" or path not in ("/slack/commands", "/slack/actions", "/slack/events"):
            return Reply(404, {"error": "Nothing here."})
        if not verify(self.signing_secret, headers, body):
            return Reply(401, {"error": "That isn't from Slack."})
        if path == "/slack/events":
            return Reply(200, self._event(json.loads(body or b"{}")))
        form = dict(urllib.parse.parse_qsl(body.decode("utf-8", "replace")))
        if path == "/slack/commands":
            return Reply(200, self._command(form))
        return Reply(200, self._action(json.loads(form.get("payload", "{}"))))

    # --------------------------------------------------------------------- install

    def _installed(self, query: dict) -> tuple:
        from .notify import page

        link = self.app.links.read(query.get("state", ""))
        if not link or link["r"] != "slack-install":
            return 400, page("That didn't work", "<p>Start again from the Add to Slack button.</p>")
        if query.get("error") or not query.get("code"):
            return 200, page("Not installed", "<p>Nothing was added to Slack.</p>")
        status, data = self.fetch(API + "oauth.v2.access", {"Content-Type": "application/x-www-form-urlencoded"},
                                  urllib.parse.urlencode({"client_id": self.client_id, "client_secret": self.client_secret,
                                                          "code": query["code"],
                                                          "redirect_uri": f"{self.app.base_url}/slack/oauth"}).encode())
        if status != 200 or not data.get("ok"):
            print(f"Slack install failed: {data.get('error') or status}", file=sys.stderr)
            return 502, page("Slack said no", "<p>Try adding it again in a minute.</p>")
        slack_team, token = data["team"]["id"], data["access_token"]
        installer = self._person(slack_team, data["authed_user"]["id"], token)
        ws = self.accounts.save_slack_workspace(slack_team, data["team"].get("name", "Slack"), token, installer["id"])
        self.accounts.add_member(ws["team_id"], installer["id"])
        name = ws["name"]
        return 200, page(f"WhoKnows is in {name}", (
            "<p>Next, in any channel or DM in Slack:</p><p><code>/whoknows connect owner/repo</code> to give the agents "
            "a public GitHub repo to know,</p><p><code>/whoknows who knows the upload retry?</code> to ask.</p>"
            "<p>Everyone in the workspace can use it. Open WhoKnows in Slack's sidebar for its Home tab.</p>"))

    def _person(self, slack_team: str, slack_user: str, token: str | None = None) -> dict:
        """The WhoKnows account behind a Slack user, made the first time they use it."""
        known = self.accounts.user_by_identity("slack", f"{slack_team}:{slack_user}")
        if known:
            return known
        token = token or (self.accounts.slack_workspace(slack_team) or {}).get("bot_token")
        info = self.call(token, "users.info", user=slack_user).get("user", {}) if token else {}
        profile = info.get("profile", {})
        name = profile.get("real_name") or info.get("real_name") or info.get("name") or "Someone"
        return self.accounts.sign_in("slack", f"{slack_team}:{slack_user}", name, profile.get("email"))

    def _member(self, slack_team: str, slack_user: str):
        """(workspace, person) for someone using the app, with them on the workspace's team. None if not installed."""
        ws = self.accounts.slack_workspace(slack_team)
        if not ws or not ws["bot_token"] or not self.accounts.team(ws["team_id"]):
            return None, None
        me = self._person(slack_team, slack_user, ws["bot_token"])
        self.accounts.add_member(ws["team_id"], me["id"])
        return ws, me

    # -------------------------------------------------------------------- commands

    def _command(self, form: dict) -> dict:
        from .accounts import AccountError

        ws, me = self._member(form.get("team_id", ""), form.get("user_id", ""))
        if not ws:
            return {"response_type": "ephemeral", "text": "WhoKnows isn't set up in this workspace. Add it again from the website."}
        text = " ".join(form.get("text", "").split())
        word, _, rest = text.partition(" ")
        word = word.lower()
        team_id = ws["team_id"]
        say = lambda t: {"response_type": "ephemeral", "text": t}
        try:
            if word in ("", "help"):
                return say(HELP)
            if word in ("connect", "disconnect"):
                if wait := self.app.limits.wait("connect", me["id"]):
                    return say(f"That's a lot at once. Try again in {max(1, wait // 60)} minutes.")
                if word == "connect":
                    c = self.app.connect_repo(team_id, me["id"], rest)
                    return say(f"Connected *{c['ref']}*. The agents learn from it the next time someone asks.")
                ref = rest.strip().removeprefix("https://github.com/").strip("/")
                c = next((c for c in self.accounts.connections(team_id) if c["ref"].lower() == ref.lower()), None)
                if not c:
                    return say(f"{ref or 'That'} isn't connected.")
                self.accounts.disconnect(team_id, me["id"], c["id"])
                return say(f"Disconnected *{c['ref']}*.")
            if word == "notes":
                if rest.lower() == "clear":
                    self.accounts.set_note(team_id, me["id"], "")
                    return say("Cleared your notes.")
                if rest:
                    self.accounts.set_note(team_id, me["id"], rest)
                    return say("Saved. Your agent uses them from the next question.")
                mine = self.accounts.note(team_id, me["id"])["text"]
                return say(f"*Your notes*\n{_quote(mine)}" if mine else
                           "No notes yet. `/whoknows notes I own billing and refunds` tells your agent what you own.")
            if word == "share" or text.lower() in ("ask first", "ask me first"):
                mode = "share" if word == "share" else "ask"
                self.accounts.set_sharing(team_id, me["id"], mode)
                return say("Your agent quotes your commits, files and notes on its own." if mode == "share" else
                           "Your agent asks you first. Requests come here as DMs, with Always allow, Allow once and Deny.")
            if word == "github":
                if not self.app.gh_app.on:
                    return say("Private repos aren't set up on this server.")
                if self.accounts.role(team_id, me["id"]) != "owner":
                    return say("Only the team's owners can add private repos.")
                state = self.app.links.make(f"gh-install:{team_id}", me["id"], seconds=15 * 60)
                return say(f"<{self.app.gh_app.install_url(state)}|Install WhoKnows on GitHub> and pick the private repos "
                           "it may read. Only you can see this link, and it works for 15 minutes. Then "
                           "`/whoknows connect owner/repo` connects them like any other.")
            if word == "link":
                if not self.app.app_url:
                    return say("Linking to a web account isn't set up on this server yet.")
                token = self.app.links.make("slack-link", me["id"], seconds=15 * 60)
                return say(f"<{self.app.app_url}?link_slack={urllib.parse.quote(token)}|Open WhoKnows to link your "
                           "Slack account> to the account you sign in with on the web. Only you can see this link, "
                           "and it works for 15 minutes.")
            if word == "unlink":
                mine = self.accounts.user(me["id"])
                if not any(i["provider"] in self.accounts.WEB_SIGN_INS for i in mine["identities"]):
                    return say("Your Slack account isn't linked to a web account. `/whoknows delete my account` "
                               "deletes everything WhoKnows keeps about you.")
                self.accounts.unlink(me["id"], "slack")
                return say("Unlinked. Your web account keeps its teams. If you use /whoknows here again, "
                           "it starts a new account for this workspace.")
            if text.lower() in ("delete my account", "delete account"):
                return {"response_type": "ephemeral", "text": "Delete your WhoKnows account?", "blocks": [
                    {"type": "section", "text": {"type": "mrkdwn", "text":
                     "This deletes your WhoKnows account: your notes, sharing rules and requests, and your place on "
                     "every team. A team only you were on is deleted too. Repos you connected stay with your team."}},
                    {"type": "actions", "elements": [{
                        "type": "button", "action_id": "delete_account", "style": "danger",
                        "text": {"type": "plain_text", "text": "Delete my account"},
                        "confirm": {"title": {"type": "plain_text", "text": "Delete your account?"},
                                    "text": {"type": "plain_text", "text": "It can't be undone."},
                                    "confirm": {"type": "plain_text", "text": "Delete"},
                                    "deny": {"type": "plain_text", "text": "Keep it"}, "style": "danger"}}]}]}
            if word in ("busy", "quiet"):
                return say(self._busy(word, rest, me, form))
            if word == "requests":
                waiting = self.accounts.requests(team_id, me["id"])["for_you"]
                if not waiting:
                    return say("Nothing's waiting on you.")
                blocks = []
                for r in waiting[:5]:
                    req = self.accounts.request(r["id"])
                    blocks += request_blocks(req) + [{"type": "divider"}]
                return {"response_type": "ephemeral", "text": f"{len(waiting)} waiting on you", "blocks": blocks[:-1]}
        except AccountError as e:
            return say(str(e))

        # Anything else is a question. Slack wants an answer within 3 seconds, so say so now and answer after.
        if wait := self.app.limits.wait("ask", me["id"]):
            return say(f"That's a lot at once. Try again in {max(1, wait // 60)} minutes.")
        url = form.get("response_url", "")
        self._later(lambda: self._answer(team_id, me["id"], text, url))
        return {"response_type": "ephemeral", "text": f"Asking your team's agents: “{_plain(text)}”"}

    def _busy(self, word: str, rest: str, me: dict, form: dict) -> str:
        """/whoknows busy 2h | 45m | off, and /whoknows quiet 18:00-09:00 | off."""
        rest = rest.strip().lower()
        if word == "busy":
            if rest in ("off", "done", "free", "0"):
                self.accounts.set_busy(me["id"], busy_until=None)
                return "You're free. Anything that waited comes as one message within a minute."
            m = re.fullmatch(r"(\d{1,3})\s*(m|min|mins|minutes|h|hr|hrs|hours?)", rest)
            if not m:
                return "Say how long, like `/whoknows busy 2h` or `/whoknows busy 45m`, or `/whoknows busy off`."
            minutes = int(m.group(1)) * (60 if m.group(2).startswith("h") else 1)
            self.accounts.set_busy(me["id"], busy_until=time.time() + minutes * 60)
            return (f"Busy for {m.group(1)}{'h' if m.group(2).startswith('h') else 'm'}. Requests wait, and you get them "
                    "in one message after. Teammates see that you're busy.")
        if rest in ("off", "none"):
            self.accounts.set_busy(me["id"], quiet=None)
            return "No more quiet hours."
        m = re.fullmatch(r"(\d{1,2}:\d\d)\s*[-–to ]+\s*(\d{1,2}:\d\d)", rest)
        if not m:
            return "Say when, like `/whoknows quiet 18:00-09:00`, or `/whoknows quiet off`."
        tz = (self.call(self.accounts.slack_workspace(form.get("team_id", ""))["bot_token"], "users.info",
                        user=form.get("user_id", "")).get("user", {}).get("tz") or "UTC")
        start, end = (t.zfill(5) for t in m.groups())
        self.accounts.set_busy(me["id"], quiet={"from": start, "to": end, "tz": tz})
        return f"Quiet every day from {start} to {end} ({tz}). Requests then come in one message after."

    def _answer(self, team_id: str, user_id: str, question: str, response_url: str) -> None:
        from .api import AskError

        try:
            result = self.app.ask_for(team_id, user_id, question)
            message = {"response_type": "ephemeral", "replace_original": True, "text": f"Answers to “{question}”",
                       "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": f"“{_plain(question)}”"}}]
                       + answer_blocks(result)}
        except AskError as e:
            message = {"response_type": "ephemeral", "replace_original": True, "text": str(e)}
        except Exception as e:  # the person still hears something, and the log says what broke
            print(f"Slack ask failed: {type(e).__name__}: {e}", file=sys.stderr)
            message = {"response_type": "ephemeral", "replace_original": True, "text": "Something went wrong on our side."}
        self._respond(response_url, message)

    # ---------------------------------------------------------------- requests

    def tell(self, owner_id: str, request_id: str) -> bool:
        """DM a request to its owner, if they use WhoKnows from Slack. False if they don't, so email goes instead."""
        if not self.on:
            return False
        where = self.accounts.slack_user_of(owner_id)
        req = self.accounts.request(request_id)
        ws = self.accounts.slack_workspace(where[0]) if where else None
        if not ws or not ws["bot_token"] or not req or ws["team_id"] != req["team_id"]:
            return False
        self._later(lambda: self.call(ws["bot_token"], "chat.postMessage", channel=where[1],
                                      text=f"{req['asker_name']}'s agent would like to share something of yours",
                                      blocks=request_blocks(req)))
        return True

    def digest(self, owner_id: str, requests: list[dict]) -> list[dict]:
        """One DM with what came in while they were busy, if they use WhoKnows from Slack.
        Returns the requests it covered (those from their Slack workspace's team)."""
        if not self.on:
            return []
        where = self.accounts.slack_user_of(owner_id)
        ws = self.accounts.slack_workspace(where[0]) if where else None
        mine = [r for r in requests if ws and r["team_id"] == ws["team_id"]]
        if not ws or not ws["bot_token"] or not mine:
            return []
        n = len(mine)
        blocks = [{"type": "section", "text": {"type": "mrkdwn", "text":
                   f"*While you were busy, {n} request{'s' if n != 1 else ''} came in.* Nothing was shared."}}]
        for r in mine[:5]:
            blocks += [{"type": "divider"}] + request_blocks(r)
        if n > 5:
            blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": f"And {n - 5} more: `/whoknows requests`"}]})
        self._later(lambda: self.call(ws["bot_token"], "chat.postMessage", channel=where[1],
                                      text=f"{n} request{'s' if n != 1 else ''} waited for you", blocks=blocks))
        return mine

    def answered(self, request_id: str) -> None:
        """Tell the asker, in Slack, how their request went."""
        if not self.on:
            return
        req = self.accounts.request(request_id)
        where = self.accounts.slack_user_of(req["asker_id"]) if req else None
        ws = self.accounts.slack_workspace(where[0]) if where else None
        if not ws or not ws["bot_token"] or ws["team_id"] != req["team_id"]:
            return
        owner = (self.accounts.user(req["owner_id"]) or {}).get("name", "Your teammate")
        if req["status"] == "allowed":
            text = f"*{_plain(owner)}* said yes to “{_plain(req['question'])}”. From {_plain(req['path'])}:\n{_quote(req['quote'])}"
        else:
            text = f"*{_plain(owner)}* declined to share for “{_plain(req['question'])}”."
        self._later(lambda: self.call(ws["bot_token"], "chat.postMessage", channel=where[1], text=text))

    def _action(self, payload: dict) -> dict:
        from .accounts import AccountError

        user, team = payload.get("user", {}), payload.get("team", {})
        ws, me = self._member(team.get("id", ""), user.get("id", ""))
        if not ws:
            return {}
        for act in payload.get("actions", []):
            aid, value = act.get("action_id", ""), act.get("value", "")
            try:
                if aid.startswith("answer_"):
                    choice = aid.removeprefix("answer_")
                    req = self.accounts.request(value)
                    if not req or req["owner_id"] != me["id"]:
                        return {}
                    try:
                        self.accounts.answer(req["team_id"], value, me["id"], choice)
                        done = DONE[choice]
                    except AccountError as e:
                        done = str(e)
                    self.answered(value)
                    req = self.accounts.request(value)
                    if payload.get("container", {}).get("type") == "view":
                        self.home(ws, me)
                    else:
                        self._respond(payload.get("response_url", ""), {"replace_original": True, "text": done,
                                                                         "blocks": request_blocks(req, done)})
                elif aid.startswith("vote_"):
                    self._vote(aid, value, me, payload.get("response_url", ""))
                elif aid in ("mode_share", "mode_ask"):
                    self.accounts.set_sharing(ws["team_id"], me["id"], aid.removeprefix("mode_"))
                    self.home(ws, me)
                elif aid == "forget_always":
                    self.accounts.forget_always(ws["team_id"], me["id"], value)
                    self.home(ws, me)
                elif aid == "delete_account":
                    self.accounts.delete_user(me["id"])
                    self._respond(payload.get("response_url", ""), {"replace_original": True, "text":
                                  "Deleted. Everything WhoKnows kept about you is gone. Using /whoknows again starts "
                                  "a new account."})
                elif aid == "delete_team":
                    self.app.forget_team(ws["team_id"])
                    self.accounts.delete_team(ws["team_id"], me["id"])
                    self.call(ws["bot_token"], "views.publish", user_id=user.get("id"), view={"type": "home", "blocks": [
                        {"type": "section", "text": {"type": "mrkdwn", "text":
                         "Deleted. Everything WhoKnows kept for this workspace is gone. Uninstall the app from Slack to "
                         "finish, or add it again to start over."}}]})
            except AccountError as e:
                self.call(ws["bot_token"], "chat.postEphemeral", channel=user.get("id"), user=user.get("id"), text=str(e))
        return {}

    def _vote(self, action: str, value: str, me: dict, response_url: str) -> None:
        """Yes or no under an answer, or who it was instead. The answer stays where it is; only they see the reply."""
        from .accounts import AccountError

        ticket, _, right = value.partition(" ")
        picked = action.startswith("vote_pick_")
        blocks = None
        if self.app.limits.wait("vote", me["id"]):
            text = "That's a lot at once. Try again later."
        else:
            try:
                said = self.app.vote(me["id"], ticket, "yes" if action == "vote_yes" else "no", right if picked else None)
                text = THANKS
                if action == "vote_no" and said["others"]:
                    blocks = pick_blocks(ticket, said["others"])
            except AccountError as e:
                text = str(e)
        self._respond(response_url, {"response_type": "ephemeral", "replace_original": picked, "text": text,
                                     **({"blocks": blocks} if blocks else {})})

    # -------------------------------------------------------------------- events

    def _event(self, body: dict) -> dict:
        if body.get("type") == "url_verification":
            return {"challenge": body.get("challenge", "")}
        event, slack_team = body.get("event", {}), body.get("team_id", "")
        if event.get("type") in ("app_uninstalled", "tokens_revoked"):
            self.accounts.forget_slack_token(slack_team)
        elif event.get("type") == "app_home_opened" and event.get("tab") == "home":
            ws, me = self._member(slack_team, event.get("user", ""))
            if ws:
                self._later(lambda: self.home(ws, me))
        return {}

    def home(self, ws: dict, me: dict) -> None:
        """The Home tab: your agent's settings, what's waiting on you, the team's repos, and for owners, delete."""
        team_id = ws["team_id"]
        sharing = self.accounts.sharing(team_id, me["id"])
        notes = self.accounts.note(team_id, me["id"])["text"]
        waiting = self.accounts.requests(team_id, me["id"])["for_you"]
        repos = [c["ref"] for c in self.accounts.connections(team_id)]
        mode = lambda m, label: {"type": "button", "action_id": f"mode_{m}", "text": {"type": "plain_text", "text": label},
                                 **({"style": "primary"} if sharing["default"] == m else {})}
        blocks = [
            {"type": "header", "text": {"type": "plain_text", "text": "Your agent"}},
            {"type": "section", "text": {"type": "mrkdwn", "text":
             "*When a teammate's agent wants to quote your commits, files and notes*\n"
             + ("It quotes them on its own." if sharing["default"] == "share" else "It asks you first, here in your DMs.")}},
            {"type": "actions", "elements": [mode("share", "Share on its own"), mode("ask", "Ask me first")]},
            {"type": "section", "text": {"type": "mrkdwn", "text": "*Your notes*\n" + (_quote(notes) if notes else
             "None yet. `/whoknows notes I own billing and refunds` tells your agent what you own.")}},
        ]
        for a in sharing["always"]:
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"Always allowed: *{_plain(a['name'])}*"},
                           "accessory": {"type": "button", "action_id": "forget_always", "value": a["id"],
                                         "text": {"type": "plain_text", "text": "Remove"}}})
        blocks += [{"type": "divider"}, {"type": "header", "text": {"type": "plain_text", "text": "Waiting on you"}}]
        if not waiting:
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "Nothing right now."}})
        for r in waiting[:5]:
            blocks += request_blocks(self.accounts.request(r["id"]))
        blocks += [{"type": "divider"}, {"type": "section", "text": {"type": "mrkdwn", "text":
                   "*Connected repos*\n" + ("\n".join(f"• {_plain(r)}" for r in repos) if repos else
                                            "None yet. `/whoknows connect owner/repo` adds a public GitHub repo.")}}]
        if self.accounts.role(team_id, me["id"]) == "owner":
            blocks.append({"type": "actions", "elements": [{
                "type": "button", "action_id": "delete_team", "style": "danger",
                "text": {"type": "plain_text", "text": "Delete team data"},
                "confirm": {"title": {"type": "plain_text", "text": "Delete everything?"},
                            "text": {"type": "plain_text", "text": "Every member, repo, note and request WhoKnows keeps "
                                     "for this workspace. It can't be undone."},
                            "confirm": {"type": "plain_text", "text": "Delete"}, "deny": {"type": "plain_text", "text": "Keep"},
                            "style": "danger"}}]})
        self.call(ws["bot_token"], "views.publish", user_id=self.accounts.slack_user_of(me["id"])[1],
                  view={"type": "home", "blocks": blocks})
