"""Telling a person by email that something is waiting on their yes.

When a teammate's agent wants to quote someone who asks first, the API holds
the quote as a request. This sends that person one email with the exact words
and three links, in the order the app shows them: Always allow, Allow once,
Deny. Each link opens a small page on the API with one button. The link itself
never answers, because mail scanners open every link in an email; the button
does, with a signed token that names the request and its owner and runs out.

    RESEND_API_KEY=re_...                  sends through Resend (https://resend.com)
    WHOKNOWS_MAIL_FROM="WhoKnows <whoknows@example.com>"

Without a key, emails go to the server log instead, one line each, so nothing
breaks before email is set up. Standard library only.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import sys
import time
import urllib.error
import urllib.request

LINK_DAYS = 7  # as long as a request waits
CHOICES = [("always", "Always allow"), ("once", "Allow once"), ("deny", "Deny")]


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class Links:
    """Signed answer links: whose request, which one, until when. Keyed apart from sign-in, so one can't pass as the other."""

    def __init__(self, secret: bytes):
        self.key = hmac.new(secret, b"whoknows email links", hashlib.sha256).digest()

    def make(self, request_id: str, owner_id: str, now: float | None = None, seconds: int = LINK_DAYS * 86400) -> str:
        raw = _b64(json.dumps({"r": request_id, "u": owner_id, "exp": int((now or time.time()) + seconds)},
                              separators=(",", ":")).encode())
        return raw + "." + _b64(hmac.new(self.key, raw.encode(), hashlib.sha256).digest())

    def read(self, token: str, now: float | None = None) -> dict | None:
        """{"r", "u"} for a link this server made that hasn't run out, else None."""
        raw, _, sig = str(token or "").partition(".")
        good = _b64(hmac.new(self.key, raw.encode(), hashlib.sha256).digest())
        if not raw or not hmac.compare_digest(sig.encode(), good.encode()):
            return None
        try:
            data = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
        except ValueError:
            return None
        return data if data.get("exp", 0) > (now or time.time()) else None


class LogMailer:
    """No email set up: say in the server log what would have gone out. Keeps the last few for tests."""

    def __init__(self, log: bool = True):
        self.sent: list[dict] = []
        self.log = log

    def send(self, to: str, subject: str, text: str, html_body: str) -> None:
        self.sent = (self.sent + [{"to": to, "subject": subject, "text": text, "html": html_body}])[-50:]
        if self.log:
            print(f"Email not set up (RESEND_API_KEY), so not sent: {subject!r}", file=sys.stderr)


class Resend:
    """Sends through Resend's HTTP API."""

    URL = "https://api.resend.com/emails"

    def __init__(self, key: str, sender: str, fetch=None):
        self.key, self.sender = key, sender
        self.fetch = fetch or self._post

    def _post(self, url: str, headers: dict, data: bytes) -> int:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, headers, method="POST"), timeout=15) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def send(self, to: str, subject: str, text: str, html_body: str) -> None:
        body = json.dumps({"from": self.sender, "to": [to], "subject": subject, "text": text, "html": html_body}).encode()
        try:
            status = self.fetch(self.URL, {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json",
                                           "User-Agent": "WhoKnows"}, body)
        except OSError as e:
            status = f"unreachable ({e})"
        if status != 200:
            # The request still waits in the app, so a failed email loses nothing; the log says why.
            print(f"Resend didn't send {subject!r}: {status}", file=sys.stderr)


def mailer_from_env(env=None):
    env = os.environ if env is None else env
    key = env.get("RESEND_API_KEY", "").strip()
    if not key:
        return LogMailer()
    return Resend(key, env.get("WHOKNOWS_MAIL_FROM", "").strip() or "WhoKnows <onboarding@resend.dev>")


def where_from(path: str) -> str:
    """Where a held quote comes from, for the person it's from: their notes, a repo file, or their commits."""
    if path.endswith("mine.md"):
        return "your notes"
    return path[len("files/"):] if path.startswith("files/") else "your commit messages"


def request_email(asker: str, team: str, question: str, path: str, quote: str, links: dict) -> tuple[str, str, str]:
    """(subject, text, html) for one request. links maps each choice to its URL."""
    subject = f"{asker}'s agent would like to share something of yours"
    where = where_from(path)
    lines = [f"{asker} asked in {team}: \"{question}\"", "",
             f"Their agent would like to share this from {where}:", "", f"  \"{quote}\"", ""]
    lines += [f"{label}: {links[c]}" for c, label in CHOICES]
    lines += ["", "Always allow lets their agent quote you from now on. Nothing is shared until you pick.",
              "You can turn these emails off in the app, under Your agent."]
    e = html.escape
    buttons = "".join(
        f'<a href="{e(links[c])}" style="display:inline-block;margin:0 8px 8px 0;padding:12px 20px;border-radius:999px;'
        + ('background:#0f0f0f;color:#f2f1ed;' if i == 0 else 'border:1px solid #0f0f0f;color:#0f0f0f;')
        + f'font:500 15px system-ui,sans-serif;text-decoration:none">{e(label)}</a>'
        for i, (c, label) in enumerate(CHOICES))
    body = (
        '<div style="max-width:560px;padding:24px;font:16px/1.5 system-ui,sans-serif;color:#0f0f0f">'
        f'<p style="margin:0 0 12px"><strong>{e(asker)}</strong> asked in {e(team)}: &ldquo;{e(question)}&rdquo;</p>'
        f'<p style="margin:0 0 12px">Their agent would like to share this from {e(where)}:</p>'
        f'<blockquote style="margin:0 0 20px;padding:14px 18px;border-radius:14px;background:#e9e8e3;font-size:18px">'
        f'&ldquo;{e(quote)}&rdquo;</blockquote><p style="margin:0 0 12px">{buttons}</p>'
        '<p style="margin:0;color:#4a4a47;font-size:13px">Always allow lets their agent quote you from now on. '
        'Nothing is shared until you pick. You can turn these emails off in the app, under Your agent.</p></div>')
    return subject, "\n".join(lines), body


def digest_email(items: list[tuple[dict, dict]]) -> tuple[str, str, str]:
    """(subject, text, html) for the requests that came in while someone was busy: one email for all of them.
    items are (request, its links)."""
    n = len(items)
    subject = f"{n} request{'s' if n != 1 else ''} waited for you"
    parts = [request_email(r["asker_name"], r["team_name"], r["question"], r["path"], r["quote"], links)
             for r, links in items]
    text = f"While you were busy, {n} request{'s' if n != 1 else ''} came in. Nothing was shared.\n\n" + \
        "\n\n---\n\n".join(p[1] for p in parts)
    body = (f'<p style="max-width:560px;padding:24px 24px 0;font:16px/1.5 system-ui,sans-serif;color:#0f0f0f">'
            f"While you were busy, {n} request{'s' if n != 1 else ''} came in. Nothing was shared.</p>"
            + '<hr style="border:0;border-top:1px solid #d9d7d1;margin:8px 24px">'.join(p[2] for p in parts))
    return subject, text, body


def page(title: str, message: str, form: str = "") -> str:
    """The small page an answer link opens: one message, and a button when there's something to confirm."""
    e = html.escape
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<meta name=\"robots\" content=\"noindex\"><title>{e(title)} · WhoKnows</title></head>"
        "<body style=\"margin:0;background:#f2f1ed;color:#0f0f0f;font:16px/1.55 system-ui,sans-serif\">"
        "<main style=\"max-width:560px;margin:0 auto;padding:56px 24px\">"
        "<p style=\"margin:0 0 32px;font-weight:700;font-size:22px;letter-spacing:-0.05em\">whoknows"
        "<span style=\"color:#ff4a1c;letter-spacing:0\">.</span></p>"
        f"<h1 style=\"margin:0 0 16px;font-size:28px;letter-spacing:-0.02em\">{e(title)}</h1>{message}{form}</main></body></html>")
