"""Does WhoKnows name the right person? Measured on real repos, with questions nobody made up for the occasion.

For each repo it stands at a few moments in the past, builds a team of the ten most active people from only what
had happened by then, and asks about what happened next: "who knows about <the title of a later commit>?" The right
answer is whoever really wrote that commit. It goes through the same code as the app (members.MemberTeam.ask).

    python3 tools/eval_routing.py                      every repo below, about 6 minutes
    python3 tools/eval_routing.py uv django            some of them
    python3 tools/eval_routing.py --check uv astro     fail if one is more than 3 points below tools/routing_scores.json
    python3 tools/eval_routing.py --save               write new scores there
    python3 tools/eval_routing.py --votes              what saying "was this the right person?" does instead

Next to it stands the simplest guess there is, always naming whoever commits most, which is hard to beat on a repo
where one person writes most of the code. "Per author" is the average over people, not questions, so naming the
busiest person every time scores badly there. It isn't a perfect measure: the person who makes the next change isn't
always the only one who knows, so nothing gets near 100% on a repo where work is shared.

The first seven repos were used to choose the numbers in ranking.py. The rest had no part in it.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from whoknows import files as filetext, ranking  # noqa: E402
from whoknows.members import MemberTeam  # noqa: E402
from whoknows.reading import Snapshot  # noqa: E402
from whoknows.repo import GENERIC, by_people, newest_files, path_words, read_history, who_wrote  # noqa: E402
from whoknows.sources import LocalGit  # noqa: E402

DAY = 86400
SINCE = "2024-06-01"
CHOSEN_ON = {  # name -> (GitHub repo, the commit everyone's numbers are for)
    "textual": ("Textualize/textual", "f69e7d783f28bea326823a6a8d03ac7c2f4e6a18"),
    "uv": ("astral-sh/uv", "785927d651811c3a33d844acb392734cd533593a"),
    "fastapi": ("fastapi/fastapi", "df8fb40fe519ee7af37c7cec6bb3d0638106111e"),
    "pytest": ("pytest-dev/pytest", "10089ddf7e3740427806acb64074af96203d463c"),
    "astro": ("withastro/astro", "0101b4b7a77f747cfa61b72d4dcbe4b5ec2fd74d"),
    "homeassistant": ("home-assistant/frontend", "350fd0314c6be60e107b2ae619637e6184add4fd"),
    "celery": ("celery/celery", "e24fb61da5c4f12feb76c4480422cbde993db64d"),
}
HELD_OUT = {
    "django": ("django/django", "bb4be85f88aa6535bcebf2cf2f7ea5661d8b45b5"),
    "pydantic": ("pydantic/pydantic", "fb76d3a1accd9ecd7ba8782362b4844cec228d8c"),
    "vite": ("vitejs/vite", "9bf54fbb0d5b51cafc6032c589d466df2a3f1021"),
    "black": ("psf/black", "e8ab37d4ef7f86ceaec3cf45717a80772a3b8a18"),
    "urllib3": ("urllib3/urllib3", "2cb4be9effbdb919d95b20b7142d71826f5d103b"),
    "flask": ("pallets/flask", "49943b5a94413a530761350f04e896f76e8d620e"),
    "excalidraw": ("excalidraw/excalidraw", "c2afe49b0c37eef1983e65fc6a4a15d873a1fd0c"),
    "whoknows": ("swadlabs/whoknows", "f78b063896c0e843c6e174e25f07c9dfd20a12f1"),
}
SCORES = ROOT / "tools" / "routing_scores.json"
SLACK = 3.0  # points a repo may drop before --check fails: a question or two either way

# Commits that aren't about anything a person would ask: releases, version bumps, typos, generated updates.
DULL = re.compile(r"^(release|bump|prepare|version|revert|merge|update (dependenc|changelog|lock|version|release|sponsor|contrib"
                  r"|translat|people|top)|v?\d+\.\d+|\W*(typo|lint|format)\b|chore\(deps|chore: ?release|\[ci\] (release|format)"
                  r"|.*\b(typos?|changelog)\b|⬆|👥|📝 update release|🔖|🌐)", re.I)
KIND = re.compile(r"^\W*(?:feat|fix|docs?|chore|refactor|perf|test|build|ci|style|types?)(?:\(([^)]*)\))?!?:\s*", re.I)


def topic(title: str) -> str:
    """A commit's title as something to ask about, without its number or its "fix:"."""
    title = re.sub(r"\s*\(?#\d+\)?", "", title)
    title = KIND.sub(lambda m: f"{m.group(1)} " if m.group(1) else "", title)
    return re.sub(r"^(Fixed|Refs) -- ?", "", title).strip(" .")


def fetch(folder: Path, slug: str, sha: str) -> Path:
    path = folder / (slug.replace("/", "_") + ".git")
    if not (path / "ready").exists():
        subprocess.run(["git", "init", "-q", "--bare", str(path)], check=True)
        git = ["git", "-C", str(path)]
        subprocess.run([*git, "config", "remote.origin.url", f"https://github.com/{slug}"], check=True)
        subprocess.run([*git, "fetch", "-q", "--filter=blob:none", "--no-tags", f"--shallow-since={SINCE}", "origin",
                        f"{sha}:refs/heads/pinned"], check=True)
        (path / "ready").touch()
    return path


def texts_at(path: Path, sha: str, commits: list) -> dict:
    """The files the app would read, as they were at this commit."""
    listed = subprocess.run(["git", "-C", str(path), "ls-tree", "-r", "-z", sha], capture_output=True, text=True, check=True).stdout
    blobs = {name: meta.split()[2] for meta, _, name in (row.partition("\t") for row in listed.split("\0") if row)
             if meta.split()[1] == "blob"}
    picked = [p for p in filetext.pick(newest_files(commits)) if p in blobs]
    subprocess.run(["git", "-C", str(path), "-c", "fetch.negotiationAlgorithm=noop", "fetch", "-q", "--no-tags",
                    "--no-write-fetch-head", "--filter=blob:none", "--stdin", "origin"],
                   input="".join(f"{blobs[p]}\n" for p in picked), text=True, check=True)
    return LocalGit(path, sha)._texts([(p, blobs[p]) for p in picked])


def moments(path: Path, name: str, back=(0, 120, 300), most: int = 100, team: int = 10):
    """Each moment in the past worth standing at: (when, the source as it was, the team, [(question, who)], busiest)."""
    history = read_history(path, 900, 12000, "pinned")
    who = who_wrote(history)
    names = {}
    for c in history:
        names.setdefault(who[c["email"]], c["name"])

    def one(c):  # the same person on both sides of the line, whatever address they used
        key = who[c["email"]]
        return {**c, "name": names[key], "login": re.sub(r"\W", "-", key.strip("@")), "email": f"{abs(hash_of(key))}@x"}

    for days in back:
        end = history[0]["at"] - days * DAY
        so_far = [c for c in history if c["at"] <= end]
        asked, cut, old = [], None, 0
        for i, c in enumerate(so_far):
            if by_people([c]) and not DULL.search(c["subject"]):
                asked.append(c)
            old = old + 1 if c["at"] < end - 120 * DAY else 0
            if len(asked) >= 2 * most or old >= 8:
                cut = i + 1
                break
        if cut is None or cut >= len(so_far) - 30:  # a young repo: ask about its latest third
            if days:
                continue
            cut = len(so_far) // 3
            asked = [c for c in asked if so_far.index(c) < cut]
        now = so_far[cut]["at"] + 1
        before = [c for c in so_far[cut:] if c["at"] > now - 730 * DAY][:4000]
        active = Counter(who[c["email"]] for c in by_people(before) if c["at"] > now - 365 * DAY)
        members = [k for k, n in active.most_common(team) if n >= 2]
        questions = [(topic(c["subject"]), one(c)["login"]) for c in asked if who[c["email"]] in members]
        questions = [q for q in questions if len(ranking.words(q[0]) - GENERIC - path_words(name)) >= 2][:most]
        if len(before) < 25 or len(questions) < 10 or len(members) < 2:
            continue
        logins = [re.sub(r"\W", "-", k.strip("@")) for k in members]
        source = Snapshot(name, [one(c) for c in before], [], texts_at(path, so_far[cut]["id"], before))
        yield now, source, logins, questions, logins[0]


def hash_of(text: str) -> int:
    import hashlib
    return int(hashlib.sha256(text.encode()).hexdigest()[:12], 16)


def percent(hits, of) -> float:
    return round(100 * hits / of, 1) if of else 0.0


def measure(path: Path, name: str, strangers: list | None = None) -> tuple[dict, dict]:
    """This repo's scores, and how often each way of answering was right. `strangers` are other repos' questions:
    nobody here should be named for those with confidence."""
    rows, sure, off = [], defaultdict(list), Counter()
    for now, source, logins, questions, busiest in moments(path, name):
        members = [{"id": f"u_{x}", "name": x, "logins": {x}, "emails": set()} for x in [*logins, "nobody-at-all"]]
        team = MemberTeam(members, [source], now=now)
        for question, right in questions:
            answer = team.ask("u_nobody-at-all", f"who knows about {question}?")
            named = [w["person"] for w in answer["who"]]
            rows.append((right, named, busiest))
            sure[answer["sure"]].append(named[:1] == [right])
        for question in strangers or []:
            off[team.ask("u_nobody-at-all", f"who knows about {question}?")["sure"]] += 1
        team.close()
    by_author = defaultdict(list)
    for right, named, _ in rows:
        by_author[right].append(named[:1] == [right])
    authors = [sum(v) / len(v) for v in by_author.values() if len(v) >= 3]
    return {"questions": len(rows), "first": percent(sum(n[:1] == [r] for r, n, _ in rows), len(rows)),
            "named": percent(sum(r in n for r, n, _ in rows), len(rows)),
            "busiest": percent(sum(r == b for r, _, b in rows), len(rows)),
            "per_author": percent(sum(authors), len(authors))}, {"sure": sure, "off": off}


def measure_votes(path: Path, name: str) -> dict:
    """Half the questions are asked and voted on, by a different person each. Then the other half, which nobody voted
    on: with no votes, with votes that name whoever really did it, and with votes that name anyone at all."""
    right, asked, touched = Counter(), 0, 0
    pick = random.Random(name)
    for now, source, logins, questions, _ in moments(path, name):
        team = MemberTeam([{"id": f"u_{x}", "name": x, "logins": {x}, "emails": set()} for x in [*logins, "nobody-at-all"]],
                          [source], now=now)

        def ask(question, votes=()):
            answer = team.ask("u_nobody-at-all", f"who knows about {question}?", votes=list(votes))
            return answer, answer["who"][0]["person"] if answer["who"] else None

        true, wrong = [], []
        for i, (question, who) in enumerate(questions[1::2]):
            answer, _ = ask(question)
            vote = {"voter": f"v{i}", "topic": answer["topic"], "named": answer["first"]}
            true.append({**vote, "right": f"u_{who}"})
            wrong.append({**vote, "right": f"u_{pick.choice(logins)}"})
        for question, who in questions[0::2]:
            asked += 1
            for kind, votes in (("none", ()), ("true", true), ("wrong", wrong)):
                answer, first = ask(question, votes)
                right[kind] += first == who
                touched += kind == "true" and any(team.net.ranking.voted(f"u_{x}", answer["topic"])[0] for x in logins)
        team.close()
    return {"questions": asked, "touched": percent(touched, asked), **{k: percent(right[k], asked) for k in ("none", "true", "wrong")}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    repos = {**CHOSEN_ON, **HELD_OUT}
    parser.add_argument("names", nargs="*", help="some of: " + ", ".join(repos))
    parser.add_argument("--folder", type=Path, help="keep the clones here (default: a temporary folder)")
    parser.add_argument("--check", action="store_true", help="fail when a repo scores worse than it's saved")
    parser.add_argument("--votes", action="store_true", help="measure what people's votes do, and nothing else")
    parser.add_argument("--save", action="store_true", help="save these scores")
    args = parser.parse_args()
    if unknown := set(args.names) - set(repos):
        parser.error(f"no repo called {', '.join(sorted(unknown))}")
    saved = json.loads(SCORES.read_text()) if SCORES.exists() else {}
    scores, sure, off, worse = {}, defaultdict(list), Counter(), []
    with tempfile.TemporaryDirectory(prefix="whoknows-eval-") as tmp:
        folder = args.folder or Path(tmp)
        folder.mkdir(parents=True, exist_ok=True)
        paths = {n: fetch(folder, *repos[n]) for n in args.names or repos}
        if args.votes:
            print(f"{'':14} {'asked':>6} {'a vote is near':>15} {'no votes':>9} {'true votes':>11} {'random votes':>13}")
            rows = {}
            for n, path in paths.items():
                v = rows[n] = measure_votes(path, n)
                print(f"{n:14} {v['questions']:6} {v['touched']:14}% {v['none']:8}% {v['true']:10}% {v['wrong']:12}%", flush=True)
            for title, group in (("chosen on", CHOSEN_ON), ("held out", HELD_OUT)):
                if mine := [rows[n] for n in group if n in rows and rows[n]["questions"]]:
                    a = {k: round(sum(m[k] for m in mine) / len(mine), 1) for k in ("touched", "none", "true", "wrong")}
                    print(f"{title:14} {'':6} {a['touched']:14}% {a['none']:8}% {a['true']:10}% {a['wrong']:12}%")
            return 0
        asked = {n: [topic(c["subject"]) for c in by_people(read_history(p, 90, 300, "pinned")) if not DULL.search(c["subject"])]
                 for n, p in paths.items()}
        print(f"{'':12} {'asked':>6} {'first':>7} {'named':>7} {'busiest':>8} {'per author':>11}")
        for n, path in paths.items():
            others = [q for m in paths if m != n for q in asked[m]]
            strangers = random.Random(n).sample(others, min(20, len(others)))
            s, more = measure(path, n, strangers)
            scores[n] = s
            for kind, hits in more["sure"].items():
                sure[kind] += hits
            off.update(more["off"])
            was = saved.get(n)
            note = ""
            if args.check and was and (s["first"] < was["first"] - SLACK or s["named"] < was["named"] - SLACK):
                note = f"   WORSE than {was['first']}% and {was['named']}%"
                worse.append(n)
            print(f"{n:12} {s['questions']:6} {s['first']:6}% {s['named']:6}% {s['busiest']:7}% {s['per_author']:10}%{note}", flush=True)
    for title, group in (("chosen on", CHOSEN_ON), ("held out", HELD_OUT)):
        mine = [scores[n] for n in group if n in scores and scores[n]["questions"]]
        if len(mine) > 1:
            mean = {k: round(sum(m[k] for m in mine) / len(mine), 1) for k in ("first", "named", "busiest", "per_author")}
            print(f"{title:12} {'':6} {mean['first']:6}% {mean['named']:6}% {mean['busiest']:7}% {mean['per_author']:10}%")
    total = sum(map(len, sure.values()))
    print("\nHow sure it said it was, and how often the first name was right:")
    for kind in ("knows", "likely", "guess", "nobody"):
        hits = sure.get(kind, [])
        print(f"  {kind:7} {percent(len(hits), total):5}% of answers, right {percent(sum(hits), len(hits)):5}%"
              f"   (questions about some other project: {percent(off[kind], sum(off.values())):5}%)")
    if args.save:
        SCORES.write_text(json.dumps({**saved, **scores}, indent=1, sort_keys=True) + "\n")
    if worse:
        print(f"\nWorse than before on {', '.join(worse)}. If that's worth it, say why in the pull request and run --save.")
    return 1 if worse else 0


if __name__ == "__main__":
    raise SystemExit(main())
