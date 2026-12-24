"""Who most likely knows, and how sure that is.

Counting shared words named the busiest file's author, not the person who knows:
on real repos it was right less often than always naming whoever commits most.
This asks a better question instead: given what each person has worked on, how
likely is it that these are their words?

Each person has a bag of words: what their commits say, the paths of the files
they changed (less for each the more a commit has, so touching 40 files at once
doesn't make anyone an expert in 40 things), the text of files they mostly wrote (a
little), and their own notes (a lot). A person's score is

    how active they've been lately  +  0.6 x how well the question fits their words

both as logarithms. "Lately" halves every 60 days. What someone worked on fades
much more slowly, by half in a year, so whoever built a thing is still found. A
word nobody's history has yet is judged by how common it is on the whole team,
which keeps one odd match from beating a year of work (Dirichlet smoothing).

When people say whether an answer was right, that counts too, on questions about nearly the same thing: a lot when
the words are the same, little when only some are. Each person counts once, however often they say it.

The scores say how sure to be, and it holds up: when the best person's share is
80 to 90%, they're the right one about 86% of the time. So an answer is one of:

    knows     one person stands out, and has done something that matches the question
    likely    probably one of these
    guess     nobody has done anything that matches well; these are the closest
    nobody    not even a word in common

The numbers were chosen on 7 real repos and checked on 8 others that played no
part in choosing them: tools/eval_routing.py, and docs/routing.md for the results.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

from . import search

ACTIVE_HALF = 60 * 86400    # how fast being active stops counting
KNOWS_HALF = 365 * 86400    # how fast having worked on something does
FIT = 0.6                   # how much the words count, next to how active someone is
BODY, TEXT, NOTE, OWNS = 0.5, 0.1, 3.0, 2.0  # next to a commit's title and its files' paths, which count 1
SAYS = 2.0                  # added when someone's own notes cover the whole question: they said to ask them

VOTE, ALIKE = 4.0, 0.2      # what teammates' "was this the right person?" adds at most, and how alike the topics must be

SURE, SURE_COVER = 0.6, 0.5  # "knows": this share of the odds, and this much of the question matched
GUESS_COVER = ((2, 0.5), (4, 0.45), (7, 0.3), (99, 0.22))  # up to this many words: below this much, nobody clearly
#                              knows. One commit rarely has every word of a long question, so long ones ask for less.
ENOUGH, FEWEST, MOST = 0.7, 0.1, 3  # name people until they hold this much of the odds; nobody with less than FEWEST

_PR = re.compile(r"\(?#\d+\)?")
# How a question starts and ends, which says nothing about what it's about: "who should review a change to ...".
_ASKING = re.compile(r"""^\W*(?:(?:hey|hi|hello|please|so|ok)\W+)*
    (?:who|whos|whom|whose|where|wheres|how|what|whats|why|when|which|anyone|anybody|does|is|can|could|ask)\b
    (?:\W+(?:s|re|should|can|could|would|might|do|does|did|is|are|was|were|has|have|had|i|we|you|me|my|our|else|here|there|to|the|a|an|any|
    anyone|anybody|someone|who|best|person|people|team|know|knows|about|ask|asked|help|helps|talk|with|for|in|of|on|charge|responsible|
    review|reviews|reviewed|handle|handles|handled|own|owns|owned|maintain|maintains|maintained|built|create|creates|
    created|make|makes|made|write|writes|wrote|written|set|sets|up|run|runs|explain|explains|understand|understands|work|works|worked|
    working|change|changes|changed|touch|touched|fix|fixes|fixed|expert|contact|most)\b)*""", re.I | re.X)
_ENDING = re.compile(r"(?:\W+(?:is|are|it|that|this|handled|defined|live|lives|happen|happens|work|works|kept|here|please|thanks))*\W*$", re.I)
_CAMEL = re.compile(r"([a-z0-9])([A-Z])")


def words(text: str) -> set[str]:
    """The words in a commit title, a path or a question, with camelCase taken apart."""
    return search.terms(_CAMEL.sub(r"\1 \2", _PR.sub(" ", text)))


class Ranking:
    """What everyone's words are. One for a team, shared by its agents, which each only ever score themselves."""

    def __init__(self, now: float, skip=()):
        self.now, self.skip = now, frozenset(skip)
        self._bag: dict[str, Counter] = defaultdict(Counter)   # person -> word -> how much
        self._total: dict[str, float] = defaultdict(float)
        self._active: dict[str, float] = defaultdict(float)
        self._did: dict[str, list] = defaultdict(list)         # person -> the words of each thing they did
        self._note: dict[str, tuple] = {}                      # person -> (the note, its words)
        self._votes: list[dict] = []                           # who teammates said was right, and about what
        self._near: dict[frozenset, list] = {}                 # the last question's words -> the votes near them
        self._all: Counter = Counter()
        self._sum = 0.0
        self._seen: Counter = Counter()                        # word -> how many things it's in
        self._things = 0

    def person(self, pid: str) -> None:
        """Someone on the team, whether or not they've done anything yet."""
        self._active[pid] += 0.0

    def _add(self, pid: str, weights: dict, did: bool = True) -> None:
        bag, total = self._bag[pid], 0.0
        for w, x in weights.items():
            bag[w] += x
            self._all[w] += x
            total += x
        self._total[pid] += total
        self._sum += total
        if did:
            self._did[pid].append(frozenset(weights))
            self._seen.update(weights.keys())
            self._things += 1

    def commit(self, pid: str, c: dict) -> None:
        age = max(0.0, self.now - c["at"])  # a clock set wrong can put a commit in the future
        self._active[pid] += 0.5 ** (age / ACTIVE_HALF)
        fade = 0.5 ** (age / KNOWS_HALF)
        title, files = words(c["subject"]), c["files"][:40]
        weights = Counter(dict.fromkeys(title, fade))
        for w in words(c["body"][:600]) - title:
            weights[w] += fade * BODY
        for f in files:
            name = words(f.rpartition("/")[2])  # gate.py is about the gate more than whoknows/ is
            for w in words(f):
                weights[w] += fade * (2 if w in name else 1) / math.sqrt(len(files))
        self._add(pid, weights)

    def text(self, pid: str, terms, share: float) -> None:
        """A file this person made this share of the changes to, by the words in it."""
        self._add(pid, dict.fromkeys(terms, TEXT * share), did=False)

    def owns(self, pid: str, pattern: str) -> None:
        self._add(pid, dict.fromkeys(words(pattern), OWNS))

    def note(self, pid: str, text: str) -> None:
        """Someone's own notes, as they are now. Replaces the last ones."""
        old = self._note.get(pid, ("", frozenset()))
        if old[0] == text:
            return
        self._note[pid] = (text, frozenset(words(text)))

    def votes(self, votes: list[dict]) -> None:
        """What teammates said about earlier answers, as they are now (accounts.votes), newest first."""
        self._votes = [{**v, "topic": frozenset(v["topic"])} for v in votes]
        self._near = {}

    def _closest(self, asked: frozenset) -> list[tuple]:
        """Each voter's vote nearest to these words, and how alike it is. Worked out once for all their agents."""
        if asked not in self._near:
            closest: dict[str, tuple] = {}
            for v in self._votes:
                shared = asked & v["topic"]
                if shared:
                    alike = sum(map(self.rarity, sorted(shared))) / sum(map(self.rarity, sorted(asked | v["topic"])))
                    if alike >= ALIKE and alike > closest.get(v["voter"], (0.0,))[0]:
                        closest[v["voter"]] = (alike, v)
            self._near = {asked: list(closest.values())}
        return self._near[asked]

    def voted(self, pid: str, want: list[str]) -> tuple[float, float]:
        """What votes on topics like this say about one person: from -1 (not them) to 1 (them), and how alike the
        closest topic someone named them for is. Each voter counts once, by their closest vote, so nobody can steer
        an answer by voting on many versions of the same question."""
        total = best = 0.0
        for alike, v in self._closest(frozenset(want)):
            if v["right"] == pid:
                total, best = total + alike * alike, max(best, alike)
            elif v["named"] == pid:
                total -= alike * alike
        return total / (0.5 + abs(total)) if total else 0.0, best

    # ---------------------------------------------------------------- asking

    def about(self, question: str) -> list[str]:
        """The question's words worth matching. One the team has never used gives way to words for the same thing
        ("login" to "auth"), and stays, unmatched, when there are none."""
        out = {}
        subject = _ENDING.sub("", _ASKING.sub(" ", question))
        for w in sorted((words(subject) - self.skip) or (words(question) - self.skip)):
            known = self._known(w)
            others = [] if known else [r for r in sorted(search.RELATED.get(w, ())) if self._known(r) and r not in self.skip]
            for x in others or [w]:
                out[x] = None
        return list(out)

    def _known(self, w: str) -> bool:
        return self._all.get(w, 0) > 0 or any(w in terms for _, terms in self._note.values())

    def rarity(self, w: str) -> float:
        """How much a word says: a lot when few commits have it."""
        return math.log((1 + self._things) / (1 + self._seen.get(w, 0))) + 0.1

    def weigh(self, pid: str, want: list[str], votes: bool = True) -> dict:
        """One person's own score for these words, and how much of the question one thing they did covers (0 to 1).
        `found` says whether they have any of the words at all, `vouched` whether a teammate said they're who to ask."""
        noted = self._note.get(pid, ("", frozenset()))[1]
        people = max(1, len(self._active))
        extra = NOTE * sum(len(terms) for _, terms in self._note.values())
        everyone = self._sum + extra or 1.0
        smooth = everyone / people
        bag, total = self._bag.get(pid, {}), self._total.get(pid, 0.0) + NOTE * len(noted)
        active = sum(self._active.values()) or 1.0
        score, found = math.log(self._active.get(pid, 0.0) / active + 0.01), False
        for w in want:
            usual = self._all.get(w, 0.0) + NOTE * sum(w in terms for _, terms in self._note.values())
            if usual <= 0:
                continue
            mine = bag.get(w, 0.0) + (NOTE if w in noted else 0.0)
            found = found or mine > 0
            score += FIT * math.log((mine + smooth * usual / everyone) / (total + smooth))
        worth = {w: self.rarity(w) for w in want}
        noted_part = sum(x for w, x in worth.items() if w in noted) / (sum(worth.values()) or 1.0)
        score += SAYS * noted_part
        most = max((sum(x for w, x in worth.items() if w in did) for did in (*self._did.get(pid, ()), noted)), default=0.0)
        said, alike = self.voted(pid, want) if votes and self._votes else (0.0, 0.0)
        return {"score": score + VOTE * said, "cover": max(most / (sum(worth.values()) or 1.0), alike if said > 0 else 0.0),
                "found": found or said > 0, "vouched": said > 0}


def decide(replies: dict[str, dict], mine: dict | None = None, size: int = 1) -> tuple[str, list[str]]:
    """How sure to be and who to name, best first, from everyone's own {"score", "cover"} for a question of `size`
    words. `mine` is the asker's: they aren't named, but if they know it best, nobody else is a sure thing."""
    if not replies:
        return "nobody", []
    order = sorted(replies, key=lambda p: (-replies[p]["score"], p))
    top = replies[order[0]]["score"]
    everyone = [r["score"] for r in replies.values()] + ([mine["score"]] if mine and mine["found"] else [])
    share = {p: math.exp(replies[p]["score"] - top) / sum(math.exp(s - top) for s in everyone) for p in order}
    if max(r["cover"] for r in replies.values()) < next((bar for upto, bar in GUESS_COVER if size <= upto), 0.22):
        return "guess", order[:1] if share[order[0]] >= SURE else order[:2]
    named, sofar = [], 0.0
    for p in order[:MOST]:
        if named and (sofar >= ENOUGH or share[p] < FEWEST):
            break
        named.append(p)
        sofar += share[p]
    first = order[0]
    sure = share[first] >= SURE and replies[first]["cover"] >= SURE_COVER
    return ("knows" if sure else "likely"), named


def yours(replies: dict[str, dict], mine: dict | None) -> bool:
    """Whether the asker is the one who knows this best."""
    if not mine or not mine["found"] or mine["cover"] < SURE_COVER:
        return False
    return 1 / (1 + sum(math.exp(r["score"] - mine["score"]) for r in replies.values())) >= 0.5


def headline(sure: str, names: list[str], you: bool = False) -> str:
    """The answer in a few words, the same in every client."""
    said = ""
    if sure == "nobody" or not names:
        said = "Nobody's agent knows of anyone working on that yet."
    elif sure == "knows":
        said = f"{names[0]} knows this."
    elif sure == "guess":
        said = f"Nobody clearly knows this. Closest: {' and '.join(names)}."
    else:
        first, rest = names[0], names[1:]
        said = f"Probably {first}{', or ' + ' or '.join(rest) if rest else ''}."
    return said + (" You've done the most on this yourself." if you else "")
