"""WhoKnows on a real git repository.

Every recent contributor gets an agent that knows only their own commits, plus
any CODEOWNERS lines that name them, plus the text of the files they changed
most (each file goes to one person: whoever made most of its changes). Ask who
knows something and every agent checks its own person's history and files; the
ones who know answer with one line of why. The agents of the people who know
then quote their own commit messages or the passage of their file that answers
it, naming where it came from. Nobody is notified.

    python3 -m whoknows.repo PATH "who knows the session cookies?"
    python3 -m whoknows.repo PATH                  # type questions; an empty line quits
    python3 -m whoknows.repo PATH --json "..."     # the same, as JSON
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from pathlib import Path

from . import ranking, search
from .agent import PersonalAgent
from .cards import RANK, Card, Claim, when_words
from .network import Network
from .policy import ASK, Policy
from .sources import NOREPLY, LocalGit, SourceError, open_source
from .workspace import Workspace

# Words that say nothing about which part of a codebase a question is about.
_GENERIC = set("""
code file files function functions method methods class logic module modules part parts thing things stuff piece
bug bugs fix fixes fixed issue issues problem change changes changed update updates updated add added remove
removed delete deleted use used using make made new old test tests src lib main index init readme work works
right wrong break broke broken thing write wrote written why who what know knows knew someone anyone person
""".split())
GENERIC = _GENERIC | {search.stem(w) for w in _GENERIC}
SKIP = re.compile(r"(?i)(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|cargo\.lock|go\.sum)$"
                  r"|\.(png|jpe?g|gif|svg|ico|webp|zip|gz|woff2?|ttf|min\.js|map|lock)$")
VOUCHED = "a teammate said they're the one to ask"
BESIDES = re.compile(r"(?i)(^|/)(tests?|docs?|__tests__|\.github)/|\.(md|rst|txt|lock)$|(^|/)test_|[._]test\.")
BOT = re.compile(r"(?i)\[bot\]|dependabot|github-actions|pre-commit-ci|renovate|^noreply@github\.com$")
CODEOWNERS = ("CODEOWNERS", ".github/CODEOWNERS", "docs/CODEOWNERS")
TRAILER = re.compile(r"(?im)^\s*(co-authored-by|signed-off-by|reviewed-by|acked-by|reported-by|tested-by):.*$")
EMAIL = re.compile(r"<?[\w.+-]+@[\w-]+(\.[\w-]+)+>?")


@dataclass
class RepoClaim(Claim):
    """A claim from one commit, with the words it is about: the file's path and what the commit said."""
    terms: frozenset = frozenset()
    bare: str = ""  # the same line without the commit's own words, for someone who may not read them yet
    from_file: bool = False  # found by the words in a file they made most of the changes to, not by a commit


def path_words(path: str) -> set[str]:
    """Words in a file path: directories and the file name, in snake_case and camelCase pieces. Not the extension."""
    stem = re.sub(r"\.[A-Za-z0-9]+$", "", path)
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", stem)
    return search.terms(re.sub(r"[/_.\-]+", " ", spaced)) - GENERIC


# ------------------------------------------------------------------ history

def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def read_history(repo: Path, days: int = 1825, max_commits: int = 4000, head: str = "HEAD") -> list[dict]:
    """Recent non-merge commits: who (after .mailmap), when, what they said, and which files.
    Only whole-file renames count as renames: spotting edited ones needs file contents, which a clone made
    without them (clones.py) would fetch one by one."""
    recent = [int(t) for t in git(repo, "log", "-n500", "--format=%ct", head).split()]
    if not recent:
        return []
    since = datetime.fromtimestamp(max(recent) - days * 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = git(repo, "log", "--no-merges", f"--since={since}", f"-n{max_commits}", "--name-only", "-M100%",
              "--format=%x1e%H%x1f%aN%x1f%aE%x1f%at%x1f%s%x1f%b%x1d", head)
    edge = _shallow_edge(repo)
    commits = []
    for chunk in out.split("\x1e"):
        if "\x1d" not in chunk:
            continue
        head, names = chunk.split("\x1d", 1)
        sha, name, email, at, subject, body = head.split("\x1f", 5)
        if sha in edge:
            continue
        files = [f for f in names.split("\n") if f.strip() and not SKIP.search(f)]
        body = EMAIL.sub("", TRAILER.sub("", body)).strip()  # no co-author lines or addresses in quotes
        commits.append({"sha": sha[:7], "id": sha, "name": name.strip(), "email": email.strip().lower(), "at": int(at),
                        "subject": EMAIL.sub("", subject).strip(), "body": body, "files": files})
    return commits


def _shallow_edge(repo: Path) -> set[str]:
    """The oldest commits of a shallow clone. git shows each one as if it had written every file in the repo."""
    where = Path(repo) / git(repo, "rev-parse", "--git-path", "shallow").strip()
    return set(where.read_text().split()) if where.is_file() else set()


def codeowner_rules(text: str) -> list[tuple[str, str]]:
    """A CODEOWNERS file as (pattern, owner) pairs."""
    rules = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            pattern, *owners = line.split()
            rules += [(pattern, owner) for owner in owners]
    return rules


def read_codeowners(repo: Path) -> list[tuple[str, str]]:
    return [rule for rel in CODEOWNERS if (repo / rel).is_file()
            for rule in codeowner_rules((repo / rel).read_text(encoding="utf-8", errors="replace"))]


def owns(pattern: str, path: str) -> bool:
    """A small subset of CODEOWNERS matching: directories, globs, anchored and unanchored patterns."""
    anchored, p = pattern.startswith("/"), pattern.strip("/")
    if not p or p in ("*", "**"):
        return True
    candidates = [path] if anchored else [path] + [path.split("/", i)[-1] for i in range(1, path.count("/") + 1)]
    for c in candidates:
        if fnmatchcase(c, p) or c.startswith(p + "/") or fnmatchcase(c, p + "/*") or fnmatchcase(c, p.rstrip("*") + "*"):
            return True
    return False


# --------------------------------------------------------------- the team

def _slug(name: str, taken: set) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "someone"
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    taken.add(slug)
    return slug


def by_people(commits: list[dict]) -> list[dict]:
    """The commits that people made: not a bot's."""
    return [c for c in commits if not BOT.search(c["name"]) and not BOT.search(c["email"])]


def newest_files(commits: list[dict]) -> list[str]:
    """Every file people changed, the most recently changed first: the order files are read in."""
    touched: dict[str, float] = {}
    for c in by_people(commits):
        for f in c["files"]:
            touched[f] = max(touched.get(f, 0), c["at"])
    return sorted(sorted(touched), key=lambda f: -touched[f])


def who_wrote(commits: list[dict]) -> dict[str, str]:
    """{email: one key per person}. A GitHub login decides, when it's known: two names or addresses with one login
    are one person, and two people who share a name but not a login stay two. Otherwise, one person per name."""
    name_of, login_of, logins_named = {}, {}, defaultdict(set)
    for c in commits:
        name = name_of.setdefault(c["email"], " ".join(c["name"].lower().split()))
        private = NOREPLY.search(c["email"])
        login = (c.get("login") or (private.group(1) if private else "")).lower()
        if login:
            login_of[c["email"]] = login
            logins_named[name].add(login)
    keys = {}
    for email, name in name_of.items():
        login = login_of.get(email) or (next(iter(logins_named[name])) if len(logins_named[name]) == 1 else "")
        keys[email] = f"@{login}" if login else name
    return keys


def build_team(repo, days: int = 1825, top: int = 60, now: float | None = None, read_files: bool = True) -> dict:
    """People, parts and cards for a real repo, from its own history. `repo` is a path to a checkout or a
    source from sources.py (a GitHub repo, say). With read_files off, only the history: no file text."""
    source = repo if hasattr(repo, "commits") else LocalGit(repo)
    now = time.time() if now is None else now
    commits = by_people(source.commits(days))
    key_of = who_wrote(commits)
    counts = Counter(key_of[c["email"]] for c in commits)
    keep = {k for k, _ in counts.most_common(top)}
    names, emails, taken = {}, defaultdict(set), set()
    for c in commits:
        k = key_of[c["email"]]
        if k in keep:
            names.setdefault(k, c["name"])
            emails[k].add(c["email"])
            if c.get("login"):  # from GitHub: the login CODEOWNERS uses, even behind a private address
                emails[k].add(f"{c['login']}@github.com")
    order = sorted(keep, key=lambda k: (-counts[k], k))  # most active first; ties by name, so runs repeat
    pid = {k: _slug(names[k], taken) for k in order}

    # Parts are files with recent history. A person knows a file through their own commits to it, and each
    # claim is about the file's path words plus what that one commit said. Nobody borrows anyone else's words.
    files = sorted({f for c in commits for f in c["files"]})
    # A word in most paths (the package's own name, like "flask" in src/flask/) says nothing about any one part.
    df = Counter(w for f in files for w in path_words(f))
    common = {w for w, n in df.items() if len(files) >= 10 and n > 0.4 * len(files)} | path_words(source.name)
    part_terms = {f: frozenset(path_words(f) - common) for f in files}
    parts = [{"id": f, "name": f, "owner": None, "paths": [f], "keywords": []} for f in files]

    now_dt = datetime.fromtimestamp(now, timezone.utc).astimezone()
    times = Counter((key_of[c["email"]], f) for c in commits for f in c["files"])
    cards = {pid[k]: Card(pid[k]) for k in order}
    for c in commits:
        k = key_of[c["email"]]
        if k not in keep:
            continue
        said = frozenset(ranking.words(c["subject"] + " " + c["body"][:600]) - GENERIC - common)
        for f in c["files"]:
            more = times[(k, f)] - 1
            tail = f" (one of {more + 1} changes they made to it)" if more else ""
            when = when_words(c["at"], now_dt)
            why = f"changed {f} {when}: {c['subject']}{tail}"
            cards[pid[k]].claims.append(RepoClaim(f, "touched", why, c["at"], part_terms[f] | said,
                                                  bare=f"changed {f} {when}{tail}"))

    # CODEOWNERS handles are GitHub logins; match them to people by address or name where we can.
    def person_for(handle: str):
        h = handle.lstrip("@").lower()
        if "/" in h:  # a GitHub team, not a person
            return None
        for k in order:
            local = {e.split("@")[0].split("+")[-1] for e in emails[k]}
            if h in emails[k] or h in local or h == "".join(names[k].lower().split()):
                return pid[k]
        return None

    owned = defaultdict(list)
    for pattern, handle in source.codeowners():
        who = person_for(handle)
        if who:
            owned[who].append(pattern)
            for f in part_terms:
                if owns(pattern, f):
                    cards[who].claims.append(RepoClaim(f, "owner", f"is a code owner of {f} (CODEOWNERS: {pattern})",
                                                       now, part_terms[f]))

    # Each file the history touches is read once (newest history first, within files.py's limits) and goes to
    # whoever made most of its changes; ties go to whoever changed it last. Its words become one more way to
    # find that person, and its text goes in their agent's workspace, to quote from under their own rules.
    latest = {}
    for c in commits:
        for f in c["files"]:
            pair = (key_of[c["email"]], f)
            latest[pair] = max(latest.get(pair, 0), c["at"])
    read = source.files(newest_files(commits)) if read_files and hasattr(source, "files") else {}
    texts, wrote = {pid[k]: {} for k in order}, {pid[k]: [] for k in order}
    changes = Counter(f for c in commits for f in c["files"])
    for f, text in read.items():
        best = max((k for k in order if times[(k, f)]), key=lambda k: (times[(k, f)], latest[(k, f)]), default=None)
        if best is None:
            continue
        texts[pid[best]][f] = text
        words = frozenset(search.terms(text) - GENERIC - common)
        wrote[pid[best]].append((words, times[(best, f)] / changes[f]))
        why = f"made most of the changes to {f}"
        cards[pid[best]].claims.append(RepoClaim(f, "touched", why, latest[(best, f)], part_terms[f] | words, bare=why,
                                                 from_file=True))

    people = [{"id": pid[k], "name": names[k], "role": f"{counts[k]} commits", "sleep": [],
               "policy": {"auto": ["notes/*", "files/*"]}, "emails": sorted(emails[k])} for k in order]
    notes = {pid[k]: [c for c in commits if key_of[c["email"]] == k] for k in order}
    return {"repo": source.name, "people": people, "parts": parts, "part_terms": part_terms, "common": common,
            "cards": cards, "owned": owned, "wrote": wrote,
            "notes": notes, "texts": texts, "commits": len(commits), "days": days}


def rank_with(infos: list[dict], who, now: float) -> ranking.Ranking:
    """What everyone's words are, across a team's repos (each one's build_team). `who(info, person)` is the id a
    contributor has on this team, or None for someone who isn't on it: none of their history counts."""
    r = ranking.Ranking(now, GENERIC.union(*(info["common"] for info in infos)))
    for info in infos:
        for person in info["people"]:
            pid = who(info, person)
            if pid is None:
                continue
            for c in info["notes"][person["id"]]:
                r.commit(pid, c)
            for terms, share in info["wrote"][person["id"]]:
                r.text(pid, terms, share)
            for pattern in info["owned"].get(person["id"], ()):
                r.owns(pid, pattern)
    return r


# ----------------------------------------------------------------- agents

class RepoAgent(PersonalAgent):
    """A contributor's agent. It matches questions against the words in its own person's history."""

    @property
    def first(self) -> str:
        return self.person["name"]

    def search_words(self, question: str) -> str:
        """What the question is about, without words like "code" or "fix" that every commit has."""
        skip = GENERIC | self.net.common_words
        words = re.findall(r"[A-Za-z0-9]+", question)
        return " ".join(w for w in words if w.lower() not in skip and search.stem(w.lower()) not in skip)

    def on_question(self, body, sender):
        # Search the commit messages for what the question is about, not for words like "code" or "fix".
        return super().on_question({**body, "question": self.search_words(body.get("question", ""))}, sender)

    def on_who_knows(self, body, sender):
        """How well the question fits what my person has worked on (ranking.py), and the one thing that shows it best."""
        rank = self.net.ranking
        want = rank.about(body.get("question", ""))
        weight = rank.weigh(self.id, want)
        if not weight["found"]:
            return {"answer": "no"}
        worth = {w: rank.rarity(w) for w in want}
        paths = self.net.part_terms
        best = None
        for claim in self.card.claims:
            shared = worth.keys() & claim.terms
            if shared:
                # A long file has most words in it somewhere, so having made most of a file's changes shows less
                # than a commit that says so. Then the file whose own name matches (sessions.py over CHANGES.rst),
                # then the thing itself over its tests and docs.
                key = (sum(worth[w] for w in shared) * (0.5 if claim.from_file else 1),
                       sum(worth[w] for w in shared & paths.get(claim.part, frozenset())),
                       not BESIDES.search(claim.part), RANK[claim.level], claim.when)
                if best is None or key > best[0]:
                    best = (key, claim)
        if not best:  # nothing of their own about it, but someone who asked before said they're the one to ask
            return {"answer": "claims", "why": VOUCHED, "score": weight["score"], "cover": weight["cover"]}
        claim = best[1]
        why = claim.why if self.open_to(sender) else (claim.bare or claim.why)
        if weight["vouched"]:
            why = f"{why}, and {VOUCHED}"
        return {"answer": claim.level, "part": claim.part, "why": why, "when": claim.when,
                "score": weight["score"], "cover": weight["cover"]}

    def open_to(self, sender: str) -> bool:
        """Whether my person's notes may be quoted to sender without asking them first."""
        return all(self.policy.tier(p) != ASK or self.gate.allowed(p, sender) for p in self.ws.files())


def _notes_text(commits: list) -> str:
    """A contributor's own commit messages, one paragraph each, newest first."""
    blocks = []
    for c in sorted(commits, key=lambda c: -c["at"]):
        day = datetime.fromtimestamp(c["at"], timezone.utc).strftime("%Y-%m-%d")
        body = "\n".join(line for line in c["body"].splitlines() if line.strip())
        blocks.append(f"{c['subject']} (commit {c['sha']}, {day})" + (f"\n{body}" if body else ""))
    return "\n\n".join(blocks) + "\n"


FILES = "files/"  # where a person's repo files sit in their agent's workspace


def write_files(ws, texts: dict) -> None:
    """Put a person's repo files in their agent's workspace, under files/, as the repo has them."""
    for path, text in texts.items():
        ws.write(FILES + path, text if text.endswith("\n") else text + "\n")


def source_of(path: str) -> str:
    """Where a quote came from, in words: the repo file it's from, or the person's commit messages or notes."""
    if path.startswith(FILES):
        return path[len(FILES):]
    return {"notes/commits.md": "their commit messages", "notes/mine.md": "their notes"}.get(path, path)


class RepoTeam:
    """A network of agents for one repo, plus an asker who isn't on the team."""

    def __init__(self, repo, days: int = 1825, top: int = 60, now: float | None = None, workdir=None):
        self.info = build_team(open_source(str(repo)) if isinstance(repo, (str, Path)) else repo, days, top, now)
        self._tmp = tempfile.TemporaryDirectory() if workdir is None else None
        root = Path(workdir or self._tmp.name)
        team = {"project": {"name": self.info["repo"]}, "people": self.info["people"], "parts": self.info["parts"]}
        self.net = Network(team)
        self.net.part_terms = self.info["part_terms"]
        self.net.common_words = frozenset(self.info["common"])
        self.net.ranking = rank_with([self.info], lambda info, person: person["id"], time.time() if now is None else now)
        for person in self.info["people"]:
            ws_root = root / person["id"]
            (ws_root / "notes").mkdir(parents=True, exist_ok=True)
            (ws_root / "notes" / "commits.md").write_text(_notes_text(self.info["notes"][person["id"]]), encoding="utf-8")
            write_files(Workspace(ws_root), self.info["texts"][person["id"]])
            self.net.add(RepoAgent(person, Workspace(ws_root), Policy.from_dict(person["policy"]),
                                   self.info["cards"][person["id"]], team, None))
        you = {"id": "you", "name": "You", "role": "asking", "sleep": []}
        (root / "you").mkdir(parents=True, exist_ok=True)
        self.you = PersonalAgent(you, Workspace(root / "you"), Policy(), Card("you"), team, None)
        self.net.add(self.you)
        self.net.start(0)

    def close(self):
        if self._tmp:
            self._tmp.cleanup()

    def ask(self, question: str, show: int = 5, quote_from: int = 3) -> dict:
        """Who knows, ranked, and what the top people wrote about it in their own commit messages."""
        return ask_from(self.net, self.you, question, show, quote_from)


def ask_from(net, asker, question: str, show: int = 5, quote_from: int = 3) -> dict:
    """One agent asks the rest of its network: who most likely knows, how sure that is, and what they wrote about it."""
    start = len(net.steps)
    replies = {other: net.send(asker.id, other, "who_knows", {"question": question}) for other in net.others(asker.id)}
    replies = {pid: r for pid, r in replies.items() if r.get("answer") in RANK}
    # The asker isn't named, but their own work counts: if it's mostly theirs, nobody else is a sure thing.
    want = net.ranking.about(question)
    mine = net.ranking.weigh(asker.id, want, votes=False) if isinstance(asker, RepoAgent) else None
    sure, named = ranking.decide(replies, mine, len(want))
    hits = [(pid, replies[pid]) for pid in named]
    asker.last_hits = named
    quotes = asker.ask_question(question, people=named[:quote_from]) if hits else []
    steps = net.steps[start:]
    notified = {s["person"] for s in steps if s["type"] in ("phone", "decision") and s["person"] != asker.id}
    asked = sum(1 for s in steps if s["type"] == "msg" and s["kind"] == "who_knows")
    return {
        "question": question,
        "asked": asked,
        "know": len(hits) if sure in ("knows", "likely") else 0,
        "sure": sure,
        "headline": ranking.headline(sure, [net.name(pid) for pid in named], ranking.yours(replies, mine)),
        "who": [{"person": net.name(pid), "level": r["answer"], "why": r["why"]} for pid, r in hits[:show]],
        "quotes": [{"person": net.name(pid), "text": " ".join(q["text"].split()), "from": source_of(q["path"])}
                   for pid, q in quotes][:quote_from],
        "notified": len(notified),
        "blocked": sum(1 for s in steps if s["type"] == "blocked"),
        "messages": sum(1 for s in steps if s["type"] == "msg" and not s["kind"].startswith("reply:")),
    }


# -------------------------------------------------------------------- CLI

def render(result: dict) -> str:
    lines = [f"> {result['question']}",
             f"  Asked {result['asked']} agents at once. People notified: {result['notified']}.",
             f"  {result['headline']}"]
    for n, w in enumerate(result["who"], 1):
        lines.append(f"  {n}. {w['person']} {w['why']}")
    if result["quotes"]:
        lines.append("  What they wrote, quoted from their own commit messages and files:")
        lines += [f"  - {q['person']} ({q['from']}): \"{q['text'][:300]}{'...' if len(q['text']) > 300 else ''}\""
                  for q in result["quotes"]]
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Ask a real git repo's contributors' agents who knows what.")
    parser.add_argument("repo", help="path to a git repository, or github:owner/name (GITHUB_TOKEN for private repos)")
    parser.add_argument("questions", nargs="*", help="questions to ask; with none, type them one per line")
    parser.add_argument("--days", type=int, default=1825, help="how far back to read history (default 1825, five years)")
    parser.add_argument("--top", type=int, default=60, help="how many of the most active people get an agent")
    parser.add_argument("--json", action="store_true", help="print results as JSON")
    args = parser.parse_args(argv)
    try:
        team = RepoTeam(args.repo, args.days, args.top)
    except (subprocess.CalledProcessError, FileNotFoundError):
        print(f"{args.repo} doesn't look like a git repository.", file=sys.stderr)
        return 1
    except SourceError as e:
        print(f"Couldn't read {args.repo}: {e}.", file=sys.stderr)
        return 1
    info = team.info
    if not args.json:
        print(f"WhoKnows on {info['repo']}: {len(info['people'])} people with an agent, {len(info['parts'])} files, "
              f"{info['commits']} commits from the last {info['days']} days.\n")
    questions = args.questions or iter(lambda: input("? ").strip(), "")
    results = []
    try:
        for q in questions:
            r = team.ask(q)
            results.append(r)
            if not args.json:
                print(render(r) + "\n")
    except (EOFError, KeyboardInterrupt):
        pass
    if args.json:
        print(json.dumps({"repo": info["repo"], "people": len(info["people"]), "files": len(info["parts"]),
                          "commits": info["commits"], "days": info["days"], "results": results}, indent=1))
    team.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
