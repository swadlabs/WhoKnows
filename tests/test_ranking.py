"""Who most likely knows, and how sure to be (ranking.py). How well it does on real repos: tools/eval_routing.py."""

import unittest

from test_members import LEE, MAYA, NEW, NOW, Source, commit

from whoknows.members import MemberTeam
from whoknows.ranking import Ranking, decide, headline

DAY = 86400


def reply(score, cover=1.0, found=True):
    return {"score": score, "cover": cover, "found": found}


class RankingTests(unittest.TestCase):
    def setUp(self):
        self.r = Ranking(NOW, skip={"code"})
        self.n = 0

    def did(self, who, subject, files, days=10, times=1, body=""):
        for _ in range(times):
            self.n += 1
            self.r.commit(who, {"subject": subject, "body": body, "files": files, "at": NOW - days * DAY})

    def best(self, question):
        want = self.r.about(question)
        return max(("maya", "lee"), key=lambda p: self.r.weigh(p, want)["score"])

    def test_the_person_who_did_it_beats_the_person_who_does_the_most(self):
        self.did("lee", "Polish the landing page", ["web/page.tsx"], times=12)
        self.did("maya", "Rotate session cookies", ["auth/session.py"], times=4)
        self.assertEqual(self.best("who knows the session cookies?"), "maya")
        self.assertEqual(self.best("who knows the landing page?"), "lee")

    def test_whoever_built_it_a_year_ago_is_still_found(self):
        self.did("maya", "Add the refund ledger", ["billing/ledger.py"], days=360, times=6)
        self.did("lee", "Tidy the settings page", ["web/settings.tsx"], days=100, times=6)
        self.did("maya", "Fix a link", ["web/footer.tsx"], days=5)
        self.assertEqual(self.best("who built the refund ledger?"), "maya")

    def test_touching_everything_once_doesnt_make_an_expert(self):
        self.did("lee", "Reformat the repo", [f"src/{x}.py" for x in "abcdefghijklmnopqrstuvwxyz"] + ["auth/session.py"])
        self.did("maya", "Reject expired tokens", ["auth/session.py"])
        self.assertEqual(self.best("who should review session.py?"), "maya")

    def test_how_a_question_is_put_doesnt_matter(self):
        self.did("maya", "Quiet hours", ["quiet.py"])
        for question in ("who should review a change to quiet hours?", "Hey, does anyone know about the quiet hours", "quiet hours",
                         "where are quiet hours handled?", "who can help me with quiet hours please"):
            self.assertEqual(self.r.about(question), ["hour", "quiet"], question)
        self.assertEqual(self.r.about("who knows?"), [])
        self.assertIn("system", self.r.about("who can help me with the build system?"))
        self.assertIn("build", self.r.about("who can help me with the build system?"))

    def test_a_word_nobody_used_gives_way_to_words_for_the_same_thing(self):
        self.did("maya", "Rework auth", ["auth/tokens.py"])
        self.assertIn("auth", self.r.about("who knows the login?"))
        self.did("lee", "Move the login button", ["web/login.tsx"])
        self.assertEqual(self.r.about("who knows the login?"), ["login"])

    def test_notes_count_a_lot_and_only_while_theyre_there(self):
        self.did("maya", "Polish the page", ["web/page.tsx"], times=5)
        self.did("lee", "Fix a link", ["web/page.tsx"])
        self.r.note("lee", "I own billing and refunds")
        self.assertEqual(self.best("who knows refunds?"), "lee")
        self.r.note("lee", "")
        self.assertFalse(self.r.weigh("lee", self.r.about("who knows refunds?"))["found"])

    def test_a_clock_in_the_future_and_an_empty_team_break_nothing(self):
        self.r.person("maya")
        self.assertFalse(self.r.weigh("maya", ["x"])["found"])
        self.did("lee", "From tomorrow", ["a.py"], days=-4000)
        self.assertLess(self.r.weigh("lee", ["tomorrow"])["score"], 1)


class DecideTests(unittest.TestCase):
    def test_one_who_stands_out_and_did_the_thing_knows(self):
        self.assertEqual(decide({"a": reply(0), "b": reply(-3)}), ("knows", ["a"]))

    def test_standing_out_without_having_done_it_isnt_knowing(self):
        self.assertEqual(decide({"a": reply(0, 0.46), "b": reply(-3, 0.46)}, size=4), ("likely", ["a"]))

    def test_close_ones_are_named_together_and_far_ones_arent(self):
        self.assertEqual(decide({"a": reply(0), "b": reply(-0.1), "c": reply(-4)}), ("likely", ["a", "b"]))
        self.assertEqual(len(decide({x: reply(0) for x in "abcdef"})[1]), 3)

    def test_nothing_that_matches_well_is_a_guess_and_says_so(self):
        sure, named = decide({"a": reply(0, 0.2), "b": reply(-0.1, 0.1), "c": reply(-3, 0.1)})
        self.assertEqual((sure, named), ("guess", ["a", "b"]))
        self.assertEqual(headline(sure, ["Maya", "Lee"]), "Nobody clearly knows this. Closest: Maya and Lee.")

    def test_a_long_question_needs_less_of_itself_matched(self):
        self.assertEqual(decide({"a": reply(0, 0.35)}, size=2)[0], "guess")
        self.assertNotEqual(decide({"a": reply(0, 0.35)}, size=6)[0], "guess")

    def test_when_the_asker_did_most_of_it_nobody_else_is_a_sure_thing(self):
        self.assertEqual(decide({"a": reply(-1)}, reply(0))[0], "likely")
        self.assertEqual(decide({"a": reply(-1)}, reply(0, 0, found=False))[0], "knows")

    def test_nobody(self):
        self.assertEqual(decide({}), ("nobody", []))
        self.assertIn("Nobody's agent", headline("nobody", []))
        self.assertEqual(headline("likely", ["Maya", "Lee", "Sam"]), "Probably Maya, or Lee or Sam.")


class TeamTests(unittest.TestCase):
    """The same, asked through a team's agents."""

    def team(self, *commits):
        team = MemberTeam([MAYA, LEE, NEW], [Source("shop", list(commits))], now=NOW)
        self.addCleanup(team.close)
        return team

    def test_the_answer_says_how_sure_it_is(self):
        team = self.team(commit("1", "Maya Chen", "maya@example.com", "Rotate session cookies", ["auth/session.py"]),
                         commit("2", "Lee Park", "lee@example.com", "Export to CSV", ["cli/export.py"]))
        r = team.ask("u_new", "who knows the session cookies?")
        self.assertEqual((r["sure"], r["headline"], r["know"]), ("knows", "Maya Chen knows this.", 1))
        r = team.ask("u_new", "who knows quantum gardening?")
        self.assertEqual((r["sure"], r["who"], r["know"]), ("nobody", [], 0))

    def test_asking_about_your_own_work_says_so(self):
        team = self.team(*[commit(str(n), "Maya Chen", "maya@example.com", "Rotate session cookies", ["auth/session.py"]) for n in range(6)],
                         commit("9", "Lee Park", "lee@example.com", "Fix a session typo", ["auth/session.py"]))
        r = team.ask("u_maya", "who knows the session cookies?")
        self.assertIn("You've done the most on this yourself.", r["headline"])
        self.assertNotEqual(r["sure"], "knows")

    def test_someone_who_asks_to_be_asked_first_is_named_without_their_words(self):
        team = self.team(commit("1", "Maya Chen", "maya@example.com", "Rotate zebra cookies", ["auth/session.py"]))
        r = team.ask("u_new", "who knows the session cookies?", rules={"u_maya": {"*": "ask"}})
        self.assertEqual(r["who"][0]["person"], "Maya Chen")
        self.assertNotIn("zebra", str({**r, "held": None}))


if __name__ == "__main__":
    unittest.main()
