"""Failure drills: something WhoKnows leans on breaks, and people get a plain answer, with a useful line in the log."""

import contextlib
import io
import json
import sqlite3
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from test_api import SHOP, Browser
from test_auth import ENV, FakeProviders

from whoknows.accounts import Accounts
from whoknows.api import App, serve
from whoknows.auth import SignIn
from whoknows.reading import AGAIN_AFTER

RETRY = {"question": "who knows the upload retry?"}


class DrillCase(unittest.TestCase):
    def setUp(self):
        self.clock = time.time()
        self.accounts = Accounts(":memory:")
        self.app = App(self.accounts, SignIn("https://whoknows.test", b"s" * 32, env=ENV, fetch=FakeProviders()),
                       "https://whoknows.test", source_for=lambda c: SHOP, now=lambda: self.clock, background=False)
        self.maya, self.sam = Browser(self.app), Browser(self.app)
        self.maya.sign_in("github")
        self.sam.sign_in("google")
        self.team = "/api/teams/" + self.maya.go("POST", "/api/teams", {"name": "Shop"}).body["id"]
        self.sam.go("POST", "/api/join", {"code": self.maya.go("POST", f"{self.team}/invites").body["code"]})
        self.maya.go("POST", f"{self.team}/connections", {"repo": "acme/shop"})
        self.log = io.StringIO()

    def tearDown(self):
        self.app.close()
        self.accounts.close()

    def ask(self):
        with contextlib.redirect_stderr(self.log):
            return self.sam.go("POST", f"{self.team}/ask", RETRY)

    def over_http(self, path, body=None):
        """The same, through the real server: (status, body)."""
        server = serve(self.app, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{path}",
                                         json.dumps(body).encode() if body is not None else None,
                                         {"Authorization": "Bearer " + self.sam.cookies["wk_session"], "Content-Type": "application/json"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with contextlib.redirect_stderr(self.log):
            try:
                with opener.open(request, timeout=20) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())

    def test_the_disk_is_full(self):
        self.assertEqual(self.ask().body["who"][0]["person"], "Maya Chen")
        self.app.reader.settle()
        self.clock += AGAIN_AFTER + 1
        with mock.patch.object(Path, "write_text", side_effect=OSError(28, "No space left on device")), \
                contextlib.redirect_stderr(self.log):
            self.assertEqual(self.ask().body["who"][0]["person"], "Maya Chen")
            self.app.reader.settle()
        self.assertEqual(self.ask().body["who"][0]["person"], "Maya Chen")
        self.assertIn("No space left", self.log.getvalue())
        shown = json.dumps(self.maya.go("GET", self.team).body)
        self.assertNotIn("No space left", shown)

    def test_the_database_is_locked(self):
        with mock.patch.object(self.accounts, "_all", side_effect=sqlite3.OperationalError("database is locked")):
            status, body = self.over_http(f"{self.team}/ask", RETRY)
        self.assertEqual((status, body), (500, {"error": "Something went wrong on our side."}))
        self.assertIn("database is locked", self.log.getvalue())
        self.assertEqual(self.ask().status, 200)

    def test_everyone_arrives_in_the_same_second(self):
        server = serve(self.app, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        ready, answered = threading.Barrier(60), []

        def arrive():
            ready.wait()
            with contextlib.suppress(OSError):
                with opener.open(f"http://127.0.0.1:{server.server_address[1]}/api/health", timeout=10) as r:
                    answered.append(r.status)

        people = [threading.Thread(target=arrive) for _ in range(60)]
        for p in people:
            p.start()
        for p in people:
            p.join()
        self.assertEqual(answered, [200] * 60)

    def test_the_ai_is_down_or_slow_to_fail(self):
        def down(question, quotes):
            raise TimeoutError("api.anthropic.com timed out")
        self.app.summarize = down
        reply = self.ask()
        self.assertEqual(reply.status, 200)
        self.assertEqual(reply.body["who"][0]["person"], "Maya Chen")
        self.assertNotIn("summary", reply.body)
        self.assertNotIn("anthropic", json.dumps(reply.body))

    def test_telling_someone_fails_but_the_asker_still_gets_their_answer(self):
        self.maya.go("POST", f"{self.team}/sharing", {"default": "ask"})
        for broken in ("slack", "mail"):
            with self.subTest(broken=broken):
                self.accounts._do("DELETE FROM requests")
                target = (self.app.slack, "tell") if broken == "slack" else (self.app.mailer, "send")
                with mock.patch.object(*target, side_effect=ConnectionError("no route to host")):
                    reply = self.ask()
                self.assertEqual(reply.status, 200)
                self.assertEqual(reply.body["waiting"][0]["person"], "Maya Chen")
                self.assertEqual(len(self.maya.go("GET", f"{self.team}/requests").body["for_you"]), 1)  # it's there in the app
                with mock.patch.object(self.app.mailer, "send") as send:
                    self.app.tick()
                self.assertEqual(send.call_count, 1)  # and she's told a minute later
        self.assertIn("no route to host", self.log.getvalue())

    def test_answering_a_request_counts_even_when_the_asker_cant_be_told(self):
        self.maya.go("POST", f"{self.team}/sharing", {"default": "ask"})
        rid = self.ask().body["waiting"][0]["request"]
        with mock.patch.object(self.app.slack, "answered", side_effect=ConnectionError("slack is down")), \
                contextlib.redirect_stderr(self.log):
            self.assertEqual(self.maya.go("POST", f"{self.team}/requests/{rid}", {"choice": "once"}).status, 200)
        self.assertIn("backoff", self.sam.go("GET", f"{self.team}/requests").body["yours"][0]["quote"])

    def test_a_restart_in_the_middle_loses_nothing_that_was_saved(self):
        self.maya.go("POST", f"{self.team}/sharing", {"default": "ask"})
        self.ask()
        self.app.close()  # the old server goes; a new one has the same database and nothing read
        self.app = App(self.accounts, self.app.signin, "https://whoknows.test", source_for=lambda c: SHOP, now=lambda: self.clock)
        self.maya.app = self.sam.app = self.app
        self.assertEqual(self.ask().body["waiting"][0]["person"], "Maya Chen")
        self.assertEqual(len(self.maya.go("GET", f"{self.team}/requests").body["for_you"]), 1)  # the same request, once


if __name__ == "__main__":
    unittest.main()
