"""A quick end-to-end check of a running WhoKnows API, staging or your own machine, with real test accounts.

It does what a new team does on its first day: make a team, invite, join, connect a public repo, ask, ask first,
approve, be busy, and take it all away again. It prints how long each step took, and stops at the first one that's
wrong. Nothing of yours is touched: it makes its own team and deletes it.

    export SMOKE_TOKEN_A=...   the first test account's token
    export SMOKE_TOKEN_B=...   the second one's (it should have commits in the repo)
    python3 tools/smoke.py https://staging.example.com --repo your-test-org/public-repo --ask "who knows the login page?"

To get a token: sign in at <API>/auth/github/start?next=/api/me as the test account, then copy the wk_session
cookie from the browser's developer tools. It's a password: never paste one from a real account, or into a chat.

--delete-accounts also deletes both test accounts at the end, to check that too.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

SLOW = {"first question": 10.0}  # a team's very first answer may wait for its repo to be read
USUAL = 2.0


class Wrong(Exception):
    pass


class Person:
    def __init__(self, base: str, token: str | None):
        self.base, self.token = base.rstrip("/"), token

    def __call__(self, method: str, path: str, body: dict | None = None, want: int = 200) -> dict:
        headers = {"Content-Type": "application/json", "User-Agent": "whoknows-smoke"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = json.dumps(body or {}).encode() if method != "GET" else None
        request = urllib.request.Request(self.base + path, data, headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30) as r:
                status, said = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, said = e.code, e.read()
        except OSError as e:
            raise Wrong(f"couldn't reach {self.base} ({e})") from None
        try:
            out = json.loads(said or b"{}")
        except ValueError:
            raise Wrong(f"{method} {path} answered {status} with something that isn't JSON") from None
        if status != want:
            raise Wrong(f"{method} {path} answered {status}, not {want}: {out.get('error', out)}")
        return out


def check(ok, otherwise: str) -> None:
    if not ok:
        raise Wrong(otherwise)


def run(base: str, token_a: str, token_b: str, repo: str, question: str, delete_accounts: bool = False, say=print) -> int:
    a, b, nobody = Person(base, token_a), Person(base, token_b), Person(base, None)
    slow, team = [], ""

    def step(name: str, do):
        started = time.monotonic()
        out = do()
        took = time.monotonic() - started
        late = took > SLOW.get(name, USUAL)
        if late:
            slow.append(name)
        say(f"  ok  {name:<34} {took:6.2f} s{'   SLOW' if late else ''}")
        return out

    def held():
        out = a("POST", f"{team}/ask", {"question": question})
        mine = [w for w in out["waiting"] if w["person"] == me_b["user"]["name"]]
        check(mine, "asking first didn't hold the quote. Does the second account have commits in the repo?")
        check(not any(q["person"] == me_b["user"]["name"] for q in out["quotes"]), "a held quote was shown anyway")
        return mine[0]

    try:
        health = step("health", lambda: nobody("GET", "/api/health"))
        check(health.get("backup") != "late", "the nightly backup is late")
        step("signed out is refused", lambda: nobody("GET", "/api/me", want=401))
        me_a, me_b = step("both accounts sign in", lambda: (a("GET", "/api/me"), b("GET", "/api/me")))
        check(me_a["user"]["id"] != me_b["user"]["id"], "both tokens are the same account")
        made = step("make a team", lambda: a("POST", "/api/teams", {"name": "Smoke test"}, want=201))
        team = f"/api/teams/{made['id']}"
        step("an outsider can't see it", lambda: b("GET", team, want=404))
        code = step("invite", lambda: a("POST", f"{team}/invites", want=201))["code"]
        step("join", lambda: b("POST", "/api/join", {"code": code}))
        step("connect a repo", lambda: a("POST", f"{team}/connections", {"repo": repo}, want=201))
        first = step("first question", lambda: a("POST", f"{team}/ask", {"question": question}))
        check(any(w["person"] == me_b["user"]["name"] for w in first["who"]),
              f"nobody named {me_b['user']['name']} for that question; got {[w['person'] for w in first['who']]}")
        step("second question", lambda: a("POST", f"{team}/ask", {"question": question}))
        counts = step("commit counts", lambda: a("GET", team))["members"]
        check(all("commits" in m for m in counts), "an owner should see how many commits each agent knows")
        step("ask me first", lambda: b("POST", f"{team}/sharing", {"default": "ask"}))
        waiting = step("the quote is held", held)
        step("only its owner can answer", lambda: a("POST", f"{team}/requests/{waiting['request']}", {"choice": "once"}, want=404))
        step("allow once", lambda: b("POST", f"{team}/requests/{waiting['request']}", {"choice": "once"}))
        yours = step("now the quote shows", lambda: a("GET", f"{team}/requests"))["yours"]
        check(yours and yours[0]["status"] == "allowed" and yours[0].get("quote"), "the allowed quote didn't show up")
        step("busy for 30 minutes", lambda: b("POST", "/api/me/busy", {"minutes": 30}))
        check(step("held until they're free", held).get("busy_until"), "the asker wasn't told until when they're busy")
        step("free again", lambda: b("POST", "/api/me/busy", {"minutes": 0}))
    except Wrong as e:
        say(f"WRONG  {e}")
        return 1
    finally:
        if team:  # whatever happened, leave nothing behind
            for person in (b, a):
                try:
                    person("POST", f"{team}/sharing", {"default": "share"})
                    person("POST", "/api/me/busy", {"minutes": 0})
                    person("POST", f"{team}/leave")
                except Wrong as e:
                    say(f"  left behind: {e}")
    if delete_accounts:
        try:
            for person in (a, b):
                person("DELETE", "/api/me", {"confirm": "delete my account"})
                person("GET", "/api/me", want=401)
            say("  ok  both accounts deleted")
        except Wrong as e:
            say(f"WRONG  {e}")
            return 1
    say(f"Slower than it should be: {', '.join(slow)}." if slow else "Everything works, and nothing was slow.")
    return 1 if slow else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base", help="the API's address")
    parser.add_argument("--repo", required=True, help="a public repo the second account has commits in")
    parser.add_argument("--ask", required=True, help="a question the second account's commits answer")
    parser.add_argument("--delete-accounts", action="store_true", help="delete both test accounts at the end")
    args = parser.parse_args()
    tokens = [os.environ.get(f"SMOKE_TOKEN_{x}", "") for x in "AB"]
    if not all(tokens):
        print("Set SMOKE_TOKEN_A and SMOKE_TOKEN_B first (see --help).", file=sys.stderr)
        return 2
    print(f"{args.base}")
    return run(args.base, *tokens, args.repo, args.ask, args.delete_accounts)


if __name__ == "__main__":
    raise SystemExit(main())
