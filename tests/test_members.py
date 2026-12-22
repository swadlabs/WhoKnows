"""A real team: agents only for the people who signed up, built from their own commits."""

import time
import unittest

from whoknows.members import MemberTeam, owner_of

NOW = time.time()


class Source:
    """A repo's history, written out by hand: what sources.GitHub or LocalGit would give."""

    def __init__(self, name, commits, owners=()):
        self.name, self._commits, self._owners = name, commits, list(owners)

    def commits(self, days=1825, max_commits=None):
        return self._commits

    def codeowners(self):
        return self._owners


def commit(sha, name, email, subject, files, login="", hours=5):
    return {"sha": sha, "name": name, "email": email, "login": login, "at": NOW - hours * 3600,
            "subject": subject, "body": "", "files": files}


SHOP = Source("shop", [
    commit("a1", "Maya Chen", "maya@example.com", "Retry uploads with backoff when storage times out",
           ["src/uploads/retry.py"], login="mayac"),
    commit("b2", "Sam Ortiz", "sam@example.com", "Add the export command to the CLI", ["src/cli/export.py"]),
    commit("c3", "Maya Chen", "maya@example.com", "Cap upload retries at five", ["src/uploads/retry.py"], hours=30),
], owners=[("/src/cli/", "@sam-o")])

DOCS = Source("docs", [
    commit("d4", "Lee Park", "123+leep@users.noreply.github.com", "Rewrite the upload guide", ["README.md"]),
])

MAYA = {"id": "u_maya", "name": "Maya Chen", "logins": {"mayac"}, "emails": {"maya@example.com"}}
LEE = {"id": "u_lee", "name": "Lee Park", "logins": {"leep"}, "emails": {"lee@example.com"}}
NEW = {"id": "u_new", "name": "Rin", "logins": set(), "emails": {"rin@example.com"}}


class MemberTeamTests(unittest.TestCase):
    def setUp(self):
        self.team = MemberTeam([MAYA, LEE, NEW], [SHOP, DOCS], now=NOW)

    def tearDown(self):
        self.team.close()

    def test_only_people_who_signed_up_get_an_agent(self):
        self.assertEqual(set(self.team.net.agents), {"u_maya", "u_lee", "u_new"})
        self.assertEqual(self.team.commits, {"u_maya": 2, "u_lee": 1, "u_new": 0})

    def test_a_member_asks_and_the_right_teammate_answers(self):
        result = self.team.ask("u_new", "who knows the upload retry?")
        self.assertEqual(result["who"][0]["person"], "Maya Chen")
        self.assertTrue(any("backoff" in q["text"] for q in result["quotes"]))
        self.assertEqual(result["notified"], 0)

    def test_someone_who_never_signed_up_is_left_out_entirely(self):
        result = self.team.ask("u_new", "who knows the export command in the CLI?")
        self.assertEqual(result["who"], [])
        self.assertFalse(any("Sam" in q["person"] for q in result["quotes"]))

    def test_two_repos_keep_their_files_apart(self):
        parts = {p["id"] for p in self.team.net.parts}
        self.assertIn("shop/src/uploads/retry.py", parts)
        self.assertIn("docs/README.md", parts)

    def test_an_unknown_member_cant_ask(self):
        with self.assertRaises(KeyError):
            self.team.ask("u_stranger", "anything?")


class KeepingNothingTests(unittest.TestCase):
    def test_questions_and_quotes_arent_kept_after_an_answer(self):
        team = MemberTeam([MAYA, LEE, NEW], [SHOP, DOCS], now=NOW)
        team.ask("u_new", "who knows the upload retry?", rules={"u_maya": {"*": "ask"}})
        self.assertEqual(team.net.steps, [])
        self.assertEqual([a.gate.blocked for a in team.net.agents.values()], [[], [], []])
        team.close()
        self.assertIsNone(team.net)


class GateReuseTests(unittest.TestCase):
    """The gate may reuse what it worked out only while nothing it depends on has moved."""

    LINE = "The settlement password rotation happens on the third floor every Tuesday"

    def setUp(self):
        from whoknows.gate import Gate
        from whoknows.policy import Policy
        from whoknows.workspace import KeptWorkspace
        self.ws = KeptWorkspace()
        self.ws.write("notes/a.md", self.LINE + "\n")
        self.gate = Gate("maya", self.ws, Policy.from_dict({"ask": ["notes/*"]}))
        self.leaks = lambda: self.gate.leaks({"text": self.LINE}, "sam")

    def test_an_approval_opens_it_and_taking_it_back_closes_it(self):
        self.assertEqual(self.leaks(), "notes/a.md")
        self.gate.approve("notes/a.md", "sam")
        self.assertIsNone(self.leaks())
        self.gate.approved = {}
        self.assertEqual(self.leaks(), "notes/a.md")

    def test_a_new_file_a_new_version_and_a_new_rule_all_count_at_once(self):
        from whoknows.policy import Policy
        self.gate.approve("notes/a.md", "sam")
        self.assertIsNone(self.leaks())
        self.ws.write("notes/a.md", self.LINE + " now\n")  # a new version was never approved
        self.assertEqual(self.leaks(), "notes/a.md")
        self.gate.policy = Policy.from_dict({"auto": ["notes/*"]})
        self.assertIsNone(self.leaks())
        self.gate.policy = Policy.from_dict({"auto": ["notes/a.md"], "ask": ["notes/b.md"]})
        self.ws.write("notes/b.md", "A second private line about the vendor contract renewal\n")
        self.assertEqual(self.gate.leaks({"t": "A second private line about the vendor contract renewal"}, "sam"), "notes/b.md")

    def test_what_one_person_may_see_says_nothing_about_another(self):
        self.gate.approve("notes/a.md", "sam")
        self.assertIsNone(self.leaks())
        self.assertEqual(self.gate.leaks({"text": self.LINE}, "lee"), "notes/a.md")


class SharingRuleTests(unittest.TestCase):
    """A member who asks first: their agent still says who knows, but holds their words back."""

    QUESTION = "who knows the upload retry?"

    def setUp(self):
        self.team = MemberTeam([MAYA, LEE, NEW], [SHOP, DOCS], now=NOW)

    def tearDown(self):
        self.team.close()

    def test_asking_first_holds_the_quote_but_still_points_at_maya(self):
        result = self.team.ask("u_new", self.QUESTION, rules={"u_maya": {"*": "ask"}})
        maya = next(w for w in result["who"] if w["person"] == "Maya Chen")
        self.assertNotIn("backoff", maya["why"])  # the commit's own words wait too
        self.assertIn("src/uploads/retry.py", maya["why"])
        self.assertFalse(any("backoff" in q["text"] for q in result["quotes"]))
        self.assertEqual([(h["owner"], h["path"]) for h in result["held"]], [("u_maya", "notes/commits.md")])
        self.assertIn("backoff", result["held"][0]["text"])
        self.assertEqual(result["blocked"], 0)

    def test_a_teammate_maya_always_allows_gets_the_quote(self):
        rules = {"u_maya": {"*": "ask", "u_new": "share"}}
        result = self.team.ask("u_new", self.QUESTION, rules=rules)
        self.assertTrue(any("backoff" in q["text"] for q in result["quotes"]))
        self.assertEqual(result["held"], [])
        other = self.team.ask("u_lee", self.QUESTION, rules=rules)  # Lee isn't on her list
        self.assertFalse(any("backoff" in q["text"] for q in other["quotes"]))

    def test_rules_apply_to_each_ask_without_a_rebuild(self):
        self.team.ask("u_new", self.QUESTION, rules={"u_maya": {"*": "ask"}})
        result = self.team.ask("u_new", self.QUESTION)
        self.assertTrue(any("backoff" in q["text"] for q in result["quotes"]))
        self.assertEqual(result["held"], [])


class NotesTests(unittest.TestCase):
    """What a member tells their own agent: found by it, quoted from it, under their rules."""

    NOTES = {"u_new": "I own billing and refunds. Ask me about the Stripe webhooks."}
    QUESTION = "who knows the refunds webhooks?"

    def setUp(self):
        self.team = MemberTeam([MAYA, LEE, NEW], [SHOP, DOCS], now=NOW)

    def tearDown(self):
        self.team.close()

    def test_notes_make_someone_with_no_commits_findable_and_quotable(self):
        self.assertEqual(self.team.ask("u_maya", self.QUESTION)["who"], [])
        result = self.team.ask("u_maya", self.QUESTION, notes=self.NOTES)
        self.assertEqual([w["person"] for w in result["who"]], ["Rin"])
        self.assertIn("billing", result["who"][0]["why"])
        self.assertTrue(any("Stripe webhooks" in q["text"] for q in result["quotes"]))

    def test_asking_first_holds_the_notes_too(self):
        result = self.team.ask("u_maya", self.QUESTION, notes=self.NOTES, rules={"u_new": {"*": "ask"}})
        self.assertEqual(result["who"][0]["why"], "wrote about this in their own notes")
        self.assertEqual(result["quotes"], [])
        self.assertEqual([(h["owner"], h["path"]) for h in result["held"]], [("u_new", "notes/mine.md")])

    def test_clearing_the_notes_forgets_them(self):
        self.team.ask("u_maya", self.QUESTION, notes=self.NOTES)
        self.assertEqual(self.team.ask("u_maya", self.QUESTION, notes={})["who"], [])


class OwnerTests(unittest.TestCase):
    def test_matched_by_verified_email_or_github_login(self):
        self.assertEqual(owner_of({"emails": ["maya@example.com"]}, [MAYA]), MAYA)
        self.assertEqual(owner_of({"emails": ["mayac@github.com"]}, [MAYA]), MAYA)
        self.assertEqual(owner_of({"emails": ["9+leep@users.noreply.github.com"]}, [LEE]), LEE)

    def test_a_name_alone_matches_nobody(self):
        self.assertIsNone(owner_of({"name": "Maya Chen", "emails": ["someone@else.com"]}, [MAYA]))
        self.assertIsNone(owner_of({"emails": ["mayac@example.org"]}, [MAYA]))


if __name__ == "__main__":
    unittest.main()
