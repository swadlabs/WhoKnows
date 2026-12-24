"""WhoKnows in Microsoft Teams: ask in a chat with the bot, answer requests from a card, delete what it keeps.

The first person in a Microsoft 365 organization to use the app gives that
organization a WhoKnows team, and owns it. Everyone else in the organization
is on the team the first time they use it, like Slack. Each person gets an
account of their own (provider "msteams"), and the email Teams gives the bot
for them is what their agent finds their commits by.

    who knows the upload retry?      your agent asks everyone else's
    connect owner/repo               what the agents learn from (public GitHub repos)
    notes I own billing...           tell your own agent what you own
    ask first | share                whether your agent asks you before quoting you
    requests                         what's waiting on your yes
    busy 2h | quiet 18:00-09:00      hold requests for a while, or every day
    delete my account                deletes everything WhoKnows keeps about you

Whatever is said in a channel or group chat, the answer comes to the person's
own 1:1 chat with the bot, so nobody else sees it.

Route, under the API's own address (see docs/teams.md for the app's settings):

    POST /teams/messages    every activity Teams sends the bot

Every request must carry a Bot Framework token: signed by a key Microsoft lists
for Teams, issued by Bot Framework, for this bot, not expired, and naming the
same service address as the activity. Anything else is refused before it's read.

    TEAMS_APP_ID=... TEAMS_APP_PASSWORD=... TEAMS_TENANT_ID=...

Without those three, /teams/messages answers 404. Standard library, plus
cryptography (already used for sealing tokens) to check Microsoft's signatures.
"""

from __future__ import annotations

import base64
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

OPENID = "https://login.botframework.com/v1/.well-known/openidconfiguration"
ISSUER = "https://api.botframework.com"
SCOPE = "https://api.botframework.com/.default"
SKEW = 5 * 60  # Microsoft's own allowance for clocks that are a little off
KEYS_FOR = 24 * 3600  # Microsoft's signing keys are fetched again at least daily
# Where Teams' service addresses live. The token names one, and we only ever send to these.
SERVICE_HOSTS = (".trafficmanager.net", ".botframework.com", ".botframework.azure.us", ".teams.microsoft.com",
                 ".teams.microsoft.us")
CHOICES = [("always", "Always allow"), ("once", "Allow once"), ("deny", "Deny")]
DONE = {"always": "You chose Always allow: they see this, and their agent quotes you from now on.",
        "once": "You chose Allow once: they see this quote. Next time their agent asks again.",
        "deny": "You chose Deny: nothing was shared."}
THANKS = "Thanks. That helps your team's next answers about this."
HELP = (
    "**Ask your team's agents:** who knows the upload retry?\n\n"
    "**Give them something to know:** connect owner/repo (a public GitHub repo)\n\n"
    "**Tell your own agent what you own:** notes I own billing and refunds\n\n"
    "**Ask before quoting you:** ask first, or share to let it quote you on its own\n\n"
    "**What's waiting on you:** requests\n\n"
    "**Busy:** busy 2h holds requests and sends them together after (busy off to stop); quiet 18:00-09:00 does it every day\n\n"
    "**Your settings in one card:** settings\n\n"
    "**Your account:** link joins it to your WhoKnows web account, unlink splits them, delete my account deletes it"
)


class TeamsAuthError(Exception):
    pass


def _http(method: str, url: str, headers: dict, data: bytes | None = None) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers, method=method), timeout=15) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}
    except (OSError, ValueError) as e:
        return 0, {"error": str(e)}


def _b64(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def trusted_service(url: str) -> bool:
    """Whether a service address is one of Teams' own, over HTTPS."""
    parts = urllib.parse.urlsplit(url or "")
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(host.endswith(s) for s in SERVICE_HOSTS)


def _run(text: str) -> dict:
    """Someone's words in a card. A TextRun shows them as they are: no markdown, so no links slipped in."""
    return {"type": "TextRun", "text": text}


def _rich(*runs, **extra) -> dict:
    return {"type": "RichTextBlock", "inlines": [r if isinstance(r, dict) else _run(r) for r in runs], **extra}


def _bold(text: str) -> dict:
    return {"type": "TextRun", "text": text, "weight": "Bolder"}


def card(body: list, actions: list | None = None) -> dict:
    content = {"type": "AdaptiveCard", "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
               "version": "1.4", "body": body, **({"actions": actions} if actions else {})}
    return {"contentType": "application/vnd.microsoft.card.adaptive", "content": content}


def request_card(req: dict, done: str | None = None) -> dict:
    """A request in someone's chat: the question, the exact words, and the three choices (or what they chose)."""
    where = where_from(req["path"])
    body = [_rich(_bold(req["asker_name"]), " asked: “", req["question"], "”", wrap=True),
            _rich(f"Their agent would like to share this from {where}:"),
            {"type": "Container", "style": "emphasis", "items": [_rich(req["quote"])]}]
    if done:
        body.append(_rich(done, isSubtle=True))
        return card(body)
    return card(body, [{"type": "Action.Submit", "title": label,
                        "data": {"whoknows": "answer", "choice": c, "request": req["id"]},
                        **({"style": "positive"} if c == "always" else {})} for c, label in CHOICES])


def _for_about(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    if minutes < 90:
        return f"{minutes} more minute{'s' if minutes != 1 else ''}"
    hours = round(minutes / 60)
    return f"{hours} more hours" if hours < 48 else f"{round(hours / 24)} more days"


def settings_card(sharing: dict, notes: str, busy_text: str) -> dict:
    """Your agent's settings, like the Slack Home tab: pressing a button changes them and redraws this card."""
    share = sharing["default"] == "share"
    body = [_rich(_bold("Your agent")),
            _rich(_bold("When a teammate's agent wants to quote you")),
            _rich("It quotes your commits, files and notes on its own." if share else "It asks you first, here in this chat."),
            {"type": "ActionSet", "actions": [
                {"type": "Action.Submit", "title": "Share on its own", "data": {"whoknows": "mode", "mode": "share"},
                 **({"style": "positive"} if share else {})},
                {"type": "Action.Submit", "title": "Ask me first", "data": {"whoknows": "mode", "mode": "ask"},
                 **({} if share else {"style": "positive"})}]},
            _rich(_bold("Busy"), separator=True),
            _rich(busy_text),
            {"type": "ActionSet", "actions": [
                {"type": "Action.Submit", "title": "1 hour", "data": {"whoknows": "busy", "minutes": 60}},
                {"type": "Action.Submit", "title": "2 hours", "data": {"whoknows": "busy", "minutes": 120}},
                {"type": "Action.Submit", "title": "I'm free", "data": {"whoknows": "busy", "minutes": 0}}]},
            _rich(_bold("Always allowed"), separator=True)]
    if not sharing["always"]:
        body.append(_rich("Nobody yet."))
    for a in sharing["always"]:
        body.append({"type": "ColumnSet", "columns": [
            {"type": "Column", "width": "stretch", "items": [_rich(a["name"])]},
            {"type": "Column", "width": "auto", "items": [{"type": "ActionSet", "actions": [
                {"type": "Action.Submit", "title": "Remove", "data": {"whoknows": "forget", "viewer": a["id"]}}]}]}]})
    body += [_rich(_bold("Your notes"), separator=True),
             _rich(notes) if notes else _rich("None yet."),
             _rich("Change them with: notes I own billing and refunds", isSubtle=True)]
    return card(body)


def vote_items(vote: dict) -> list[dict]:
    """Under an answer: was this the right person? "No" opens a list to pick who was, if they know."""
    named, data = vote["named"], {"whoknows": "vote", "ticket": vote["ticket"]}
    pick = {"type": "AdaptiveCard", "body": [
        {"type": "Input.ChoiceSet", "id": "right", "style": "compact", "value": "", "label": "Who's the right person?",
         "choices": [{"title": "I don't know", "value": ""}, *({"title": m["name"], "value": m["id"]} for m in vote["others"][:200])]}],
        "actions": [{"type": "Action.Submit", "title": "Send", "data": {**data, "said": "no"}}]}
    yes = [{"type": "Action.Submit", "title": "Yes", "data": {**data, "said": "yes"}}] if named else []
    return [*([_rich(f"Was {named['name']} the right person?", separator=True)] if named else []),
            {"type": "ActionSet", "actions": [*yes, {"type": "Action.ShowCard", "title": "No" if named else "I know who to ask",
                                                     "card": pick}]}]


def answer_card(question: str, result: dict, now: float | None = None) -> dict:
    """What came back from asking: who knows, what they wrote, who you're waiting on."""
    body = [_rich(_bold(f"“{question}”")),
            _rich(f"Asked {result['asked']} agent{'s' if result['asked'] != 1 else ''} at once. "
                  f"People notified: {result['notified']}.", isSubtle=True)]
    body.append(_rich(_bold(result["headline"])))
    for n, w in enumerate(result["who"], 1):
        body.append(_rich(f"{n}. ", _bold(w["person"]), " ", w["why"]))
    if result.get("summary"):
        body += [_rich(_bold("In short")), _rich(result["summary"]),
                 _rich("Written by AI from the quotes below. Check them before you act on it.", isSubtle=True)]
    for q in result["quotes"]:
        body += [_rich(_bold(f"What {q['person']} wrote"), f" · {q.get('from', 'their commit messages')}"),
                 {"type": "Container", "style": "emphasis", "items": [_rich(q["text"])]}]
    for w in result.get("waiting", []):
        busy = ""
        if w.get("busy_until"):
            busy = f" They're busy for about {_for_about(w['busy_until'] - (time.time() if now is None else now))}, so it reaches them then."
        body.append(_rich(_bold(f"Waiting on {w['person']}."), " Their agent asks them before quoting them." + busy +
                          " You'll get a message when they answer."))
    if left_out(result):
        body.append(_rich(left_out(result), isSubtle=True))
    if result.get("vote"):
        body += vote_items(result["vote"])
    if result.get("notice"):  # once per person (notice.py)
        n = result["notice"]
        body += [_rich(_bold(n["title"]), separator=True), _rich(n["text"]),
                 {"type": "ActionSet", "actions": [{"type": "Action.OpenUrl", "title": "What we read and why", "url": n["link"]}]}]
    return card(body)


class Keys:
    """Microsoft's signing keys for Bot Framework tokens, fetched from its OpenID document and kept a day."""

    def __init__(self, fetch, now=time.time):
        self.fetch, self.now = fetch, now
        self._keys: dict = {}
        self._fetched = 0.0
        self._lock = threading.Lock()

    def get(self, kid: str) -> dict | None:
        with self._lock:
            stale = self.now() - self._fetched > KEYS_FOR
            # An unknown key may be a new one: look again, but not more than every five minutes.
            if stale or (kid not in self._keys and self.now() - self._fetched > 300):
                self._load()
            return self._keys.get(kid)

    def _load(self) -> None:
        status, meta = self.fetch("GET", OPENID, {}, None)
        uri = meta.get("jwks_uri", "") if status == 200 else ""
        if not uri.startswith("https://login.botframework.com/"):
            print("Teams: couldn't load Microsoft's signing keys", file=sys.stderr)
            return
        status, jwks = self.fetch("GET", uri, {}, None)
        if status == 200:
            self._keys = {k["kid"]: k for k in jwks.get("keys", []) if k.get("kty") == "RSA" and k.get("kid")}
            self._fetched = self.now()


def check_token(auth: str, app_id: str, service_url: str, keys: Keys, now: float | None = None) -> dict:
    """The claims of a Bot Framework token, if it's good for this bot and this activity. Raises TeamsAuthError if not."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    now = now or time.time()
    if not auth.startswith("Bearer "):
        raise TeamsAuthError("no token")
    token = auth[len("Bearer "):].strip()
    try:
        head64, body64, sig64 = token.split(".")
        head, claims, sig = json.loads(_b64(head64)), json.loads(_b64(body64)), _b64(sig64)
    except (ValueError, json.JSONDecodeError):
        raise TeamsAuthError("not a token") from None
    if head.get("alg") != "RS256":
        raise TeamsAuthError("wrong algorithm")
    key = keys.get(head.get("kid", ""))
    if not key:
        raise TeamsAuthError("unknown key")
    if "msteams" not in key.get("endorsements", []):
        raise TeamsAuthError("key isn't endorsed for Teams")
    public = rsa.RSAPublicNumbers(int.from_bytes(_b64(key["e"]), "big"), int.from_bytes(_b64(key["n"]), "big")).public_key()
    try:
        public.verify(sig, f"{head64}.{body64}".encode(), padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature:
        raise TeamsAuthError("bad signature") from None
    if claims.get("iss") != ISSUER:
        raise TeamsAuthError("wrong issuer")
    if claims.get("aud") != app_id:
        raise TeamsAuthError("not for this bot")
    if not (claims.get("nbf", 0) - SKEW <= now < claims.get("exp", 0) + SKEW):
        raise TeamsAuthError("expired")
    if claims.get("serviceurl") != service_url and claims.get("serviceUrl") != service_url:
        raise TeamsAuthError("service address doesn't match")
    return claims


class MicrosoftTeams:
    def __init__(self, app, env=None, fetch=None, background: bool = True, now=time.time):
        env = os.environ if env is None else env
        self.app = app
        self.app_id = env.get("TEAMS_APP_ID", "")
        self.password = env.get("TEAMS_APP_PASSWORD", "")
        self.tenant = env.get("TEAMS_TENANT_ID", "")
        self.on = bool(self.app_id and self.password and self.tenant)
        self.fetch = fetch or _http
        self.background = background
        self.now = now
        self.keys = Keys(self.fetch, now)
        self._token = ("", 0.0)
        self._lock = threading.Lock()

    @property
    def accounts(self):
        return self.app.accounts

    # ---------------------------------------------------------- talking to Teams

    def _bot_token(self) -> str:
        """The bot's own token for sending, from our tenant, kept until five minutes before it runs out."""
        with self._lock:
            token, until = self._token
            if token and self.now() < until:
                return token
            status, data = self.fetch(
                "POST", f"https://login.microsoftonline.com/{urllib.parse.quote(self.tenant)}/oauth2/v2.0/token",
                {"Content-Type": "application/x-www-form-urlencoded"},
                urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": self.app_id,
                                        "client_secret": self.password, "scope": SCOPE}).encode())
            if status != 200 or not data.get("access_token"):
                print(f"Teams: couldn't get the bot's token ({data.get('error') or status})", file=sys.stderr)  # never the secret
                return ""
            self._token = (data["access_token"], self.now() + int(data.get("expires_in", 3600)) - 300)
            return self._token[0]

    def call(self, method: str, service_url: str, path: str, body: dict | None = None) -> dict:
        if not trusted_service(service_url):
            print("Teams: refused to send to an address that isn't Teams'", file=sys.stderr)
            return {}
        token = self._bot_token()
        if not token:
            return {}
        url = service_url.rstrip("/") + path
        status, data = self.fetch(method, url, {"Authorization": f"Bearer {token}",
                                                "Content-Type": "application/json; charset=utf-8"},
                                  json.dumps(body).encode() if body is not None else None)
        if status not in (200, 201, 202):
            print(f"Teams {method} {path.split('?')[0].rsplit('/', 1)[0]} failed: {status}", file=sys.stderr)
        return data

    def _later(self, fn) -> None:
        if self.background:
            threading.Thread(target=fn, daemon=True).start()
        else:
            fn()

    def _send(self, service_url: str, conversation_id: str, text: str = "", attachment: dict | None = None,
              reply_to: str | None = None) -> dict:
        activity = {"type": "message", "text": text, "textFormat": "markdown",
                    **({"attachments": [attachment]} if attachment else {}), **({"replyToId": reply_to} if reply_to else {})}
        return self.call("POST", service_url, f"/v3/conversations/{urllib.parse.quote(conversation_id, safe='')}/activities",
                         activity)

    def _to_person(self, user_id: str, text: str = "", attachment: dict | None = None) -> bool:
        """A message in someone's 1:1 chat with the bot, starting that chat if there isn't one yet."""
        p = self.accounts.ms_person(user_id)
        if not p:
            return False
        conversation = p["conversation_id"]
        if not conversation:
            made = self.call("POST", p["service_url"], "/v3/conversations", {
                "bot": {"id": f"28:{self.app_id}"}, "members": [{"id": p["bf_id"]}], "isGroup": False,
                "tenantId": p["tenant_id"], "channelData": {"tenant": {"id": p["tenant_id"]}}})
            conversation = made.get("id")
            if not conversation:
                return False
            self.accounts.save_ms_person(user_id, p["tenant_id"], p["bf_id"], p["service_url"], conversation)
        self._send(p["service_url"], conversation, text, attachment)
        return True

    # ---------------------------------------------------------------------- route

    def handle(self, method: str, path: str, headers: dict, body: bytes):
        from .api import Reply

        if not self.on:
            return Reply(404, {"error": "Microsoft Teams isn't set up on this server."})
        if path != "/teams/messages" or method != "POST":
            return Reply(404, {"error": "Nothing here."})
        try:
            activity = json.loads(body or b"{}")
        except json.JSONDecodeError:
            return Reply(400, {"error": "That isn't JSON."})
        service_url = activity.get("serviceUrl", "") if isinstance(activity, dict) else ""
        try:
            check_token(headers.get("authorization", ""), self.app_id, service_url, self.keys, self.now())
        except TeamsAuthError as e:
            print(f"Teams: refused a request ({e})", file=sys.stderr)
            return Reply(401, {"error": "That isn't from Microsoft Teams."})
        if activity.get("channelId") != "msteams" or not trusted_service(service_url):
            return Reply(403, {"error": "Only Microsoft Teams can use this."})
        self._activity(activity)
        return Reply(200, {})

    # ---------------------------------------------------------------- activities

    def _person(self, activity: dict) -> dict | None:
        """The WhoKnows account behind whoever sent this, made the first time, with them on their organization's team."""
        tenant = (activity.get("channelData", {}).get("tenant") or {}).get("id", "")
        sender = activity.get("from", {})
        aad, bf_id = sender.get("aadObjectId", ""), sender.get("id", "")
        service_url, conversation = activity["serviceUrl"], activity.get("conversation", {})
        if not tenant or not aad or not bf_id:
            return None
        me = self.accounts.user_by_identity("msteams", f"{tenant}:{aad}")
        if not me:
            # Teams tells the bot a member's name and email when it asks for them in a chat they're in.
            info = self.call("GET", service_url, f"/v3/conversations/{urllib.parse.quote(conversation.get('id', ''), safe='')}"
                                                 f"/members/{urllib.parse.quote(bf_id, safe='')}")
            me = self.accounts.sign_in("msteams", f"{tenant}:{aad}", info.get("name") or sender.get("name") or "Someone",
                                       info.get("email") or None)
        personal = conversation.get("conversationType") == "personal"
        self.accounts.save_ms_person(me["id"], tenant, bf_id, service_url, conversation.get("id") if personal else None)
        org = self.accounts.ms_tenant(tenant)
        if not org or not self.accounts.team(org["team_id"]):
            team_name = (activity.get("channelData", {}).get("team") or {}).get("name") or "Teams"
            org = self.accounts.save_ms_tenant(tenant, team_name, me["id"])
        self.accounts.add_member(org["team_id"], me["id"])
        return {**me, "team_id": org["team_id"]}

    def _activity(self, activity: dict) -> None:
        kind = activity.get("type")
        conversation = activity.get("conversation", {})
        if kind == "installationUpdate" and activity.get("action", "").startswith("remove"):
            if conversation.get("conversationType") == "personal":
                self.accounts.forget_ms_chat(conversation.get("id", ""))
            return
        if kind == "conversationUpdate":
            added = [m.get("id") for m in activity.get("membersAdded", [])]
            if activity.get("recipient", {}).get("id") in added:  # the bot was just added
                me = self._person(activity)
                if me:
                    self._reply(activity, me, "Hi, I'm WhoKnows. Ask me who knows something, like "
                                              "**who knows the upload retry?**\n\nSay **help** for the rest.")
            return
        if kind != "message":
            return
        me = self._person(activity)
        if not me:
            return
        if isinstance(activity.get("value"), dict) and activity["value"].get("whoknows"):
            self._later(lambda: self._button(activity, me, activity["value"]))
            return
        text = re.sub(r"<at>.*?</at>", " ", activity.get("text") or "")  # "@WhoKnows" in a channel
        text = " ".join(re.sub(r"<[^>]+>", " ", text).replace("&nbsp;", " ").split())
        self._later(lambda: self._command(activity, me, text))

    def _reply(self, activity: dict, me: dict, text: str = "", attachment: dict | None = None) -> None:
        """Answers go to the person's own 1:1 chat. Said in a channel, the channel only hears where it went."""
        conversation = activity.get("conversation", {})
        if conversation.get("conversationType") == "personal":
            self._send(activity["serviceUrl"], conversation["id"], text, attachment, activity.get("id"))
            return
        if self._to_person(me["id"], text, attachment):
            self._send(activity["serviceUrl"], conversation["id"], "I answered you in your chat with WhoKnows.",
                       reply_to=activity.get("id"))

    # ------------------------------------------------------------------ commands

    def _command(self, activity: dict, me: dict, text: str) -> None:
        from .accounts import AccountError
        from .api import AskError

        word, _, rest = text.partition(" ")
        word = word.lower()
        team_id = me["team_id"]
        say = lambda t: self._reply(activity, me, t)
        try:
            if word in ("", "help", "hi", "hello"):
                return say(HELP)
            if word in ("connect", "disconnect"):
                if wait := self.app.limits.wait("connect", me["id"]):
                    return say(f"That's a lot at once. Try again in {max(1, wait // 60)} minutes.")
                if word == "connect":
                    c = self.app.connect_repo(team_id, me["id"], rest)
                    return say(f"Connected **{c['ref']}**. The agents learn from it the next time someone asks.")
                ref = rest.strip().removeprefix("https://github.com/").strip("/")
                c = next((c for c in self.accounts.connections(team_id) if c["ref"].lower() == ref.lower()), None)
                if not c:
                    return say("That repo isn't connected.")
                self.accounts.disconnect(team_id, me["id"], c["id"])
                return say(f"Disconnected **{c['ref']}**.")
            if word == "notes":
                if rest.lower() == "clear":
                    self.accounts.set_note(team_id, me["id"], "")
                    return say("Cleared your notes.")
                if rest:
                    self.accounts.set_note(team_id, me["id"], rest)
                    return say("Saved. Your agent uses them from the next question.")
                mine = self.accounts.note(team_id, me["id"])["text"]
                if not mine:
                    return say("No notes yet. **notes I own billing and refunds** tells your agent what you own.")
                return self._reply(activity, me, attachment=card([_rich(_bold("Your notes")),
                                                                  {"type": "Container", "style": "emphasis",
                                                                   "items": [_rich(mine)]}]))
            if word == "share" or text.lower() in ("ask first", "ask me first"):
                mode = "share" if word == "share" else "ask"
                self.accounts.set_sharing(team_id, me["id"], mode)
                return say("Your agent quotes your commits, files and notes on its own." if mode == "share" else
                           "Your agent asks you first. Requests come to your chat with WhoKnows, with Always allow, "
                           "Allow once and Deny.")
            if word in ("busy", "quiet"):
                return say(self._busy(word, rest, me, activity))
            if word == "settings":
                return self._reply(activity, me, attachment=self._settings(me))
            if word == "link":
                if not self.app.app_url:
                    return say("Linking to a web account isn't set up on this server yet.")
                token = self.app.links.make("teams-link", me["id"], seconds=15 * 60)
                url = f"{self.app.app_url}?link_slack={urllib.parse.quote(token)}"
                return self._reply(activity, me, attachment=card(
                    [_rich(_bold("Link this Teams account to your WhoKnows web account?")),
                     _rich("Opens WhoKnows, where you sign in and say yes. Only you can see this, and it works for 15 minutes.")],
                    [{"type": "Action.OpenUrl", "title": "Open WhoKnows", "url": url}]))
            if word == "unlink":
                mine = self.accounts.user(me["id"])
                if not any(i["provider"] in self.accounts.WEB_SIGN_INS for i in mine["identities"]):
                    return say("Your Teams account isn't linked to a web account. **delete my account** deletes everything "
                               "WhoKnows keeps about you.")
                self.accounts.unlink(me["id"], "msteams")
                return say("Unlinked. Your web account keeps its teams. If you write here again, it starts a new account.")
            if word == "requests":
                waiting = self.accounts.requests(team_id, me["id"])["for_you"]
                if not waiting:
                    return say("Nothing's waiting on you.")
                for r in waiting[:5]:
                    self._reply(activity, me, attachment=request_card(self.accounts.request(r["id"])))
                return None
            if text.lower() in ("delete my account", "delete account"):
                return self._reply(activity, me, attachment=card(
                    [_rich(_bold("Delete your WhoKnows account?")),
                     _rich("This deletes your notes, sharing rules and requests, and your place on every team. A team "
                           "only you were on is deleted too. Repos you connected stay with your team. It can't be undone.",
                           wrap=True)],
                    [{"type": "Action.Submit", "title": "Delete my account", "style": "destructive",
                      "data": {"whoknows": "delete_account"}}]))
            if text.lower() == "delete team data":
                if self.accounts.role(team_id, me["id"]) != "owner":
                    return say("Only the team's owner can delete its data.")
                return self._reply(activity, me, attachment=card(
                    [_rich(_bold("Delete everything WhoKnows keeps for your organization?")),
                     _rich("Every member, repo, note and request. It can't be undone.")],
                    [{"type": "Action.Submit", "title": "Delete team data", "style": "destructive",
                      "data": {"whoknows": "delete_team"}}]))
        except AccountError as e:
            return say(str(e))

        # Anything else is a question.
        if wait := self.app.limits.wait("ask", me["id"]):
            return say(f"That's a lot at once. Try again in {max(1, wait // 60)} minutes.")
        try:
            result = self.app.ask_for(team_id, me["id"], text)
            self._reply(activity, me, attachment=answer_card(text, result, self.now()))
        except AskError as e:
            say(str(e))
        except Exception as e:  # the person still hears something, and the log says what broke
            print(f"Teams ask failed: {type(e).__name__}: {e}", file=sys.stderr)
            say("Something went wrong on our side.")

    def _settings(self, me: dict) -> dict:
        b = self.accounts.busy(me["id"])
        if b["busy_until"]:
            left = _for_about(b["busy_until"] - self.now())
            busy = f"Busy for about {left}. Requests wait and come together after."
        elif b["quiet"]:
            busy = f"Free. Quiet hours: {b['quiet']['from']} to {b['quiet']['to']} ({b['quiet']['tz']})."
        else:
            busy = "Free."
        return settings_card(self.accounts.sharing(me["team_id"], me["id"]), self.accounts.note(me["team_id"], me["id"])["text"],
                             busy)

    def _busy(self, word: str, rest: str, me: dict, activity: dict) -> str:
        """busy 2h | 45m | off, and quiet 18:00-09:00 | off. Quiet hours use the time zone Teams sends."""
        rest = rest.strip().lower()
        if word == "busy":
            if rest in ("off", "done", "free", "0"):
                self.accounts.set_busy(me["id"], busy_until=None)
                return "You're free. Anything that waited comes as one message within a minute."
            m = re.fullmatch(r"(\d{1,3})\s*(m|min|mins|minutes|h|hr|hrs|hours?)", rest)
            if not m:
                return "Say how long, like **busy 2h** or **busy 45m**, or **busy off**."
            minutes = int(m.group(1)) * (60 if m.group(2).startswith("h") else 1)
            self.accounts.set_busy(me["id"], busy_until=self.now() + minutes * 60, now=self.now())
            return (f"Busy for {m.group(1)}{'h' if m.group(2).startswith('h') else 'm'}. Requests wait, and you get them "
                    "in one message after. Teammates see that you're busy.")
        if rest in ("off", "none"):
            self.accounts.set_busy(me["id"], quiet=None)
            return "No more quiet hours."
        m = re.fullmatch(r"(\d{1,2}:\d\d)\s*[-–to ]+\s*(\d{1,2}:\d\d)", rest)
        if not m:
            return "Say when, like **quiet 18:00-09:00**, or **quiet off**."
        tz = activity.get("localTimezone") or "UTC"
        start, end = (t.zfill(5) for t in m.groups())
        self.accounts.set_busy(me["id"], quiet={"from": start, "to": end, "tz": tz})
        return f"Quiet every day from {start} to {end} ({tz}). Requests then come in one message after."

    # ------------------------------------------------------------------ buttons

    def _button(self, activity: dict, me: dict, value: dict) -> None:
        from .accounts import AccountError

        what = value.get("whoknows")
        service_url, conversation = activity["serviceUrl"], activity.get("conversation", {})
        card_id = activity.get("replyToId")

        def update(attachment=None, text=""):
            """Change the card that was pressed, so it can't be pressed twice."""
            if card_id:
                self.call("PUT", service_url, f"/v3/conversations/{urllib.parse.quote(conversation.get('id', ''), safe='')}"
                                              f"/activities/{urllib.parse.quote(card_id, safe='')}",
                          {"type": "message", "id": card_id, "text": text,
                           **({"attachments": [attachment]} if attachment else {})})
            else:
                self._reply(activity, me, text, attachment)

        try:
            if what == "answer":
                req = self.accounts.request(str(value.get("request", "")))
                choice = value.get("choice")
                if not req or req["owner_id"] != me["id"] or choice not in DONE:
                    return  # only the person it's waiting on can answer it
                try:
                    self.accounts.answer(req["team_id"], req["id"], me["id"], choice)
                    done = DONE[choice]
                except AccountError as e:
                    done = str(e)
                self.app.told_answered(req["id"])
                update(request_card(self.accounts.request(req["id"]), done))
            elif what == "vote":  # the answer's card stays as it is
                if self.app.limits.wait("vote", me["id"]):
                    return self._reply(activity, me, "That's a lot at once. Try again later.")
                self.app.vote(me["id"], value.get("ticket"), value.get("said"), value.get("right") or None)
                self._reply(activity, me, THANKS)
            elif what == "mode" and value.get("mode") in ("share", "ask"):
                self.accounts.set_sharing(me["team_id"], me["id"], value["mode"])
                update(self._settings(me))
            elif what == "busy":
                minutes = int(value.get("minutes") or 0)
                self.accounts.set_busy(me["id"], busy_until=self.now() + minutes * 60 if minutes > 0 else None, now=self.now())
                update(self._settings(me))
            elif what == "forget":
                self.accounts.forget_always(me["team_id"], me["id"], str(value.get("viewer", "")))
                update(self._settings(me))
            elif what == "delete_account":
                self.accounts.delete_user(me["id"])
                update(text="Deleted. Everything WhoKnows kept about you is gone. Writing here again starts a new account.")
            elif what == "delete_team":
                self.app.forget_team(me["team_id"])
                self.accounts.delete_team(me["team_id"], me["id"])
                update(text="Deleted. Everything WhoKnows kept for your organization is gone. Remove the app in Teams "
                            "to finish, or keep using it to start over.")
        except AccountError as e:
            self._reply(activity, me, str(e))

    # ------------------------------------------------------------------ requests

    def _reach(self, user_id: str, team_id: str) -> bool:
        p = self.accounts.ms_person(user_id)
        org = self.accounts.ms_tenant(p["tenant_id"]) if p else None
        return bool(self.on and org and org["team_id"] == team_id)

    def tell(self, owner_id: str, request_id: str) -> bool:
        """A request to its owner in Teams, if they use WhoKnows there. False if they don't, so email goes instead."""
        req = self.accounts.request(request_id)
        if not req or not self._reach(owner_id, req["team_id"]):
            return False
        self._later(lambda: self._to_person(owner_id, f"{req['asker_name']}'s agent would like to share something of yours",
                                            request_card(req)))
        return True

    def digest(self, owner_id: str, requests: list[dict]) -> list[dict]:
        """One message with what came in while they were busy. Returns the requests it covered."""
        mine = [r for r in requests if self._reach(owner_id, r["team_id"])]
        if not mine:
            return []
        n = len(mine)

        def send():
            self._to_person(owner_id, f"**While you were busy, {n} request{'s' if n != 1 else ''} came in.** Nothing was shared.")
            for r in mine[:5]:
                self._to_person(owner_id, attachment=request_card(r))
            if n > 5:
                self._to_person(owner_id, f"And {n - 5} more: say **requests**.")

        self._later(send)
        return mine

    def answered(self, request_id: str) -> None:
        """Tell the asker, in Teams, how their request went."""
        req = self.accounts.request(request_id)
        if not req or not self._reach(req["asker_id"], req["team_id"]):
            return
        owner = (self.accounts.user(req["owner_id"]) or {}).get("name", "Your teammate")
        if req["status"] == "allowed":
            body = [_rich(_bold(owner), " said yes to “", req["question"], "”. From ", req["path"], ":"),
                    {"type": "Container", "style": "emphasis", "items": [_rich(req["quote"])]}]
        else:
            body = [_rich(_bold(owner), " declined to share for “", req["question"], "”.")]
        self._later(lambda: self._to_person(req["asker_id"], attachment=card(body)))
