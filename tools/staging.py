"""Getting a staging copy ready (docs/staging.md): is it set up right, and what to fill the test organization with.

    python3 tools/staging.py check https://staging.example.com [--web https://staging-app.example.com]
    python3 tools/staging.py repos FOLDER --org your-test-org --a login:id --b login:id

`check` needs no account and no secret. It looks at what a stranger can see and says what's wrong, above all
anything still pointing at production. tools/smoke.py goes further, with real test accounts.

`repos` makes the two test repos, each with commits by both test accounts, a CODEOWNERS file, a README, a PDF and
a .docx, and prints how to push them. The id is the number at https://api.github.com/users/<login>: with it GitHub
counts the commits as that account's. Use accounts whose owners said yes.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

PRODUCTION = "https://whoknows-production-7b206315.up.railway.app"


# ---------------------------------------------------------------- check

class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # where it wanted to send us is the thing to look at


def get(url: str, method: str = "GET", headers: dict | None = None) -> tuple[int, dict, dict]:
    """(status, headers in lowercase, JSON body). Status 0 when nothing answered."""
    request = urllib.request.Request(url, headers={"User-Agent": "whoknows-staging-check", **(headers or {})}, method=method)
    try:
        r = urllib.request.build_opener(_Stay).open(request, timeout=20)
    except urllib.error.HTTPError as e:
        r = e
    except OSError:
        return 0, {}, {}
    with r:
        try:
            body = json.loads(r.read() or b"{}")
        except (ValueError, OSError):
            body = {}
        return r.status, {k.lower(): v for k, v in r.headers.items()}, body if isinstance(body, dict) else {}


def sends_to(base: str, path: str) -> dict:
    """The query of the address a sign-in or install link sends people to, or {} when it doesn't."""
    status, headers, _ = get(base + path)
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(headers.get("location", "")).query)) if status == 302 else {}


def check(base: str, web: str = "", production: str = PRODUCTION, say=print) -> int:
    base, web, wrong = base.rstrip("/"), web.rstrip("/"), []

    def look(ok, good: str, bad: str) -> bool:
        say(f"  ok     {good}" if ok else f"  WRONG  {bad}")
        if not ok:
            wrong.append(bad)
        return bool(ok)

    if base == production:
        say("  WRONG  that's production, not staging")
        return 1
    status, _, health = get(base + "/api/health")
    if not look(status == 200 and health.get("ok"), "it's up",
                f"{base}/api/health answered {status or 'nothing'}. A 502 usually means PORT isn't 8400; otherwise read the deploy's log"):
        return 1
    look(get(base + "/api/me")[0] == 401, "signed out is refused", "/api/me answered someone who isn't signed in")

    github = sends_to(base, "/auth/github/start")
    live = sends_to(production, "/auth/github/start")
    if look(github.get("client_id"), "GitHub sign-in is on", "GitHub sign-in isn't set up (WHOKNOWS_GITHUB_CLIENT_ID and _SECRET)"):
        back = github.get("redirect_uri", "")
        look(back == f"{base}/auth/github/callback", "GitHub sends people back here",
             f"GitHub would send people back to {back}: set WHOKNOWS_BASE_URL to {base}")
        if live.get("client_id"):
            look(github["client_id"] != live["client_id"], "it has its own GitHub sign-in app",
                 "it uses production's GitHub sign-in app: make its own, and check every other variable was replaced too")
        else:
            say("  ?      couldn't reach production to compare sign-in apps")

    slack = sends_to(base, "/slack/install")
    if slack:
        look(slack.get("client_id") != sends_to(production, "/slack/install").get("client_id"),
             "Slack is on, with its own app", "it uses production's Slack app: make its own, or remove the SLACK_* variables")
    else:
        say("  -      Slack is off")
    say(f"  -      Microsoft Teams is {'off' if get(base + '/teams/messages', 'POST')[0] == 404 else 'on'}")
    if "backup" in health:
        look(health["backup"] == "ok", "backups are on: check WHOKNOWS_BACKUP_BUCKET isn't production's", "the backup is late")
    else:
        say("  -      backups are off")
    if web:
        status, headers, _ = get(base + "/api/me", "OPTIONS", {"Origin": web})
        look(status == 204 and headers.get("access-control-allow-origin") == web, "the web app may use it",
             f"the web app can't use it: set WHOKNOWS_WEB_ORIGIN to {web}")
    say(f"{len(wrong)} to fix." if wrong else "Set up right, as far as a stranger can see. The deploy's log says the rest: "
        "who may sign in, private repos and email.")
    return 1 if wrong else 0


# ---------------------------------------------------------------- repos

def pdf(lines: list[str]) -> bytes:
    """A one-page PDF with real text in it."""
    escaped = [re.sub(r"([()\\])", r"\\\1", line) for line in lines]
    text = " ".join(f"({line}) Tj T*" for line in escaped)
    stream = f"BT /F1 12 Tf 16 TL 60 760 Td {text} ET".encode("latin-1")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, at = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for n, body in enumerate(objects, 1):
        at.append(out.tell())
        out.write(b"%d 0 obj\n%s\nendobj\n" % (n, body))
    start = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(at) + 1) + b"".join(b"%010d 00000 n \n" % a for a in at))
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(at) + 1, start))
    return out.getvalue()


def docx(lines: list[str]) -> bytes:
    """A Word file with one paragraph a line."""
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    kinds, office = "http://schemas.openxmlformats.org/package/2006", "http://schemas.openxmlformats.org/officeDocument/2006"
    word = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    main = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", f'{head}<Types xmlns="{kinds}/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   f'<Override PartName="/word/document.xml" ContentType="{main}"/></Types>')
        z.writestr("_rels/.rels", f'{head}<Relationships xmlns="{kinds}/relationships"><Relationship Id="r1" '
                   f'Type="{office}/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", f'{head}<w:document xmlns:w="{word}"><w:body>'
                   + "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in lines) + "</w:body></w:document>")
    return out.getvalue()


# repo: (what it is, what to ask, commits oldest first as (who, title, {file: contents})). A and B never share a topic.
REPOS = {
    "staging-public": ("A pretend photo shop, for testing WhoKnows.", "who knows the login page?", [
        ("a", "Start the photo shop", {"README.md": "# Photo shop\n\nA pretend shop, for testing WhoKnows. Nothing here is real.\n",
                                       "shop/catalog.py": "def photos():\n    return ['harbour', 'forest', 'city']\n"}),
        ("b", "Add the login page", {"web/login.html": "<form action='/login'><input name='email'><button>Log in</button></form>\n"}),
        ("a", "Resize photos before they're uploaded", {"shop/upload.py": "MAX_WIDTH = 2400\n\n\ndef resize(width):\n    return min(width, MAX_WIDTH)\n"}),
        ("b", "Lock the login page after five wrong passwords", {"web/login.py": "TRIES = 5\n\n\ndef locked(wrong):\n    return wrong >= TRIES\n"}),
        ("a", "Write down how photo printing works", {"docs/printing.pdf": pdf([
            "How photo printing works", "Orders go to the print lab at 6 pm.", "Matte paper takes two days longer than glossy."])}),
        ("b", "Write down how password resets work", {"docs/password-resets.docx": docx([
            "How password resets work", "A reset link works once and runs out after 30 minutes."])}),
    ]),
    "staging-private": ("The pretend photo shop's billing, for testing WhoKnows with a private repo.", "who knows refunds?", [
        ("b", "Start billing", {"README.md": "# Billing\n\nThe pretend shop's private half, for testing WhoKnows. Nothing here is real.\n",
                                "billing/invoices.py": "def total(prices):\n    return sum(prices)\n"}),
        ("a", "Add refunds", {"billing/refunds.py": "DAYS = 30\n\n\ndef can_refund(days_since):\n    return days_since <= DAYS\n"}),
        ("b", "Add sales tax to invoices", {"billing/tax.py": "RATE = 0.08\n\n\ndef tax(total):\n    return round(total * RATE, 2)\n"}),
        ("a", "Refund shipping only when we sent the wrong photo", {"billing/refunds.md": "Shipping is refunded only when we sent the wrong photo.\n"}),
        ("b", "Write down when invoices go out", {"docs/invoices.pdf": pdf(["When invoices go out", "On the first Monday of the month."])}),
        ("a", "Write down who approves large refunds", {"docs/large-refunds.docx": docx([
            "Large refunds", "Anything over 200 dollars needs a second yes."])}),
    ]),
}
OWNERS = {"staging-public": (("/web/", "b"), ("/shop/", "a")), "staging-private": (("/billing/refunds.py", "a"), ("/billing/tax.py", "b"))}


def account(text: str) -> tuple[str, str]:
    """'login:id' as (login, the address GitHub knows it by)."""
    m = re.fullmatch(r"([A-Za-z0-9](?:[A-Za-z0-9-]{0,38})):(\d+)", text)
    if not m:
        raise argparse.ArgumentTypeError("write it as login:id, like maya:12345 (the id is at https://api.github.com/users/<login>)")
    return m.group(1), f"{m.group(2)}+{m.group(1)}@users.noreply.github.com"


def repos(folder: Path, a: tuple, b: tuple) -> list[Path]:
    """Both repos, made in folder. Never writes into one that's already there."""
    people, made = {"a": a, "b": b}, []
    if there := [name for name in REPOS if (folder / name).exists()]:
        raise SystemExit(f"{folder / there[0]} is already there. Pick another folder.")
    for name, (about, _, commits) in REPOS.items():
        repo = folder / name
        repo.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        owners = "".join(f"{path} @{people[who][0]}\n" for path, who in OWNERS[name])
        last = (commits[-1][0], "Say who owns what", {".github/CODEOWNERS": owners})
        now = int(time.time())
        for i, (who, title, files) in enumerate([*commits, last]):
            for path, text in files.items():
                (repo / path).parent.mkdir(parents=True, exist_ok=True)
                (repo / path).write_bytes(text if isinstance(text, bytes) else text.encode())
            login, address = people[who]
            when = f"{now - (len(commits) - i) * 2 * 86400} +0000"  # every other day, up to now
            env = {**os.environ, **{f"GIT_{role}_{k}": v for role in ("AUTHOR", "COMMITTER")
                                    for k, v in (("NAME", login), ("EMAIL", address), ("DATE", when))}}
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(repo), "-c", "commit.gpgsign=false", "commit", "-q", "-m", title], check=True, env=env)
        made.append(repo)
    return made


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    does = parser.add_subparsers(dest="do", required=True)
    one = does.add_parser("check", help="is a staging server set up right?")
    one.add_argument("base", help="staging's address")
    one.add_argument("--web", default="", help="the staging web app's address, if there is one")
    two = does.add_parser("repos", help="make the two test repos")
    two.add_argument("folder", type=Path)
    two.add_argument("--org", required=True, help="the test organization")
    two.add_argument("--a", required=True, type=account, help="the first test account, as login:id")
    two.add_argument("--b", required=True, type=account, help="the second one")
    args = parser.parse_args()
    if args.do == "check":
        print(args.base)
        return check(args.base, args.web)
    for repo in repos(args.folder, args.a, args.b):
        about, question, _ = REPOS[repo.name]
        print(f"\n{repo.name}: {about}\n  Make an empty {'private' if repo.name.endswith('private') else 'public'} repo "
              f"called {repo.name} in {args.org}, then:\n"
              f"  git -C {repo} push https://github.com/{args.org}/{repo.name}.git main\n  Ask it: {question}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
