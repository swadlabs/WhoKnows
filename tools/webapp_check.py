"""The web app in a real browser, against a real API server on this machine: signing in, joining, asking, asking
first, answering, busy, notes, and what people see when things break. On a computer's screen and a phone's.

    cd web && NEXT_PUBLIC_BASE_PATH= NEXT_PUBLIC_API_URL=http://127.0.0.1:8466 npm run build && cd ..
    pip install playwright && playwright install chromium
    python3 tools/webapp_check.py [--shots FOLDER] [--axe path/to/axe.min.js] [--browser /usr/bin/google-chrome]

Signing in uses the stand-in for GitHub and Google from tests/, so it needs no accounts and no network.
"""

from __future__ import annotations

import argparse
import functools
import re
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from playwright.sync_api import expect, sync_playwright  # noqa: E402
from test_api import SHOP  # noqa: E402
from test_auth import ENV, FakeProviders  # noqa: E402

from whoknows.accounts import Accounts  # noqa: E402
from whoknows.api import App, serve  # noqa: E402
from whoknows.auth import SignIn  # noqa: E402
from whoknows.sources import Gone  # noqa: E402

API = 8466  # the build above has this address in it
PEOPLE = {"maya": ("github", "101", "Maya Chen", "maya@example.com", "mayac"),
          "sam": ("google", "g-7", "Sam Ortiz", "sam@example.com", None)}


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class Missing:
    name = "nope"

    def commits(self, *_):
        raise Gone("no repo acme/nope, or it's private and WhoKnows' GitHub App can't see it")

    codeowners = commits


class Check:
    def __init__(self, browser, size: tuple, shots: Path | None, axe: str | None):
        self.size, self.shots, self.axe, self.problems = size, shots, axe, []
        self.accounts = Accounts(":memory:")
        pages = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT / "web" / "out")))
        self.site = f"http://127.0.0.1:{pages.server_address[1]}"
        self.app = App(self.accounts, SignIn(f"http://127.0.0.1:{API}", b"s" * 32, env=ENV, fetch=FakeProviders()),
                       f"http://127.0.0.1:{API}", source_for=lambda c: SHOP if c["ref"] == "acme/shop" else Missing(), web=self.site)
        self.app.votes_from = 0  # as after the week's notice
        self.servers = [pages, serve(self.app, port=API)]
        for s in self.servers:
            threading.Thread(target=s.serve_forever, daemon=True).start()
        self.browser = browser

    def close(self):
        for s in self.servers:
            s.shutdown()
            s.server_close()
        self.app.close()
        self.accounts.close()

    def person(self, name: str, address: str | None = None):
        """A new browser, back from the sign-in provider with its one-time code."""
        context = self.browser.new_context(viewport={"width": self.size[0], "height": self.size[1]}, reduced_motion="reduce")
        page = context.new_page()
        page.set_default_timeout(10_000)
        page.on("pageerror", lambda e: self.problems.append(f"{name}: page error: {e}"))
        page.on("console", lambda m: self.problems.append(f"{name}: console: {m.text}")
                if m.type == "error" and "Failed to load resource" not in m.text else None)
        if address:
            page.goto(address)  # an invite, opened signed out: the app keeps it through signing in
            expect(page.get_by_role("link", name=re.compile("GitHub|Google")).or_(
                page.get_by_role("button", name=re.compile("GitHub|Google"))).first).to_be_visible()
        provider, subject, who, email, login = PEOPLE[name]
        profile = {"provider": provider, "subject": subject, "name": who, "email": email, "login": login}
        page.goto(dict(self.app._hand_off(profile, f"{self.site}/app/").headers)["Location"])
        return page

    def look(self, page, name: str):
        """A picture, nothing wider than the screen, and no accessibility problems."""
        if self.shots:
            page.screenshot(path=str(self.shots / f"{self.size[0]}-{name}.png"), full_page=True)
        wide = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        if wide > 0:
            self.problems.append(f"{name}: {wide}px wider than the screen")
        if self.axe:
            page.add_script_tag(path=self.axe)
            for v in page.evaluate("axe.run().then(r => r.violations.map(v => v.id + ': ' + v.nodes.map(n => n.target).slice(0, 3).join(' | ')))"):
                self.problems.append(f"{name}: accessibility: {v}")

    def tab(self, page, name: str):
        page.get_by_role("navigation", name="Team").get_by_role("button", name=re.compile(f"^{name}")).click()

    def run(self):
        maya = self.person("maya")
        expect(maya).not_to_have_url(re.compile("wk_code"))  # the code doesn't stay in the address
        self.look(maya, "1-no-teams")
        maya.get_by_label(re.compile("team", re.I)).first.fill("Shop")
        maya.get_by_role("button", name=re.compile("^(Make|Create)")).first.click()
        expect(maya.get_by_role("heading", name="Shop")).to_be_visible()
        self.tab(maya, "Team")
        maya.get_by_label("Connect a public GitHub repo").fill("acme/shop")
        maya.get_by_role("button", name="Connect", exact=True).click()
        expect(maya.get_by_text("2 commits · owner")).to_be_visible()  # shows up by itself once it's been read
        maya.get_by_role("button", name="Make an invite link").click()
        invite = maya.get_by_text("works for 7 days").inner_text().split(" · ")[0]
        self.look(maya, "2-team")

        sam = self.person("sam", invite)
        expect(sam.get_by_role("heading", name="Shop")).to_be_visible()  # the invite outlived signing in
        sam.get_by_label("Ask your team's agents").fill("who knows the upload retry?")
        sam.get_by_role("button", name="Ask", exact=True).last.click()
        expect(sam.get_by_role("heading", name="Maya Chen knows this.")).to_be_visible()
        expect(sam.get_by_text("1. Maya Chen")).to_be_visible()
        expect(sam.get_by_text("storage times out").first).to_be_visible()
        self.look(sam, "3-answer")

        # Was she the right person? No, and it was Lee; then take that back and say yes. With the keyboard, too.
        was = sam.get_by_role("region", name="Was this answer right?")
        expect(was.get_by_text("Was Maya Chen the right person?")).to_be_visible()
        lee = self.accounts.sign_in("google", "g-9", "Lee Park", "lee-p@example.com")
        self.accounts.add_member(self.accounts._one("SELECT id FROM teams")["id"], lee["id"])
        sam.get_by_role("button", name="Ask", exact=True).last.click()
        expect(sam.get_by_text("Asked 2 agents")).to_be_visible()
        was.get_by_role("button", name="No", exact=True).click()
        expect(was.get_by_text("Who's the right person, if you know?")).to_be_focused()
        self.look(sam, "3b-who-then")
        was.get_by_label("The right person").select_option("Lee Park")
        was.get_by_role("button", name="Send").click()
        expect(was.get_by_text("That helps your team's next answers")).to_be_visible()
        self.look(sam, "3c-thanks")
        was.get_by_role("button", name="Undo").press("Enter")
        expect(was.get_by_text("Was Maya Chen the right person?")).to_be_visible()
        was.get_by_role("button", name="Yes", exact=True).click()
        expect(was.get_by_text("That helps your team's next answers")).to_be_focused()

        self.tab(maya, "Your agent")
        expect(maya.get_by_text("2 of your commits from the last two years, in acme/shop.")).to_be_visible()
        maya.get_by_text("Ask me first").click()
        expect(maya.get_by_role("radio", name=re.compile("Ask me first"))).to_be_checked()
        self.look(maya, "4-your-agent")
        sam.get_by_role("button", name="Ask", exact=True).last.click()
        expect(sam.get_by_text("Waiting on Maya Chen")).to_be_visible()
        expect(sam.get_by_text("storage times out")).to_have_count(0)  # her words wait
        self.look(sam, "5-waiting")

        maya.reload()  # where you are survives a reload
        self.tab(maya, "Requests")
        self.look(maya, "6-request")
        maya.get_by_role("button", name="Allow once").click()
        self.tab(sam, "Ask")
        sam.reload()
        self.tab(sam, "Requests")
        expect(sam.get_by_text("storage times out").first).to_be_visible()
        self.look(sam, "7-allowed")

        self.tab(maya, "Team")
        maya.get_by_label("Connect a public GitHub repo").fill("acme/nope")
        maya.get_by_role("button", name="Connect", exact=True).click()
        expect(maya.get_by_text(re.compile("Couldn't read it: no repo acme/nope"))).to_be_visible()
        self.look(maya, "8-a-repo-that-cant-be-read")
        self.tab(sam, "Ask")
        sam.get_by_label("Ask your team's agents").fill("who knows the upload retry?")
        sam.get_by_role("button", name="Ask", exact=True).last.click()
        expect(sam.get_by_text(re.compile("doesn.t include acme/nope"))).to_be_visible()

        # The API goes away: a plain sentence, and the question is still there to send again.
        sam.route(f"http://127.0.0.1:{API}/**", lambda r: r.abort())
        sam.get_by_role("button", name="Ask", exact=True).last.click()
        expect(sam.locator("p[role=alert]")).to_be_visible()
        said = sam.locator("p[role=alert]").inner_text()
        if re.search(r"TypeError|fetch|undefined|JSON", said):
            self.problems.append(f"API down: shows raw error text: {said!r}")
        expect(sam.get_by_label("Ask your team's agents")).to_have_value("who knows the upload retry?")
        self.look(sam, "9-api-down")
        sam.unroute(f"http://127.0.0.1:{API}/**")
        sam.route("**/ask", lambda r: r.fulfill(status=502, content_type="text/html", body="<h1>Bad gateway</h1>"))
        sam.get_by_role("button", name="Ask", exact=True).last.click()
        expect(sam.locator("p[role=alert]")).to_be_visible()
        if "<h1>" in sam.locator("p[role=alert]").inner_text():
            self.problems.append("a 502 page from the host is shown as it is")

        # Signed out somewhere else: back to signing in, not a broken page.
        self.accounts._do("DELETE FROM sessions")
        maya.reload()
        expect(maya.get_by_text(re.compile("Sign in|Continue with")).first).to_be_visible()
        self.look(maya, "10-signed-out")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--shots", type=Path)
    parser.add_argument("--axe")
    parser.add_argument("--browser")
    args = parser.parse_args()
    if args.shots:
        args.shots.mkdir(parents=True, exist_ok=True)
    failed = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.browser, args=["--no-proxy-server"])
        for size in ((1440, 900), (390, 844)):
            check = Check(browser, size, args.shots, args.axe)
            try:
                check.run()
            except Exception as e:
                check.problems.append(f"stopped: {str(e).strip()[:900]}")
            finally:
                check.close()
            failed += len(check.problems)
            print(f"{size[0]}px: " + ("all fine" if not check.problems else f"{len(check.problems)} problems"))
            for problem in check.problems:
                print(f"  - {problem}")
        browser.close()
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
