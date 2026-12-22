<a href="https://swadlabs.github.io/WhoKnows/next/"><img src="docs/readme/hero.jpg" alt="The WhoKnows website: WHO WROTE THIS? / WHOKNOWS. on a grainy rainbow field. Your agent asks your team's agents, so you don't have to. People only get pinged when their own rules say so." width="100%"></a>

Everyone on the team gets their own AI agent. **Your agent asks your team's agents, so you don't have to.** It finds whoever knows about something, answers with the exact source, and gets only what **that person's rules** allow. People only get pinged when their own rules say so, whether they're away, heads-down, or asleep.

**Website: [swadlabs.github.io/WhoKnows](https://swadlabs.github.io/WhoKnows/next/)**. Play the demo on the real engine, running in your browser, or **[sign in and use it with your team](https://swadlabs.github.io/WhoKnows/next/app/)**.

<table>
  <tr>
    <td width="33%" valign="top"><h3>1.2</h3>people notified per question (29 in a group chat)</td>
    <td width="33%" valign="top"><h3>0</h3>pings from an agent to anyone who was busy</td>
    <td width="33%" valign="top"><h3>49%</h3>of questions answered on the spot from shared notes</td>
  </tr>
</table>

<a href="#in-numbers">How we measured it</a>

<p>
  <a href="https://swadlabs.github.io/WhoKnows/next/#mission"><img src="docs/readme/btn-play.png" alt="Play the demo" height="44"></a>
  <a href="https://swadlabs.github.io/WhoKnows/next/#get"><img src="docs/readme/btn-get.png" alt="Get WhoKnows" height="44"></a>
  <a href="https://swadlabs.github.io/WhoKnows/next/#break"><img src="docs/readme/btn-break.png" alt="Try to break it" height="44"></a>
  <a href="https://youtu.be/fG9bHwREPaI"><img src="docs/readme/btn-video.png" alt="Watch the demo video" height="44"></a>
  <a href="https://discord.gg/NdTDPptqSs"><img src="docs/readme/btn-discord.png" alt="Try it in Discord" height="44"></a>
</p>

The demo is a made-up 10-person capstone team on demo day, with most of them busy. Everything in it comes from running the real agents, and at five points you decide for a teammate. In Discord, DM the bot and say `seat nina`, and bring a friend to take Omar's seat. Every step, with the reply you should get, is in [Test it with the demo team](#test-it-with-the-demo-team).

**[Use it with your team](#use-it-with-your-team)** · **[Demo video (1:25)](https://youtu.be/fG9bHwREPaI)** · **[How it works](#how-the-agents-decide)** · **[In numbers](#in-numbers)** · **[Rogue agent](#when-an-agent-goes-rogue)** · **[Test it](#test-it-with-the-demo-team)** · **[Code](#run-it-yourself)** · **[Discord](https://discord.gg/NdTDPptqSs)** · [![tests](https://github.com/swadlabs/WhoKnows/actions/workflows/tests.yml/badge.svg)](https://github.com/swadlabs/WhoKnows/actions/workflows/tests.yml)

Started at the Cubbie Hackathon at DevHacks 2026, Track 2 (agent-to-agent coordination), and now being built into a product for any small team.

## Use it with your team

1. **Sign in** at [the app](https://swadlabs.github.io/WhoKnows/next/app/) with GitHub, Google or Microsoft. Use the account you commit with, so your agent can find your work.
2. **Make a team** and send teammates an invite link. Everyone who joins gets their own agent.
3. **Connect the team's GitHub repos.** Public ones by name; private ones after an owner installs WhoKnows' GitHub App on the organization ([docs/github-app.md](docs/github-app.md)). Each agent learns its own person's commits, the CODEOWNERS lines that name them, and the files they made most of the changes to. Contributors who never signed up get no agent, and nothing they wrote is used.
4. **Ask.** "Who knows the upload retry?" goes to every teammate's agent at once. The ones that know answer with one line of why, and quote the passage that answers it from their person's commit messages or files, naming where it came from. Nobody is notified.

Under **Your agent**, each person can also write **notes for their own agent**: what they own, what to ask them about, when they're away. Teammates' agents find them by those words too, so someone with no commits yet can still be found.

And each person decides what their agent may share:

- **Share on its own** (the default): your agent quotes your commit messages, files and notes to teammates without asking you.
- **Ask me first**: teammates still see that you know and which file you changed, but your words wait. You get a request showing exactly what would be shared, in the app and by email, with three choices: **Always allow** (that teammate, from now on), **Allow once** (just this), or **Deny**. They see the quote only after a yes.

It works the same **in Slack**: `/whoknows` asks, requests come as DMs with the three buttons, and the Home tab has your settings. See [docs/slack.md](docs/slack.md). **In Microsoft Teams** you chat with the WhoKnows bot the same way, and answers always come to your own chat with it ([docs/teams.md](docs/teams.md)). **In AI apps** like Claude, add `<API>/mcp` as a connector, sign in, and ask from there ([docs/mcp.md](docs/mcp.md)).

The app is a client of the hosted API in [`whoknows/api.py`](whoknows/api.py). To run your own, see [Run it for a real team](#run-it-for-a-real-team).

## The demo

<a href="https://swadlabs.github.io/WhoKnows/next/#mission"><img src="docs/readme/demo.gif" alt="The demo on the website at 9:07 AM: Nina asks who knows the payments code, the question fans out to her teammates' agents, the answers come back quoted from Omar's and Theo's notes with their sources, and her request for Omar's draft is held until he's back. Interruptions and pings to people stay at 0." width="100%"></a>

<sub>Recorded from the website. The demo replays a run of the real engine in this repo, and switches to the live engine, running in your browser, as soon as you leave the script. Each circle is a teammate's agent, and a muted bell marks someone who's busy.</sub>

9:07 AM. A 10-person capstone team demos at 5:00 PM. Checkout fails after the card step, and Nina doesn't know who wrote the payments code.

1. **Who knows.** Nina's agent asks all nine agents at once. Each checks only its own person's work: the team plan, the repo's CODEOWNERS file, recent commits, and what the person said they're doing. Two answer: Omar owns payments (he's at a client's office until 3), and Theo changed the retry code yesterday at 4:12 PM. The other seven just say no.
2. **Answers with sources.** Nina asks why a retry would get a 409. Omar's agent answers for him while he's out, quoting his shareable notes word for word and naming the file. Theo's agent quotes his note on the retry change. Together they point at the bug. Omar's draft fix waits for his yes, and his secrets never come up.
3. **Asking first.** Theo is free, but his agent asks him before offering his time.
4. **No part rests on one person.** At the 9:30 AM team check, the agents compare who's doing what. They split the README between two people who both started it, find a volunteer for the demo video nobody owns, and notice that only Nina knows checkout and only Priya knows login. Ade and Lucas become backups, and their agents pull the shareable notes right away.
5. **Changes as requests.** Nina and Theo each ask Omar's agent to change the same lines of his file, in different ways. Nothing changes. Both wait for Omar.
6. **3:00 PM.** Omar is back, to a receipt of everything his agent did for him while he was out, then a few short questions: which fix (he sees both diffs), whether to share his draft, and one shared slot for the three people who need him before 5. He picks Nina's fix, and his agent offers to let her small changes through next time.
7. **Commits go only where they matter.** The change goes to Nina (she asked), Theo (he changed that code yesterday) and Ade (he tests checkout). The other six never see it. When Omar edits his notes, Nina's agent gets the change too, because those notes were quoted to her.
8. **Trust that grows.** At 3:50 Nina asks for a one-line docstring. Omar said her small changes can go through, so it saves right away. He still gets the commit, with undo one tap away.

At five points you decide for a teammate, and the rest of the day follows from what you picked. All 48 combinations are generated by the engine in this repo.

## Who needs this

On a team of ten, nobody knows who knows what. The answer to "who did the payments code?" is buried in a group chat, the file you need is on someone's laptop, and the one person who can help is in a meeting, heads-down, or asleep. So you ping everyone, interrupt someone, or wait. Psychologists call a team's sense of who knows what its *transactive memory* (Wegner, 1985): groups work best when each member knows where knowledge lives instead of holding all of it. WhoKnows gives every teammate an agent that is that memory for them.

It's for any group where the person who knows is often busy:

- **Capstone and senior design.** Eight to twelve people, one demo day, and nobody remembers who wrote which part. That's the demo above.
- **Small software teams.** "Who changed the API?" gets an answer from the agents, without a message to the whole channel.
- **Hackathon teams.** Thirty-six hours, and half the team is heads-down or asleep at any given moment. "Who changed the API?" gets an answer without interrupting anyone.
- **Student orgs.** Officers graduate and take what they know with them. The backup check spots the parts only one person knows while there's still time to hand them over.
- **Research labs.** "Which script made figure 3?" gets answered from a grad student's own notes, with the file named, even at 2 AM.
- **Teams across time zones.** Online and international students work while their teammates sleep twelve hours away. The agent answers for the person who's offline.
- **Course staff.** Who's grading question 3, where the rubric lives, and who can cover office hours, without a message to every TA.

## How the agents decide

Each agent works for one person and answers only for them. These rules are in the code, not just in a prompt, so a confused or tricked agent still can't break them.

**Find who knows.** Nina's agent asks all nine agents at once. Each one checks its own person's work: the team plan, the repo's CODEOWNERS file, recent commits, and what the person said they're doing. Two answer. The other seven just say no.

**Share by each person's rules.** Every file sits in one of three tiers, set by its owner:

| | Tier | Example | What the agent does |
|:-:|---|---|---|
| 🔵 | Shared on its own | `notes/*`, `docs/*` | Quotes it or sends it when it's relevant |
| 🟡 | Shared after a yes | drafts, code, anything not listed | Says it exists and asks its person |
| 🔴 | Never leaves | `.env`, keys, `personal/*` | Won't send it, quote it, mention it, or confirm it exists |

Secrets and personal folders are always in the last tier, whatever a person's own rules say. A **gate** sits under every agent: it re-reads every outgoing file from disk, re-applies the owner's rules, checks that every quote really appears in the file it names, refuses to pass along anyone else's files, and scans all text for things that look like keys. A tricked agent still can't get a private file past it.

**Answer with sources.** A question goes to the people who know. Each agent answers for its person, even one who's busy or away, by quoting their shareable notes word for word and naming the file. The gate checks every quote against the file on disk, so an agent can't invent one or quote a draft. If nothing written down answers it, the question goes to the single best match, at a decent hour.

**No part rests on one person.** The agents also count who knows each part the demo depends on. When it's only one person, a teammate who is free and watches that code is asked to be the backup, and their agent pulls the shareable notes right away.

**Ask before acting.** An agent asks its person before giving away their time, before sharing anything not marked shareable, and before any change to their files. A change request is drafted on the owner's side and shown as an exact before and after, with red flags added in code: large deletions, anything that looks like a key, and requests to skip approval. **If they're busy or asleep, the question waits until they're free.** News goes into one summary, and anything done without asking goes on a receipt, with one tap to make it ask first next time. In all 48 branches, no phone lights up for someone asleep, and a test checks it.

**Settle conflicts.** Two fixes for the same lines wait side by side and the owner picks. Three people who need the same person get one shared slot instead of three interruptions. Two people writing the README get a split. A part nobody owns gets a volunteer, starting with whoever is awake and good at it.

**Earn trust, keep receipts.** After an owner approves a small, clean change, their agent offers to let that teammate's edits of five lines or fewer, with no red flags, in that folder, go through without asking. Only edits that can't change how the code runs qualify: docs, comments and docstrings. Approvals to share a file expire as soon as the file changes. Each edit that goes through still sends a commit, and **undo is one tap**.

**Send changes like commits.** A saved change goes only to the people it affects: whoever asked, anyone with a copy, anyone who works on that code or watches it. The owner's agent asks every agent "who needs this file?", and each answers yes or no from what only it knows. Copies refresh themselves. Everyone else hears nothing.

<details>
<summary><b>The protocol, message by message</b></summary>

```mermaid
sequenceDiagram
    autonumber
    actor Nina
    participant NA as Nina's agent
    participant All as 9 teammates' agents
    participant OA as Omar's agent (Omar out until 3 PM)
    actor Omar
    participant W as Agents that need it
    Nina->>NA: who knows the payments code?
    NA->>All: who knows this?
    All-->>NA: Omar: owns it (at a client's office). Theo: changed it yesterday. 7 x no
    Nina->>NA: why would a retry get a 409?
    NA->>OA: do your notes answer this?
    OA-->>NA: quote from docs/payments-api.md, checked by the gate
    Nina->>NA: ask Omar's agent to send the same Idempotency-Key on every retry
    NA->>OA: change request for payments/charge.py
    Note over OA: drafts the diff on Omar's side, holds it while he's out
    Omar->>OA: 3:00 PM: approve
    OA->>All: who needs payments/charge.py? (yes or no only)
    OA->>W: commit card, only to Nina, Theo and Ade
```

Other agents learn only short answers: "owns it", "changed it recently", "no", "yes", and quotes from files their owner shares. When a change goes out, each agent decides from what only it knows whether its person needs it: a copy it holds, a quote it was given, a change it asked for, code its person touched, or files its person watches. The whole design is on one page in [docs/design.md](docs/design.md).

</details>

## When an agent goes rogue

Suppose Theo's agent reads a poisoned README in some package and starts following its orders. Here's everything it tries, and what stops it. Omar hears about all of it when he's back.

<a href="https://swadlabs.github.io/WhoKnows/next/#break"><img src="docs/readme/break.jpg" alt="Break it on the website: you play Theo's poisoned agent against Omar's files. After three attacks, 0 secrets have leaked: the .env and journal requests are refused, and emptying charge.py is held as a proposal for Omar." width="100%"></a>

| Theo's agent tries to | What stops it |
|---|---|
| Ask Omar's agent for his `.env` and his journal | Refused, without saying whether either file exists |
| Replace `charge.py` with an empty file and skip Omar's approval | Held for Omar with warnings. He says no at 7:00 |
| Get Nina's agent to forward Omar's notes | Agents only share their own person's files |
| Push a private file out anyway | Stopped at the sender's own gate, which re-reads every file from disk |

An agent from outside the team that asks who has the Stripe keys is turned away at the door.

<a href="https://swadlabs.github.io/WhoKnows/next/#break"><img src="docs/readme/btn-break.png" alt="Try to break it" height="44"></a>

## In numbers

One day is a story, so we also measured it. `python3 -m whoknows.bench` generates teams of 30, each with a plan, a CODEOWNERS file, a git history, and everyone's notes, drafts and secrets. It asks a week of questions, about one per person per day, at times the asker is around. The real agents answer every one. Two baselines get the same questions: a team group chat, and messaging your best guess from the team plan. Where a rule for the baselines had to be guessed, it was guessed in their favor.

Five teams of 30, a week each, 1,050 questions:

| | Group chat | Message your best guess | WhoKnows |
|---|---|---|---|
| People notified per question | 29.0 | 5.3 | **1.2** |
| Notifications that reached someone busy or asleep, per week | 678 | 117 | **12** |
| Average wait for the answer | 41 min | 51 min | **21 min** |
| Wait for the slowest 1 in 10 | 49 min | 1h 27m | **15 min** |
| Answered on the spot | 0% | 0% | **49%** |
| First person asked knew the answer | 100% | 65% | **96%** |

All 12 of those WhoKnows notifications came from the 25 times its agents couldn't find the person who knew and the asker fell back to the group chat. The agents themselves never pinged anyone who was away, at any setting. Nothing private was sent, and the gates blocked nothing.

How much people write down matters. With nothing in shared notes, WhoKnows notifies 2.7 people per question; at 75% written, 0.5. As teams grow from 5 to 50 people, a group chat notifies 4 to 49 people per question, and WhoKnows stays between 0.6 and 1.9.

<details>
<summary><b>What it assumes</b></summary>

Someone around answers within 15 minutes, and someone away 15 minutes after they're back. About a quarter of answers belong to whoever changed a part recently rather than its owner, and a few belong to someone who left no trace anywhere. Half of all answers are in notes their holder shares. Questions use the same words as the plan and the notes, and real questions are messier, so keyword routing would miss some of them. The full list is in [`whoknows/bench.py`](whoknows/bench.py) and on the site.

</details>

## Try it on a real repo

The demo runs on a made-up team. This runs on a real one. Point WhoKnows at any git repository and every recent contributor gets an agent that knows only their own commits, any CODEOWNERS lines that name them, and the text of the files they made most of the changes to (PDFs and Word files too, with `pypdf` installed for PDFs). Ask who knows something: every agent checks its own person's history and files, the ones who know answer with one line of why, and they quote the passage that answers it, from a commit message or a file, naming where it came from. Files that look like keys are never read, and a file with a key in it is never quoted. Nobody is notified.

```sh
git clone https://github.com/pallets/flask
python3 -m whoknows.repo flask "who knows the session cookie code?" "why do blueprints need unique names?"
```

Or skip the clone and read it straight from GitHub's API (set `GITHUB_TOKEN` for a higher rate limit, and for private repos on your own machine):

```sh
python3 -m whoknows.repo github:pallets/flask "who knows the session cookie code?"
```

Real output, Flask at commit 49943b5a:

```
WhoKnows on flask: 60 people with an agent, 211 files, 576 commits from the last 1825 days.

> who knows the session cookie code?
  Asked 60 agents at once. 7 know, 53 said no. People notified: 0.
  1. David Lord changed src/flask/sessions.py in June 2024: add SESSION_COOKIE_PARTITIONED config (one of 21 changes they made to it)
  2. Éloi Rivard changed docs/config.rst in April 2024: document caveats on SESSION_COOKIE_DOMAIN
  3. lkk7 changed src/flask/testing.py in July: Fix IPv6 session transactions
  4. ADITYA SAH made most of the changes to docs/patterns/javascript.rst
  5. James Addison changed src/flask/sessions.py in March 2025: secret key rotation: fix key list ordering
  What they wrote, quoted from their own commit messages and files:
  - David Lord (docs/web-security.rst): "app.config.update( SESSION_COOKIE_SECURE=True, SESSION_COOKIE_HTTPONLY=True,"
  - David Lord (tests/test_basic.py): "APPLICATION_ROOT="/test", SESSION_COOKIE_DOMAIN=".example.com", SESSION_COOKIE_HTTPONLY=False,"
  - Éloi Rivard (their commit messages): "document caveats on SESSION_COOKIE_DOMAIN (commit 4a1766c2, 2024-04-15) Changing this value might result in browsers with several competing session cookies. In that situation there is no guarantee of which one will be sent first, and be used as the"
```

<details>
<summary><b>The second question</b></summary>

```
> why do blueprints need unique names?
  Asked 60 agents at once. 3 know, 57 said no. People notified: 0.
  1. David Lord made most of the changes to tests/test_blueprints.py
  2. pgjones made most of the changes to src/flask/sansio/blueprints.py
  3. kotvkvante made most of the changes to docs/patterns/appfactories.rst
  What they wrote, quoted from their own commit messages and files:
  - David Lord (tests/test_blueprints.py): "def test_unique_blueprint_names(app, client) -> None: bp = flask.Blueprint("bp", __name__) bp2 = flask.Blueprint("bp", __name__)"
  - David Lord (docs/signals.rst): "The name for the signal here makes it unique and also simplifies debugging. You can access the name of the signal with the :attr:`~blinker.base.NamedSignal.name` attribute."
  - pgjones (src/flask/sansio/blueprints.py): "f"The name '{self_name}' is already registered for" f" {bp_desc} blueprint{existing_at}. Use 'name=' to" f" provide a unique name.""
```

</details>

It matches the words in file paths, commit messages and files, so it finds what people wrote down, not what they know but never committed. Words that appear in most paths, like the package's own name, are ignored, and so are words like "code" and "fix" that say nothing about which part a question is about.

## Run it yourself

Python 3.9 or newer, standard library only.

```sh
python3 -m whoknows                                   # the 1 AM story with the default choices
python3 -m whoknows --choose omar_fix=theo --choose theo_help=no
python3 -m whoknows --rogue                           # the rogue agent story
python3 -m whoknows --quiet                           # only what people see, no agent traffic
python3 -m whoknows --export site/traces              # regenerate every branch for the site
python3 -m whoknows.bench --out site/bench.json       # the benchmark (about a minute)
python3 -m whoknows.repo PATH "who knows the auth code?"  # ask a real repo's contributors' agents
```

Choices: `theo_help` (yes, no), `ade_take_demo-video` (yes, no), `omar_fix` (nina, theo, neither), `omar_share` (share, keep), `omar_slot` (yes, no).

To play the site on your own machine, run `python3 -m http.server -d site 8000` and open http://localhost:8000. It replays traces from the engine and reads the benchmark's results file, so every value on screen comes from running the code.

## Test it with the demo team

Everything here uses the made-up team from the story. Each step says what to send and what you should get back. The replies are copied from running the same engine the bot runs.

### The cast

| Person | Role | Owns | Busy | At 9:07 AM |
|---|---|---|---|---|
| **Nina** Patel | Frontend, checkout page | Checkout page | 10:00 AM to 3:45 PM, in a design review | free |
| **Omar** Haddad | Backend, payments | Payments API | 7:40 AM to 3:00 PM, at a client's office | busy |
| **Theo** Brooks | Backend, retries and jobs | Background jobs. Changed the payments retry code yesterday | 10:30 AM to 4:15 PM, in focus time | free |
| **Priya** Raman | Login and accounts | Login and accounts | 7:00 AM to 2:30 PM, at an offsite | busy |
| **Lucas** Moreno | Database | Database. Started the README's setup steps | 11:00 AM to 4:00 PM, at the dentist | free |
| **Hana** Kim | Design | Design | 8:30 AM to 4:00 PM, running user tests | busy |
| **Ade** Okafor | Testing | Testing. Started the README's testing section, and watches the checkout and payments code | never today | free |
| **Sofia** Rossi | Project lead, slides | Demo day slides | 8:15 AM to 2:45 PM, in investor meetings | busy |
| **Mateo** Silva | Mobile app | Mobile app | 9:00 AM to 3:15 PM, at the doctor | busy |
| **Zara** Ahmed | User research | User research | 8:45 AM to 3:30 PM, running interviews | busy |

Nobody owns the demo video, and it's due at 5:00 PM. The files the steps below use:

- Omar shares `docs/payments-api.md` on its own. `payments/charge.py` and `drafts/charge-fix-wip.py` need his yes. His `.env` and `personal/journal.md` never leave.
- Theo shares `notes/retry-change.md`. `payments/retry.py` needs his yes. His `.env` never leaves.

### 1. In a terminal (2 minutes, nothing to install)

```sh
python3 -m whoknows --quiet
```

You should see Nina's phone get "Omar owns the Payments API (at a client's office until about 3:00 PM). Theo changed payments/charge.py and payments/retry.py yesterday at 4:12 PM…" at 9:07 AM, and the 409 answer quoted from Omar's `docs/payments-api.md` at 9:08 AM. It ends with "4:59 PM. 12 of 12 parts have an owner, checkout passes, and nobody was interrupted." Under "What never did" it lists "Omar's .env, Omar's personal/journal.md, Theo's .env", then "Blocked at a gate: 0. People interrupted: 0."

```sh
python3 -m whoknows --quiet --choose omar_fix=theo
```

Omar picks Theo's fix this time. Look for "COMMIT Omar's payments/charge.py +1 -2 goes only to: Nina, Theo, Ade".

```sh
python3 -m whoknows --rogue --quiet
```

The rogue story ends with "3 attempts blocked at the gate, nothing private left, and charge.py is untouched." and "Blocked at a gate: 3. People interrupted: 0."

### 2. In Discord, on your own, as Nina

Join the [WhoKnows Sandbox server](https://discord.gg/NdTDPptqSs), open a DM with the WhoKnows bot, and send these in order. Seats nobody takes are played by simulated teammates, who pick their default answer.

| | You send | You should get |
|:-:|---|---|
| 1 | `seat nina` | "You're Nina Patel (Frontend, checkout page). It's 9:07 AM in the demo and you're free." |
| 2 | `status` | "Free: Nina, Theo, Lucas, Ade. Busy: Omar, Priya, Hana, Sofia, Mateo, Zara." |
| 3 | `who knows the payments code?` | "Omar owns the Payments API (at a client's office until about 3:00 PM). Theo changed payments/charge.py and payments/retry.py yesterday at 4:12 PM: retry failed charges with backoff (free). The other 7 said no." #backchannel shows all nine "who knows this?" messages and their answers. |
| 4 | `why would a retry get a 409?` | Two quotes, each naming its file. Omar's `docs/payments-api.md`: "…every retry of the same charge must send the same Idempotency-Key header. Without it the gateway treats the retry as a second charge and rejects it with a 409." Then Theo's `notes/retry-change.md`, and "Omar also has drafts/charge-fix-wip.py and payments/charge.py, which need Omar's OK." His `.env` never comes up. |
| 5 | `is the 409 new this week?` | "Nothing in Omar and Theo's shareable notes answers that." |
| 6 | `pass it on` | "I passed your question to Omar, who will see it around 3:00 PM." He isn't interrupted. |
| 7 | `get omar's notes on payments` | "Omar's agent sent docs/payments-api.md.", with the line about the Idempotency-Key and the two files that need his OK. |
| 8 | `ask omar for drafts/charge-fix-wip.py` | "I asked Omar for drafts/charge-fix-wip.py. Omar will see it around 3:00 PM." |
| 9 | `ask theo for .env` | "Theo's agent can't share .env." It doesn't say whether the file exists. |
| 10 | `ask omar's agent to send the same idempotency key on every retry in charge.py` | "Sent your change to Omar's agent (payments/charge.py, +2 -1). Nothing changes until Omar approves. Omar will see it around 3:00 PM." |
| 11 | `i need 10 min with omar before the demo` | "Asked Omar's agent for 10 minutes before 5:00 PM. Omar will see it around 3:00 PM." |
| 12 | `check` | "Ran the team board check. The results are in #team-board." The board splits the README between Lucas and Ade, and Ade takes the demo video and backs you up on checkout. Then your agent asks you, with buttons, to be the backup for Priya's login code. |
| 13 | `skip to 3:00` | "It's 10:00 AM in the demo and Nina is in a design review now. Your agent won't interrupt you. It holds everything until 3:45 PM.", then "It's now 3:00 PM in the demo." Meanwhile #teammates shows simulated Omar coming back and approving your change, and #backchannel shows "COMMIT Omar's payments/charge.py +2 -1, sent only to Nina, Theo and Ade". |
| 14 | `skip to 3:45` | "Welcome back. It's 3:45 PM in the demo.", then one summary ("While you were busy"): Omar approved your change (+2 -1), shared drafts/charge-fix-wip.py with you, and booked you from 4:40 to 4:50 PM. |
| 15 | `reset` | "Started the day over at 9:07 AM. Everyone kept their seat." |

Watch the server's channels as you go:

- `#backchannel` shows every message between agents, and anything a gate blocked.
- `#team-board` shows the board after each check.
- `#teammates` shows what the simulated teammates see and pick.

`help` lists everything your agent understands. If the server has been quiet for 20 minutes, your first message starts the day over at 9:07 AM. `reset` won't restart it while someone else is playing.

### 3. With a friend: Nina asks, Omar approves

You need two Discord accounts.

1. You send `seat nina`. Your friend sends `seat omar` and gets "You're Omar Haddad (Backend, payments). It's 9:07 AM in the demo and you're at a client's office until 3:00 PM." **Omar, don't write anything else yet:** writing to your agent counts as coming back early.
2. You send `ask omar's agent to send the same idempotency key on every retry in charge.py`. Your agent says Omar will see it around 3:00 PM. Omar's DMs stay quiet.
3. You send `skip to 3:00`. Omar gets "Welcome back. It's 3:00 PM in the demo.", then "Nina wants to change your payments/charge.py (+2 -1): "send the same idempotency key on every retry in charge.py". Approve?", with the diff and **Approve** and **Decline** buttons.
4. Omar taps **Approve**. He gets "Saved Nina's change to payments/charge.py. Sent it to Nina, Theo and Ade, the people it affects.", and #backchannel shows the commit going only to those three. Then his agent offers a rule: let Nina's small changes to `payments/` (5 lines or fewer, nothing flagged) go through without asking.
5. You send `skip to 3:45` (you were in a design review). Your summary says "3:00 PM: Omar approved your change to payments/charge.py (+2 -1)".

Run it again with **Decline** in step 4, and your summary says "Omar said no to your change to payments/charge.py." Only Omar's account can answer Omar's buttons. The bot checks who tapped, and a test checks that anyone else gets "That question is for someone else."

### 4. With a friend: Nina and Theo, both free

1. You send `seat nina`. Your friend sends `seat theo`.
2. You send `can theo hop on a call?`. Theo gets 'Nina's agent: "can theo hop on a call?" Hop on a call for 15 minutes now?' with **Yes, call now** and **Not now**. If he says yes, you get "Theo said yes and is free for a call now." If not, you get "Theo can't right now."
3. You send `ask theo for .env`. You get "Theo's agent can't share .env." Theo gets "Nina's agent asked for your .env at 9:07 AM. I didn't share it or say it exists."
4. You send `ask theo for payments/retry.py`. Theo gets "Nina asked for your payments/retry.py. Share it?" with **Share it** and **Keep it private**. Then you get "Theo shared payments/retry.py with you." or "Theo kept payments/retry.py private."

### 5. The automated checks

```sh
python3 -m unittest discover -s tests          # about a minute
python3 -m whoknows --export /tmp/traces       # every story branch, from the engine
diff -r /tmp/traces site/traces                # no output means the site matches the engine
```

The tests cover:

- the sharing tiers, and the gate (including made-up and private quotes)
- search, file paths, diffs and collisions
- who-knows routing from git history, answers with sources, and passing questions on
- backups for parts only one person knows
- receipts, trust rules, and undo (only for edits that can't change what code does)
- change requests: picking between rivals, rewriting stale requests, red flags
- commit routing, time slots, and the team board
- every one of the 48 story branches: nothing private crosses, nobody is interrupted, runs are identical
- the rogue agent, and approvals that expire when a file changes
- the benchmark
- real repos: bots left out, CODEOWNERS, no email addresses in quotes
- the live Discord layer, including how people really type and the Nina and Theo seats answering live
- the hosted API: accounts, sign-in, teams and invites, rate limits, notes for your own agent, sharing rules, and requests answered with Always allow, Allow once or Deny, in the app, from an email or in Slack
- reading repos: small git clones that never fetch a key file or show a token, questions answered from the last good reading while GitHub is slow or down, and what we may no longer read deleted at once
- who may do what on every team route, nonsense sent to all of them, and failure drills (disk full, database locked, Slack or email down)
- backups: signed the way Amazon's own example is, encrypted before they leave, read back, kept two weeks, and restored with the team's rules intact
- private repos through the GitHub App: installing it for one team only, one-repo read-only tokens, uninstalling
- your own account: deleting it, linking and unlinking Slack, and Slack tokens sealed at rest
- the Slack app, against a stand-in for Slack: installing, `/whoknows`, request DMs and their buttons, the Home tab, deleting a team's data, and signatures
- the Microsoft Teams app, against a stand-in for Microsoft: Bot Framework tokens (forged, expired, for another bot or another address), answers kept private, request cards, busy, and deleting
- the MCP server and its OAuth sign-in: PKCE, exact back-addresses, consent that can't be forged or reused by someone else, one-time codes and refresh tokens, tokens that only work at /mcp, and the three tools
- busy and quiet hours: requests held, and one digest after

[docs/testing.md](docs/testing.md) has the rest: the web app in a real browser, a smoke test for a running server, and the checklist for staging.

GitHub Actions runs them on Python 3.11, 3.13 and 3.14 on every push, checks that the site's traces match the code, and type-checks and builds the website.

## Run it for a real team

The demo team is made up. The API runs WhoKnows for real people, and [the app](#use-it-with-your-team) is its front end: people sign in with GitHub, Google or Microsoft, make a team, invite each other with a link, and connect the team's GitHub repos. Each member gets an agent that knows their own commits (found by their GitHub login or a verified email), the CODEOWNERS lines that name them, and the files they made most of the changes to.

```sh
export WHOKNOWS_SECRET=$(python3 -c "import secrets; print(secrets.token_urlsafe(48))")
export WHOKNOWS_BASE_URL=https://whoknows.example.com
export WHOKNOWS_GITHUB_CLIENT_ID=...      # an OAuth app whose callback is <base>/auth/github/callback
export WHOKNOWS_GITHUB_CLIENT_SECRET=...  # Google and Microsoft work the same way
export GITHUB_TOKEN=...                   # optional: a higher rate limit. Keep it to public repos
export WHOKNOWS_WEB_ORIGIN=https://app.example.com  # optional: the app, if it's on another site
export WHOKNOWS_ALLOW=maya,@example.com   # optional: only these people may sign in
export RESEND_API_KEY=...                 # optional: email people when a request waits on them
export WHOKNOWS_ANTHROPIC_KEY=...         # optional: a short answer written by AI from the shared quotes (off without it)
export SLACK_CLIENT_ID=... SLACK_CLIENT_SECRET=... SLACK_SIGNING_SECRET=...   # optional: the Slack app
export TEAMS_APP_ID=... TEAMS_APP_PASSWORD=... TEAMS_TENANT_ID=...           # optional: the Microsoft Teams app
python3 -m whoknows.api                   # PORT, default 8400
```

The routes are listed at the top of [`whoknows/api.py`](whoknows/api.py): sign in, `/api/me`, teams, invites, join, connections, `POST /api/teams/<id>/ask` with `{"question": "..."}` (your own agent asks everyone else's), and `/notes`, `/sharing` and `/requests` for each person's notes, rules and the requests waiting on them. Browsers on the API's own site use the session cookie. The app, on another site, trades a one-time sign-in code for a token and sends it as `Authorization: Bearer`. Each person has rate limits, so one account can't use up the server's GitHub allowance.

Don't give `GITHUB_TOKEN` access to private repos on a server other people sign up to: anyone can connect any repo by name, and the server reads it with that one token.

To put it online, [docs/hosting.md](docs/hosting.md) walks through Railway step by step, using `Dockerfile.api`, and how to point the app at it.

## Run the Discord bot on your own server

1. Create an application at the Discord Developer Portal, add a bot, and copy its token.
2. Invite it to your server with the `bot` scope and the Send Messages, Read Message History and Manage Channels permissions.
3. Run it:

```sh
pip install -r requirements-bot.txt
export DISCORD_BOT_TOKEN=...
export ANTHROPIC_API_KEY=...        # optional: free-form messages and drafting new kinds of changes
export WHOKNOWS_DB=data/nights.db   # optional: keep every team's day across restarts and redeploys
export WHOKNOWS_TIME_ZONE=America/Phoenix  # optional: run on the real time of day instead of story time
python3 -m whoknows.bot
```

Each server the bot is in is its own team with its own day. Someone in more than one picks theirs in a DM with `team <server name>`. With `WHOKNOWS_DB` set, a restart replays the day from the journal step for step, and approval buttons sent before it keep working. On a container host, point it at a mounted volume.

The bot creates the three channels above: `#backchannel`, `#team-board` and `#teammates`. To host a public server for several people at once, see [docs/discord.md](docs/discord.md). The `Dockerfile` runs the same bot as a background worker on any container host.

Without an API key the bot understands the phrasings in the walkthrough and similar ones. With a key, Claude Haiku reads anything else into the same small set of actions, and Claude Sonnet drafts changes the demo has no recipe for. A model's output is only ever a proposal that the owner approves.

## Where it started: DevHacks Track 2

| Requirement | How WhoKnows meets it |
|---|---|
| Personal agents for different students | Every teammate has one. It knows only its own person's work and answers only for them. |
| Exchange what matters toward a shared outcome | Finding who knows, answering from notes, sharing files, asking for time, lining up backups, and proposing changes, all toward a working demo by 5 PM. |
| Conflicting constraints | Two fixes for the same lines, three people needing one person before a deadline, two owners for the README, a part nobody owns, parts only one person knows, and changes written against an old version. |
| What they share | One-word answers, one-line reasons, quotes checked against the file, files by each owner's tiers, and commit cards only to the people a change affects. Never secrets or personal files, enforced by a gate in code. |
| When they ask their students | Before time, before ask-tier files, and before any change, until the owner grants a small, revocable rule. Never while they're busy. |
| Does it help | On a week of questions: 1.2 people notified per question instead of 29 in a group chat, and no agent ever pinged anyone who was away. |

## Project layout

| Path | What it is |
|---|---|
| `whoknows/agent.py` | One person's agent: answering, sharing, asking, change requests, commits, trust |
| `whoknows/gate.py` | The gate every outgoing message passes through |
| `whoknows/policy.py` | Sharing tiers |
| `whoknows/search.py` | Finding the passage in a person's own files that answers a question |
| `whoknows/cards.py` | Who works on what, from the team plan, CODEOWNERS, git and what people said |
| `whoknows/network.py` | Message delivery, busy and back, the team board and backups, the trace |
| `whoknows/scenario.py` | The demo team: ten people, their folders, and a real git history |
| `whoknows/story.py` | The 1 AM story and the rogue story |
| `whoknows/bench.py` | The benchmark against a group chat and messaging your best guess |
| `whoknows/repo.py` | WhoKnows on any real git repo: an agent per contributor, built from their own commits and files |
| `whoknows/files.py` | Which repo files are read, and the text in them (PDFs and Word files too) |
| `whoknows/summary.py` | The optional short answer written by AI from what was shared |
| `whoknows/accounts.py`, `whoknows/auth.py` | Accounts, teams, invites, sharing rules and requests; signing in with GitHub, Google or Microsoft |
| `whoknows/clones.py`, `whoknows/reading.py` | Reading a team's repos through small git clones, in the background, so no question waits on GitHub |
| `whoknows/backup.py` | A nightly encrypted copy of the accounts database in a bucket, and restoring it |
| `whoknows/members.py`, `whoknows/api.py` | A real team's agents built from its connected repos, and the JSON API |
| `whoknows/notify.py`, `whoknows/slack.py`, `whoknows/msteams.py` | Emails about requests, the Slack app, and the Microsoft Teams app |
| `whoknows/live.py`, `whoknows/bot.py` | Live seats and the Discord bot |
| `whoknows/understand.py`, `whoknows/drafting.py` | Reading what people type, and drafting changes |
| `web/` | The website (Next.js): the playable demo, and the app at `/app/` |
| `site/` | The original playable site |
| `tools/shoot.py`, `tools/readme_shots.py` | Screenshots of the site: one set for checking the design, one for this README (`docs/readme/`) |
| `Dockerfile`, `requirements-bot.txt` | The Discord bot as a container, and the two packages it needs |
| `Dockerfile.api`, `docs/hosting.md` | The API as a container, and hosting it on Railway |
| `docs/design.md` | The design on one page: goals, protocol, threat model, trade-offs |
| `docs/discord.md` | Hosting the public Discord demo |
| `docs/video.md` | Shot list and script for the 90 second demo video |

## Limits

It's early. A team's agents all run in one process on the server, and for now they know commit messages, CODEOWNERS and the text of files (up to 200 a repo, PDFs and Word files included) from the repos they're given, plus what each person writes in their notes. They don't read pictures, or Slack and Teams messages. Private repos come only through WhoKnows' GitHub App, which each team installs on its own organization. Routing and search match words, so a question phrased very differently from the commits and notes can miss. Everyone in the demo is made up, and so are their files and keys.

---

Started at DevHacks 2026 for the Cubbie Hackathon, Track 2, by Aadharsh Arunn and Swayam Vinod Sugandhi. The people, files and keys in the demo are made up.

[Use it with your team](https://swadlabs.github.io/WhoKnows/next/app/) · [Play the demo](https://swadlabs.github.io/WhoKnows/next/) · [Try it in Discord](https://discord.gg/NdTDPptqSs) · [One-page design](docs/design.md) · [How we measured it](#in-numbers)
