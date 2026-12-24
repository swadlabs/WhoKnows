# Who gets named, and how often it's right

WhoKnows answers "who knows X?" by asking how well a question fits what each
person has worked on, and says how sure it is. The method is at the top of
[`whoknows/ranking.py`](../whoknows/ranking.py). This page is how it was
measured and what it can't do.

## The test

`tools/eval_routing.py` stands at a few moments in a real repo's past, builds
a team of the ten most active people from only what had happened by then, and
asks about what happened next: "who knows about *the title of a later
commit*?" The right answer is whoever wrote that commit. It goes through the
same code as the app.

Next to it stands the simplest guess there is: always name whoever commits
most.

## Results, 23 December 2026

The first name was right this often. Before and after are the same questions.

| Repo | Questions | Before | Now | Always the busiest |
|---|---|---|---|---|
| textual | 107 | 80% | 94% | 95% |
| uv | 300 | 26% | 44% | 22% |
| fastapi | 300 | 67% | 81% | 82% |
| pytest | 248 | 44% | 55% | 32% |
| astro | 286 | 16% | 32% | 34% |
| home-assistant/frontend | 300 | 31% | 49% | 23% |
| celery | 71 | 24% | 65% | 32% |
| **Average, the repos the numbers were chosen on** | | **41%** | **60%** | **46%** |
| django | 295 | 33% | 44% | 44% |
| pydantic | 288 | 71% | 82% | 79% |
| vite | 300 | 45% | 56% | 60% |
| black | 64 | 36% | 30% | 31% |
| urllib3 | 46 | 80% | 80% | 89% |
| flask | 35 | 100% | 100% | 100% |
| excalidraw | 267 | 51% | 65% | 68% |
| WhoKnows itself | 35 | 37% | 66% | 17% |
| **Average, repos held out** | | **57%** | **65%** | **61%** |

- An answer names 1.5 to 1.8 people on average, down from 2.5 to 3.3, and the
  right one is among them about as often as before (78% on the repos held out,
  79% before; 74% and 69% on the others).
- Averaged over people instead of questions, so that naming one busy person
  every time doesn't pay, it went from 41% to 48% on the repos held out.

How sure it says it is means something:

| It says | How often | First name right | Asked about some other project |
|---|---|---|---|
| "Priya knows this." | 18% | 80% | 1% |
| "Probably Priya, or Theo." | 59% | 52% | 20% |
| "Nobody clearly knows this. Closest: Priya." | 23% | 59% | 78% |

## Was this the right person?

Under an answer, whoever asked can say yes, or no and who it was. That moves
people up or down on questions about nearly the same thing, for that team only:
a lot when the words are the same, little when only some are. Each person
counts once per question, by their closest vote, so nobody can steer an answer
by voting on many versions of it. Someone with no commits needs about two
people behind them to pass someone with many.

`tools/eval_routing.py --votes` asks half the questions, has someone vote on
each, and then asks the other half, which nobody voted on:

| First name right, 24 December 2026 | No votes | True votes | Votes for anyone at all |
|---|---|---|---|
| The repos the numbers were chosen on | 59.0% | 63.5% | 54.5% |
| Repos held out | 65.7% | 68.5% | 64.0% |

About 3 in 10 of those questions had a vote near them. Real votes will be
somewhere between the last two columns, and people ask the same things more
often than these repos' commits repeat, so what it's worth on a real team isn't
known yet. The Team tab says how often answers were right once a team has 5
votes.

What's kept, and until when, is on the privacy page. The question isn't:
only up to 12 of its words, never a number, and nothing if it has a key in it.

## What it can't do

- **It doesn't beat "the busiest" everywhere.** Where one person writes most of
  the code, naming them every time is as good or a little better (vite,
  excalidraw, urllib3).
- **black got worse,** from 36% to 30%, on 64 questions.
- **The test isn't "who knows".** Whoever makes the next change isn't the only
  one who knows, so where work is shared nothing gets near 100%. It also
  favors people who are active now. To make up for that, what someone worked
  on fades by half in a year, not in the 90 days that scored the same.
- **It only knows what's written down:** commits, files and people's notes.
- WhoKnows' own answers were looked at while this was built, so its row is
  less independent than the others held out.

## Changing the ranking

```bash
python3 tools/eval_routing.py                    # every repo, about 6 minutes
python3 tools/eval_routing.py --check uv django  # fails if one drops more than 3 points
python3 tools/eval_routing.py --votes            # what votes do, about 10 minutes
```

Choose numbers on the first seven repos only, then look at the rest once. CI
checks four repos on every pull request. If a drop is worth it, say why in the
pull request and save the new scores with `--save`.
