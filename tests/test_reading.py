"""Questions never wait on GitHub: repos are read in the background, and the last good reading answers meanwhile."""

import contextlib
import io
import json
import threading
import time
import unittest
from unittest import mock

from test_api import SHOP, Browser
from test_auth import ENV, FakeProviders
from test_members import DOCS, commit

from whoknows import api
from whoknows.accounts import Accounts
from whoknows.api import App
from whoknows.auth import SignIn
from whoknows.reading import AGAIN_AFTER, RETRY_AFTER
from whoknows.sources import Gone, SourceError

RETRY = {"question": "who knows the upload retry?"}


class Repo:
    """A repo whose reading can be made slow, broken or gone."""

    name = "shop"

    def __init__(self):
        self.history, self.problem, self.hold, self.reads = SHOP.commits(), None, None, 0

    def commits(self, days=730, max_commits=None):
        self.reads += 1
        if self.hold:
            self.hold.wait(20)
        if self.problem:
            raise self.problem
        return self.history

    def codeowners(self):
        return []


class ReadingTests(unittest.TestCase):
    def setUp(self):
        self.clock = time.time()
        self.accounts = Accounts(":memory:")
        self.repo = Repo()
        self.repos = {"acme/shop": self.repo, "acme/docs": DOCS}
        self.app = App(self.accounts, SignIn("https://whoknows.test", b"s" * 32, env=ENV, fetch=FakeProviders()),
                       "https://whoknows.test", source_for=lambda c: self.repos[c["ref"]], now=lambda: self.clock)
        self.maya, self.sam = Browser(self.app), Browser(self.app)
        self.maya.sign_in("github")
        self.sam.sign_in("google")
        self.team_id = self.maya.go("POST", "/api/teams", {"name": "Shop"}).body["id"]
        self.team = f"/api/teams/{self.team_id}"
        self.sam.go("POST", "/api/join", {"code": self.maya.go("POST", f"{self.team}/invites").body["code"]})

    def tearDown(self):
        if self.repo.hold:
            self.repo.hold.set()
        self.app.close()
        self.accounts.close()

    def connect(self, repo="acme/shop"):
        self.assertEqual(self.maya.go("POST", f"{self.team}/connections", {"repo": repo}).status, 201)

    def ask(self, who=None, question=RETRY):
        return (who or self.sam).go("POST", f"{self.team}/ask", question)

    def later(self, seconds=AGAIN_AFTER + 1):
        self.clock += seconds

    def test_connecting_a_repo_reads_it_before_anyone_asks(self):
        self.connect()
        self.app.reader.settle()
        self.assertEqual(self.repo.reads, 1)
        self.assertEqual(self.maya.go("GET", self.team).body["connections"][0]["state"], "ready")

    def test_you_see_how_much_your_agent_knows_and_owners_see_everyones(self):
        self.connect()
        self.app.reader.settle()
        count = lambda who: {m["name"]: m.get("commits") for m in who.go("GET", self.team).body["members"]}
        self.assertEqual(count(self.maya), {"Maya Chen": 2, "Sam Ortiz": 1})
        self.assertEqual(count(self.sam), {"Maya Chen": None, "Sam Ortiz": 1})

    def test_every_client_says_which_repo_an_answer_is_missing(self):
        from whoknows.msteams import answer_card
        from whoknows.slack import answer_blocks
        result = {"asked": 1, "know": 0, "who": [],
                  "sure": "nobody", "headline": "Nobody's agent knows of anyone working on that yet.", "quotes": [], "notified": 0, "waiting": [],
                  "unread": [{"repo": "acme/api", "why": "couldn't reach GitHub"}]}
        for shown in (answer_blocks(result), answer_card("who?", result)):
            self.assertIn("This answer doesn't include acme/api: couldn't reach GitHub.", json.dumps(shown))

    def test_a_question_during_a_slow_read_is_answered_from_the_last_one(self):
        self.connect()
        self.assertEqual(self.ask().body["who"][0]["person"], "Maya Chen")
        self.later()
        self.repo.hold = threading.Event()
        self.repo.history = [commit("z9", "Sam Ortiz", "sam@example.com", "Rework the refund ledger", ["ledger.py"])]
        started = time.monotonic()
        reply = self.ask()
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(reply.body["who"][0]["person"], "Maya Chen")
        self.repo.hold.set()
        self.app.reader.settle()
        self.assertEqual(self.ask(self.maya, {"question": "who knows the refund ledger?"}).body["who"][0]["person"], "Sam Ortiz")

    def test_the_very_first_question_waits_a_little_then_says_whats_happening(self):
        self.repo.hold = threading.Event()
        before, api.FIRST_READ = api.FIRST_READ, 0.2
        self.addCleanup(setattr, api, "FIRST_READ", before)
        self.connect()
        reply = self.ask()
        self.assertEqual(reply.status, 503)
        self.assertIn("for the first time", reply.body["error"])
        self.assertEqual(self.maya.go("GET", self.team).body["connections"][0]["state"], "reading")
        self.repo.hold.set()
        self.app.reader.settle()
        self.assertEqual(self.ask().status, 200)

    def test_github_being_down_keeps_the_last_good_answer(self):
        self.connect()
        self.ask()
        self.repo.problem = SourceError("couldn't reach GitHub")
        self.later()
        self.ask()
        self.app.reader.settle()
        self.assertEqual(self.ask().body["who"][0]["person"], "Maya Chen")
        self.assertEqual(self.maya.go("GET", self.team).body["connections"][0]["error"], "couldn't reach GitHub")

    def test_a_repo_we_may_no_longer_read_is_forgotten_at_once(self):
        self.connect()
        self.ask()
        self.repo.problem = Gone("no repo acme/shop, or it's private")
        self.later()
        self.ask()
        self.app.reader.settle()
        reply = self.ask()
        self.assertEqual(reply.status, 502)
        self.assertIn("no repo acme/shop", reply.body["error"])
        self.assertEqual(list(self.app.reader.folder.rglob("snapshot.json")), [])
        self.repo.problem = None  # and it's back when they give access again
        self.later(RETRY_AFTER + 1)
        self.assertEqual(self.ask().body["who"][0]["person"], "Maya Chen")

    def test_one_broken_repo_doesnt_stop_the_others_and_the_answer_says_so(self):
        self.connect()
        self.app.reader.settle()
        self.repos["acme/broken"] = broken = Repo()
        broken.problem = Gone("no repo acme/broken, or it's private")
        self.connect("acme/broken")
        self.app.reader.settle()
        answer = self.ask().body
        self.assertEqual(answer["who"][0]["person"], "Maya Chen")
        self.assertEqual(answer["unread"], [{"repo": "acme/broken", "why": "no repo acme/broken, or it's private"}])

    def test_someone_who_leaves_is_gone_from_the_next_answer_even_if_github_is_slow(self):
        export = {"question": "who knows the CLI export command?"}
        self.connect()
        self.assertEqual(self.ask(self.maya, export).body["who"][0]["person"], "Sam Ortiz")
        self.later()
        self.repo.hold = threading.Event()
        self.assertEqual(self.sam.go("POST", f"{self.team}/leave").status, 200)
        self.assertEqual(self.ask(self.maya, export).body["who"], [])

    def test_taking_a_repo_away_counts_from_the_next_question_and_deletes_it(self):
        self.connect()
        self.connect("acme/docs")
        self.app.reader.settle()
        self.ask()
        shop = next(c for c in self.maya.go("GET", self.team).body["connections"] if c["ref"] == "acme/shop")
        self.maya.go("DELETE", f"{self.team}/connections/{shop['id']}")
        self.assertEqual(self.ask().body["who"], [])
        self.app.tick()
        self.assertEqual(len(list(self.app.reader.folder.rglob("snapshot.json"))), 1)

    def test_quiet_and_deleted_teams_are_let_go(self):
        self.connect()
        self.ask()
        self.later(api.IDLE_AFTER + 1)
        self.app.tick()
        self.assertEqual((self.app._built, list(self.app.reader.folder.rglob("snapshot.json"))), ({}, []))
        self.assertEqual(self.ask().body["who"][0]["person"], "Maya Chen")  # and read again when someone's back
        for person in (self.maya, self.sam):
            person.go("DELETE", "/api/me", {"confirm": "delete my account"})
        self.app.tick()
        self.assertEqual((self.app._built, list(self.app.reader.folder.rglob("snapshot.json"))), ({}, []))

    def test_a_team_deleted_while_its_agents_are_being_made_stays_deleted(self):
        self.connect()
        self.app.reader.settle()
        made, api_team = [], api.MemberTeam

        def slow_team(*args, **kwargs):  # the team goes at the worst moment
            self.app.forget_team(self.team_id)
            made.append(api_team(*args, **kwargs))
            return made[-1]

        self.accounts._touch(self.team_id)
        with mock.patch.object(api, "MemberTeam", slow_team):
            self.ask()
        self.assertTrue(made)
        self.assertEqual(self.app._built, {})

    def test_remaking_one_teams_agents_can_fail_without_holding_up_another(self):
        self.connect()
        other = self.maya.go("POST", "/api/teams", {"name": "Other"}).body["id"]
        self.maya.go("POST", f"/api/teams/{other}/connections", {"repo": "acme/shop"})
        self.maya.go("POST", f"/api/teams/{other}/ask", RETRY)
        self.ask()
        self.app.reader.settle()
        self.repo.history = SHOP.commits() + [commit("n1", "Maya Chen", "maya@example.com", "Rework the refund ledger", ["ledger.py"])]
        self.later()
        build = self.app._build
        with mock.patch.object(self.app, "_build", side_effect=lambda t: build(t) if t == other else 1 / 0), \
                contextlib.redirect_stderr(io.StringIO()):
            self.ask()
            self.app.reader.settle()
        self.assertEqual(self.app._built[other][2].commits, {self.maya.go("GET", "/api/me").body["user"]["id"]: 3})
        refund = {"question": "who knows the refund ledger?"}
        self.assertEqual(self.ask(question=refund).status, 200)  # still the old agents, and it tries again
        self.app.reader.settle()
        self.assertEqual(self.ask(question=refund).body["who"][0]["person"], "Maya Chen")

    def test_two_teams_with_the_same_public_repo_share_one_reading(self):
        self.connect()
        self.app.reader.settle()
        other = self.maya.go("POST", "/api/teams", {"name": "Other"}).body["id"]
        self.maya.go("POST", f"/api/teams/{other}/connections", {"repo": "Acme/shop".lower()})
        self.assertEqual(self.maya.go("POST", f"/api/teams/{other}/ask", RETRY).status, 200)
        self.assertEqual(self.repo.reads, 1)

    def test_questions_asked_while_agents_are_swapped_all_get_answers(self):
        self.connect()
        self.ask()
        self.app.limits.rules = {}
        replies, stop = [], threading.Event()

        def keep_asking():
            while not stop.is_set():
                replies.append(self.ask().status)

        askers = [threading.Thread(target=keep_asking) for _ in range(4)]
        for t in askers:
            t.start()
        for n in range(15):
            self.repo.history = SHOP.commits() + [commit(f"n{n}", "Sam Ortiz", "sam@example.com", f"Change {n}", ["x.py"])]
            self.later()
            time.sleep(0.05)
        stop.set()
        for t in askers:
            t.join()
        self.assertGreater(len(replies), 20)
        self.assertEqual(set(replies), {200})


if __name__ == "__main__":
    unittest.main()
