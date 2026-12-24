""" "Was this the right person?": what a vote keeps, who may cast one, and what it does to the next answer."""

import json
import unittest

from test_api import SHOP, Browser
from test_auth import ENV, FakeProviders
from test_members import NOW
from test_msteams import TeamsTests, activity, text_of
from test_slack import SlackTests

from whoknows.accounts import AccountError, Accounts, KEEP_VOTES_DAYS
from whoknows.api import FEWEST_VOTES, VOTE_DAYS, App
from whoknows.auth import SignIn
from whoknows.ranking import Ranking

DAY = 86400


class RankingTests(unittest.TestCase):
    def setUp(self):
        self.r = Ranking(NOW)
        for n in range(12):
            self.r.commit("maya", {"subject": "Retry the upload", "body": "", "files": ["src/upload.py"], "at": NOW - n * DAY})
        self.r.commit("lee", {"subject": "Polish the banner", "body": "", "files": ["web/banner.tsx"], "at": NOW - DAY})
        self.r.person("ann")

    def vote(self, voter, topic, named, right):
        return {"voter": voter, "topic": topic.split(), "named": named, "right": right}

    def first(self, question):
        want = self.r.about(question)
        return max(("maya", "lee", "ann"), key=lambda p: self.r.weigh(p, want)["score"])

    def test_two_votes_put_someone_first_even_with_no_commits(self):
        self.assertEqual(self.first("who knows the upload retry?"), "maya")
        self.r.votes([self.vote(v, "upload retry", "maya", "ann") for v in ("sam", "kim")])
        self.assertEqual(self.first("who knows the upload retry?"), "ann")
        self.assertTrue(self.r.weigh("ann", ["upload", "retry"])["vouched"])

    def test_a_vote_stays_on_its_topic(self):
        self.r.votes([self.vote(v, "upload retry", "maya", "ann") for v in "abcdef"])
        self.assertEqual(self.r.voted("ann", ["banner"]), (0.0, 0.0))
        self.assertGreater(self.r.weigh("lee", ["banner"])["score"], self.r.weigh("ann", ["banner"])["score"])

    def test_one_person_voting_many_times_counts_once(self):
        once = [self.vote("sam", "upload retry", "maya", "ann")]
        many = once + [self.vote("sam", f"upload retry w{n}", "maya", "ann") for n in range(30)]
        self.r.votes(once)
        alone = self.r.voted("ann", ["upload", "retry"])
        self.r.votes(many)
        self.assertEqual(self.r.voted("ann", ["upload", "retry"]), alone)

    def test_no_without_a_name_only_counts_against(self):
        before = self.r.weigh("maya", ["upload", "retry"])
        self.r.votes([self.vote("sam", "upload retry", "maya", None)])
        after = self.r.weigh("maya", ["upload", "retry"])
        self.assertLess(after["score"], before["score"])
        self.assertFalse(after["vouched"])

    def test_people_who_disagree_cancel_out(self):
        self.r.votes([self.vote("sam", "upload retry", "maya", "maya"), self.vote("kim", "upload retry", "maya", None)])
        self.assertAlmostEqual(self.r.voted("maya", ["upload", "retry"])[0], 0.0)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.a = Accounts(":memory:")
        self.addCleanup(self.a.close)
        self.ids = [self.a.sign_in("google", f"g{n}", f"P{n}", f"p{n}@x.test")["id"] for n in range(4)]
        self.team = self.a.create_team(self.ids[0], "T")["id"]
        for i in self.ids[1:3]:
            self.a.add_member(self.team, i)

    def test_saying_it_again_replaces_it(self):
        maya, sam, lee, _ = self.ids
        self.a.vote(self.team, maya, ["retry", "upload"], sam, sam)
        self.a.vote(self.team, maya, ["upload", "retry"], sam, lee)
        self.assertEqual(self.a.votes(self.team), [{"voter": maya, "topic": ["retry", "upload"], "named": sam, "right": lee}])
        self.assertEqual(self.a.right_so_far(self.team), {"votes": 1, "right": 0})
        self.a.unvote(self.team, maya, ["upload", "retry"])
        self.assertEqual(self.a.votes(self.team), [])

    def test_not_yourself_and_not_a_stranger(self):
        maya, sam, _, stranger = self.ids
        for named, right in ((sam, maya), (maya, None), (sam, stranger), (stranger, None)):
            with self.assertRaises(AccountError):
                self.a.vote(self.team, maya, ["x"], named, right)
        self.assertEqual(self.a.votes(self.team), [])

    def test_votes_by_and_about_someone_go_with_them(self):
        maya, sam, lee, _ = self.ids
        for go in (lambda: self.a.leave(self.team, lee), lambda: self.a.delete_user(lee)):
            self.a.vote(self.team, maya, ["a"], sam, sam)
            self.a.vote(self.team, maya, ["b"], sam, lee)
            self.a.vote(self.team, maya, ["c"], lee, None)
            self.a.vote(self.team, lee, ["d"], sam, sam)
            go()
            self.assertEqual([v["topic"] for v in self.a.votes(self.team)], [["a"]])
            if self.a.user(lee):
                self.a.add_member(self.team, lee)

    def test_deleted_with_the_team_and_after_a_year(self):
        maya, sam, *_ = self.ids
        self.a.vote(self.team, maya, ["a"], sam, sam)
        self.a.tidy()
        self.assertEqual(len(self.a.votes(self.team)), 1)
        import time
        self.assertEqual(self.a.tidy(time.time() + (KEEP_VOTES_DAYS + 1) * DAY)["votes"], 1)
        self.a.vote(self.team, maya, ["a"], sam, sam)
        self.a.delete_team(self.team, maya)
        self.assertEqual(self.a._all("SELECT * FROM votes"), [])

    def test_linking_two_accounts_moves_votes_and_drops_one_on_yourself(self):
        maya, sam, *_ = self.ids
        chat = self.a.sign_in("slack", "T1:U9", "Maya")["id"]
        self.a.add_member(self.team, chat)
        self.a.vote(self.team, chat, ["a"], sam, sam)
        self.a.vote(self.team, sam, ["b"], maya, chat)
        self.a.vote(self.team, maya, ["c"], chat, chat)
        self.a.link_slack(chat, maya)
        self.assertEqual({(v["voter"], *v["topic"], v["right"]) for v in self.a.votes(self.team)},
                         {(maya, "a", sam), (sam, "b", maya)})


class ApiTests(unittest.TestCase):
    ASK = "who knows the upload retry?"

    def setUp(self):
        self.accounts = Accounts(":memory:")
        self.clock = 1_798_000_000.0
        signin = SignIn("https://whoknows.test", b"s" * 32, env=ENV, fetch=FakeProviders())
        self.app = App(self.accounts, signin, "https://whoknows.test", source_for=lambda c: SHOP, now=lambda: self.clock)
        self.addCleanup(self.accounts.close)
        self.addCleanup(self.app.close)
        self.maya, self.sam = Browser(self.app), Browser(self.app)
        self.maya.sign_in("github")
        self.sam.sign_in("google")
        self.id = self.maya.go("POST", "/api/teams", {"name": "Shop"}).body["id"]
        self.team = f"/api/teams/{self.id}"
        self.sam.go("POST", "/api/join", {"code": self.maya.go("POST", f"{self.team}/invites").body["code"]})
        self.lee = self.accounts.sign_in("google", "g-lee", "Lee Park", "lee-park@example.com")["id"]
        self.accounts.add_member(self.id, self.lee)
        self.maya.go("POST", f"{self.team}/connections", {"repo": "acme/shop"})
        self.app.votes_from = self.clock

    def ask(self, who=None, question=ASK):
        return (who or self.sam).go("POST", f"{self.team}/ask", {"question": question}).body

    def say(self, ticket, said, right=None, who=None):
        return (who or self.sam).go("POST", f"{self.team}/votes", {"ticket": ticket, "said": said, "right": right})

    def test_nothing_is_asked_or_kept_before_the_day_in_the_notice(self):
        self.app.votes_from = self.clock + 1
        self.assertNotIn("vote", self.ask())

    def test_yes_keeps_the_topic_and_not_the_question(self):
        vote = self.ask()["vote"]
        self.assertEqual((vote["named"]["name"], [o["name"] for o in vote["others"]]), ("Maya Chen", ["Lee Park"]))
        self.assertEqual(self.say(vote["ticket"], "yes").status, 200)
        row = dict(self.accounts._one("SELECT * FROM votes"))
        self.assertEqual((row["topic"], row["named_id"] == row["right_id"]), ("retry upload", True))
        self.assertNotIn("who knows", str(row))

    def test_the_right_person_comes_first_next_time_and_the_answer_says_why(self):
        self.say(self.ask()["vote"]["ticket"], "no", self.lee)
        answer = self.ask()
        self.assertEqual(answer["who"][0]["person"], "Lee Park")
        self.assertEqual(answer["who"][0]["why"], "a teammate said they're the one to ask")
        self.assertNotIn("Sam", json.dumps(answer["who"]))

    def test_undo_takes_it_back(self):
        ticket = self.ask()["vote"]["ticket"]
        self.say(ticket, "no", self.lee)
        self.say(ticket, "undo")
        self.assertEqual(self.accounts.votes(self.id), [])
        self.assertEqual(self.ask()["who"][0]["person"], "Maya Chen")

    def test_only_the_person_who_asked_can_say_and_not_forever(self):
        ticket = self.ask()["vote"]["ticket"]
        self.assertEqual(self.say(ticket, "yes", who=self.maya).status, 400)
        self.assertEqual(self.say(ticket[:-2] + "xx", "yes").status, 400)
        self.assertEqual(self.say(self.app.links.make("r_1", "u_1"), "yes").status, 400)
        self.clock += (VOTE_DAYS + 1) * DAY
        self.assertEqual(self.say(ticket, "yes").status, 400)
        self.assertEqual(self.accounts.votes(self.id), [])

    def test_a_ticket_from_one_team_does_nothing_on_another_or_after_leaving(self):
        ticket = self.ask()["vote"]["ticket"]
        other = self.sam.go("POST", "/api/teams", {"name": "Sams"}).body["id"]
        self.assertEqual(self.sam.go("POST", f"/api/teams/{other}/votes", {"ticket": ticket, "said": "yes"}).status, 400)
        sam = self.sam.go("GET", "/api/me").body["user"]["id"]
        self.accounts.leave(self.id, sam)
        with self.assertRaises(AccountError):
            self.app.vote(sam, ticket, "yes")

    def test_nonsense_is_refused_and_keeps_nothing(self):
        ticket = self.ask()["vote"]["ticket"]
        maya = self.maya.go("GET", "/api/me").body["user"]["id"]
        sam = self.sam.go("GET", "/api/me").body["user"]["id"]
        for said, right in (("maybe", None), (None, None), ("no", "u_nobody"), ("no", maya), ("no", sam), ("no", [1]), ([], None)):
            with self.subTest(said=said, right=right):
                self.assertEqual(self.say(ticket, said, right).status, 400)
        for bad in (None, 5, [], {}, "", "x.y", "é.é"):
            with self.subTest(ticket=bad):
                self.assertEqual(self.say(bad, "yes").status, 400)
        self.assertEqual(self.accounts.votes(self.id), [])

    def test_a_key_or_a_number_in_a_question_is_never_kept(self):
        self.assertNotIn("vote", self.ask(question="who knows why AKIAIOSFODNN7EXAMPLE fails the upload retry?"))
        self.say(self.ask(question="who knows upload retry 4111111111111111?")["vote"]["ticket"], "yes")
        self.assertNotIn("4111", str(self.accounts._all("SELECT * FROM votes")))

    def test_the_team_sees_how_often_not_who_and_not_too_soon(self):
        for n in range(FEWEST_VOTES):
            self.assertNotIn("right_so_far", self.maya.go("GET", self.team).body)
            self.accounts.vote(self.id, self.lee, [f"t{n}"],
                               self.maya_id(), self.maya_id() if n else None)
        body = self.maya.go("GET", self.team).body
        self.assertEqual(body["right_so_far"], {"votes": FEWEST_VOTES, "right": FEWEST_VOTES - 1})

    def maya_id(self):
        return self.maya.go("GET", "/api/me").body["user"]["id"]

    def test_the_two_notices_come_one_at_a_time(self):
        first = self.maya.go("GET", "/api/me").body["notice"]
        after = self.maya.go("POST", "/api/me/notice", {"id": first["id"]}).body["notice"]
        self.assertIn("Was this the right person?", after["text"])
        self.maya.go("POST", "/api/me/notice", {"id": first["id"]})  # pressed twice: the second isn't marked unseen
        self.assertEqual(self.maya.go("GET", "/api/me").body["notice"]["id"], after["id"])
        self.assertNotIn("notice", self.maya.go("POST", "/api/me/notice", {"id": after["id"]}).body)


class SlackVoteTests(SlackTests):
    def button(self, action):
        return next(e["value"] for m in reversed(self.slack.responses) for b in m.get("blocks", []) if b["type"] == "actions"
                    for e in b["elements"] if e["action_id"] == action)

    def setUp(self):
        super().setUp()
        self.app.votes_from = 0
        self.install()
        self.command("U1", "connect acme/shop")
        self.command("U2", "who knows the upload retry?")
        self.team_id = self.accounts.slack_workspace("T1")["team_id"]

    def test_yes_under_an_answer(self):
        ticket = self.button("vote_yes")
        self.assertLess(len(ticket), 1900)  # Slack's limit for a button is 2000
        self.press("U2", "vote_yes", ticket)
        self.assertEqual(self.accounts.right_so_far(self.team_id), {"votes": 1, "right": 1})
        self.assertIn("Thanks", self.slack.responses[-1]["text"])
        self.assertFalse(self.slack.responses[-1]["replace_original"])  # the answer stays

    def test_no_counts_and_then_asks_who(self):
        third = self.accounts.sign_in("google", "g3", "Lee Park", "l@x.test")["id"]
        self.accounts.add_member(self.team_id, third)
        self.press("U2", "vote_no", self.button("vote_no"))
        self.assertEqual(self.accounts.votes(self.team_id)[0]["right"], None)
        self.press("U2", "vote_pick_0", self.button("vote_pick_0"))
        self.assertEqual(self.accounts.votes(self.team_id)[0]["right"], third)

    def test_somebody_elses_button_does_nothing(self):
        self.press("U1", "vote_yes", self.button("vote_yes"))
        self.assertEqual(self.accounts.votes(self.team_id), [])


class TeamsVoteTests(TeamsTests):
    def setUp(self):
        super().setUp()
        self.app.votes_from = 0
        self.ready()

    def test_yes_and_no_from_the_card(self):
        self.say("29:sam", "who knows the upload retry?", conv="a:dm-29:sam")
        card = next(a["attachments"][0]["content"] for _, a in reversed(self.ms.sent) if a.get("attachments"))
        actions = next(b["actions"] for b in card["body"] if b["type"] == "ActionSet" and len(b["actions"]) == 2)
        press = lambda data: self.send(activity("29:sam", conv="a:dm-29:sam", value=data))
        press(actions[0]["data"])
        team = self.accounts.teams_of(self.sam_id())[0]["id"]
        self.assertEqual(self.accounts.right_so_far(team), {"votes": 1, "right": 1})
        self.assertIn("Thanks", text_of(self.ms.sent[-1][1]))
        press({**actions[1]["card"]["actions"][0]["data"], "right": ""})
        self.assertEqual(self.accounts.right_so_far(team), {"votes": 1, "right": 0})

    def sam_id(self):
        return self.accounts._one("SELECT id FROM users WHERE name LIKE 'Sam%'")["id"]


# Only what's new here: the classes these grow from run in their own files.
for cls in (SlackVoteTests, TeamsVoteTests):
    for name in dir(cls):
        if name.startswith("test_") and name not in vars(cls):
            setattr(cls, name, None)
del SlackTests, TeamsTests


if __name__ == "__main__":
    unittest.main()
