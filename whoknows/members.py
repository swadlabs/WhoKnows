"""A real team: one agent for each person who signed up, and nobody else.

The demo has a made-up team, and repo.py gives an agent to every recent
contributor to a repo. Here the team is whoever joined it. Each member's agent
knows their own commits to the repos the team connected (found by their GitHub
login, or by an email address their sign-in provider verified) and the
CODEOWNERS lines that name them. Contributors who never signed up get no agent,
and nothing they wrote is used.

    team = MemberTeam(members, [GitHub("acme/shop")])
    team.ask(member_id, "who knows the upload retry?")

Members are {"id", "name", "logins", "emails"}, from accounts.Accounts.

Each member decides whether their agent quotes their commit messages on its
own ("share", the default) or asks them first ("ask"), and can always allow
particular teammates. Rules come in with every ask, as {owner: {"*": default,
teammate: "share"}}, so changing them never means fetching the repos again.
When an ask-first owner's agent would have quoted something, ask() returns it
under "held", for the API to put in front of the owner and keep from the asker.

Members can also write notes for their own agent ("I own billing; ask me about
refunds"). Notes come in with every ask too, as {member: text}. The agent finds
its person by them as it does by their commits, and quotes them under the same
rules, since they live beside the commit notes in notes/.
"""

from __future__ import annotations

import dataclasses
import tempfile
import threading
import time
from pathlib import Path

from . import search
from .cards import Card
from .gate import looks_secret
from .network import Network
from .policy import ASK, Policy
from .repo import RepoAgent, RepoClaim, _notes_text, ask_from, build_team, write_files
from .workspace import Workspace


SHARE = "share"
NOTES = "notes/*"
FILES = "files/*"  # the repo files a member made most of the changes to
MINE = "notes/mine.md"  # what the member wrote for their own agent


def _rules_for(rule: dict) -> dict:
    """A member's sharing choice as the engine's file rules: their notes and files are shared, or asked about first."""
    return {"ask": [NOTES, FILES]} if rule.get("*") == ASK else {"auto": [NOTES, FILES]}


def owner_of(person: dict, members: list[dict]) -> dict | None:
    """The member a repo contributor is, if any: by a verified email address, or by GitHub login."""
    emails = {e.lower() for e in person.get("emails", [])}
    logins = {e.split("@")[0] for e in emails if e.endswith("@github.com")}  # GitHub's API gives login@github.com
    logins |= {e.split("@")[0].split("+")[-1] for e in emails if e.endswith("@users.noreply.github.com")}
    for m in members:
        if emails & {e.lower() for e in m.get("emails", ())} or logins & {x.lower() for x in m.get("logins", ())}:
            return m
    return None


class MemberTeam:
    def __init__(self, members: list[dict], sources: list, days: int = 365, now: float | None = None, workdir=None,
                 files: bool = True):
        self.members = members
        self._lock = threading.Lock()  # the network isn't safe to use from two requests at once
        infos = [build_team(source, days, top=500, now=now, read_files=files) for source in sources]
        several = len(infos) > 1  # then a part is named with its repo, so two repos' README.md stay apart
        cards = {m["id"]: Card(m["id"]) for m in members}
        notes = {m["id"]: [] for m in members}
        texts = {m["id"]: {} for m in members}
        parts, part_terms, common = [], {}, set()
        for info in infos:
            repo = info["repo"]

            def named(path, repo=repo):
                return f"{repo}/{path}" if several else path

            parts += [{**p, "id": named(p["id"]), "name": named(p["name"]), "paths": [named(x) for x in p["paths"]]}
                      for p in info["parts"]]
            part_terms.update({named(f): terms for f, terms in info["part_terms"].items()})
            common |= set(info["common"])
            for person in info["people"]:
                member = owner_of(person, members)
                if member is None:
                    continue  # never signed up: no agent, and their history stays out
                cards[member["id"]].claims += [dataclasses.replace(c, part=named(c.part))
                                               for c in info["cards"][person["id"]].claims]
                notes[member["id"]] += info["notes"][person["id"]]
                texts[member["id"]].update({named(f): t for f, t in info["texts"][person["id"]].items()})
        self.sources = [info["repo"] for info in infos]
        self.commits = {m["id"]: len(notes[m["id"]]) for m in members}

        self._tmp = tempfile.TemporaryDirectory() if workdir is None else None
        root = Path(workdir or self._tmp.name)
        people = [{"id": m["id"], "name": m["name"], "role": "", "sleep": [], "policy": _rules_for({})}
                  for m in members]
        team = {"project": {"name": ", ".join(self.sources) or "team"}, "people": people, "parts": parts}
        self.net = Network(team)
        self.net.part_terms = part_terms
        self.net.common_words = frozenset(common)
        for person in people:
            ws_root = root / person["id"]
            (ws_root / "notes").mkdir(parents=True, exist_ok=True)
            (ws_root / "notes" / "commits.md").write_text(
                _notes_text(notes[person["id"]]), encoding="utf-8")
            write_files(Workspace(ws_root), texts[person["id"]])
            self.net.add(RepoAgent(person, Workspace(ws_root), Policy.from_dict(person["policy"]),
                                   cards[person["id"]], team, None))
        self.net.start(0)

    def ask(self, member_id: str, question: str, show: int = 5, quote_from: int = 3, rules: dict | None = None,
            notes: dict | None = None) -> dict:
        """A member's own agent asks everyone else's, with everyone's notes and sharing rules as they are now."""
        agent = self.net.agents.get(member_id)
        if agent is None:
            raise KeyError(member_id)
        with self._lock:
            self._notes(notes or {})
            self._apply(rules or {})
            result = ask_from(self.net, agent, question, show, quote_from)
            result["held"] = self._held(member_id, question, agent.last_hits[:quote_from])
        return result

    def _notes(self, notes: dict) -> None:
        """Put each member's own notes in their agent's workspace, and make them something it can be found by."""
        for pid, other in self.net.agents.items():
            text = (notes.get(pid) or "").strip()
            other.card.claims = [c for c in other.card.claims if c.part != MINE]
            path = other.ws.resolve(MINE)
            if not text:
                path.unlink(missing_ok=True)
                continue
            if not other.ws.exists(MINE) or other.ws.read(MINE) != text + "\n":
                other.ws.write(MINE, text + "\n")
            first = text.splitlines()[0][:120]
            other.card.claims.append(RepoClaim(MINE, "claims", f"wrote in their notes: {first}", time.time(),
                                               frozenset(search.terms(text)), bare="wrote about this in their own notes"))

    def _apply(self, rules: dict) -> None:
        for pid, other in self.net.agents.items():
            rule = rules.get(pid, {})
            other.policy = other.gate.policy = Policy.from_dict(_rules_for(rule))
            other.gate.approved = {}
            for viewer, choice in rule.items():
                if viewer != "*" and choice == SHARE:  # always allowed: as if they'd said yes to every note
                    for path in other.ws.files():
                        other.gate.approve(path, viewer)

    def _held(self, asker: str, question: str, people: list) -> list[dict]:
        """What each ask-first person's agent would have quoted to the asker, had their rules let it."""
        held = []
        for pid in people:
            owner = self.net.agents[pid]
            files = {p: owner.ws.read(p) for p in owner.ws.files()
                     if owner.gate.tier(p) == ASK and not owner.gate.allowed(p, asker)}
            files = {p: text for p, text in files.items() if not looks_secret(text)}  # a key never waits for a yes
            if not files:
                continue
            words = owner.search_words(question)
            best = search.answers(words, files, 1 if len(search.terms(words)) <= 2 else 2)[:1]
            held += [{"owner": pid, "person": owner.person["name"], "path": a["path"],
                      "text": " ".join(a["text"].split())} for a in best]
        return held

    def close(self) -> None:
        if self._tmp:
            self._tmp.cleanup()
