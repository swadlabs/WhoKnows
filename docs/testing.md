# Testing WhoKnows

## On your machine, and on every push

```bash
python3 -m unittest discover -s tests                 # the engine, the API and every integration, against stand-ins
python3 -m whoknows --export /tmp/traces && diff -r /tmp/traces site/traces
python3 tools/webapp_check.py                         # the web app in a real browser (its first lines say how to set up)
```

Where to look for what:

| What | Where |
|---|---|
| Every team route, for someone signed out and someone not on the team. A new route that isn't listed fails | `tests/test_access.py` |
| Nonsense sent to every route, to `/mcp` and to `/oauth` | `tests/test_access.py`, `tests/test_mcp.py` |
| GitHub slow, down, or no longer letting us in | `tests/test_reading.py` |
| Disk full, database locked, AI down, Slack or email down, a restart halfway | `tests/test_drills.py` |
| Backups made, read back, restored, kept two weeks | `tests/test_backup.py` |
| Who gets named and how sure it says it is, and on real repos: how often that's right | `tests/test_ranking.py`, `tools/eval_routing.py` ([routing.md](routing.md)) |
| "Was this the right person?": what's kept, who may say, and what it changes | `tests/test_votes.py`, `tools/eval_routing.py --votes` |
| Private files, keys and held quotes staying put | `tests/test_gate_leaks.py`, `tests/test_members.py` |

## On staging

[staging.md](staging.md) sets it up. Start with `tools/smoke.py`, then go
through these by hand. They need real accounts, so no script covers them.

- [ ] **GitHub sign-in**: sign in, sign out, and decline on GitHub's page (a plain message, not an error page).
- [ ] **Someone not in `WHOKNOWS_ALLOW`** gets "invite-only".
- [ ] **Your agent** shows about as many commits as GitHub's Contributors page for the last two years.
- [ ] **Private repo**: install the GitHub App, connect the repo, ask. Then take the repo out of the
      installation: within 15 minutes, answers stop using it and the Team tab says why.
- [ ] **Uninstall the GitHub App**: the private repo is gone from the team at once.
- [ ] **Slack**: install, `/whoknows` answers, a request arrives as a DM and each of the three buttons works, the
      Home tab's settings stick, `link` joins the accounts, and uninstalling forgets the workspace.
- [ ] **"Was this the right person?"** in the web app, Slack and Teams: Yes, No and picking someone, then ask again.
      It shows up from the day in the notice, a week after the first deploy with it.
- [ ] **Microsoft Teams**: the same, and an answer asked in a channel is seen only by whoever asked.
- [ ] **An AI app**: add `<staging>/mcp` as a connector in Claude, sign in, ask, then disconnect it under Your
      account and see it refused.
- [ ] **Email**: a request sends one email, its link works once, busy holds it, and the digest comes after.
- [ ] **Backups**: `python3 -m whoknows.backup check` opens last night's copy.
- [ ] **A deploy in the middle of all this**: the next question still answers in a few seconds.

## Runs

Newest first.

| Date | What | On | Result |
|---|---|---|---|
| 2026-12-24 | `tools/webapp_check.py` at 1440 and 390, with axe, now with voting | local server | Passed |
| 2026-12-22 | `tools/smoke.py` with the real `swadlabs/WhoKnows` repo | local server | Passed. First question 3.5 s, second 0.03 s |
| 2026-12-22 | `tools/webapp_check.py` at 1440 and 390, with axe | local server | Passed, after fixing the contrast of error messages |
| 2026-12-22 | Load: 5 teams of 6 on two real repos, a question from each person every 2 s for 40 s, repos read again halfway | local server, 2 cores | No errors. Median under 0.1 s, p95 about 2 s (each person's first question), 475 MB. An earlier run dropped 1 connection in 560, which is how the 5-connection queue was found |
| 2026-12-22 | Backup, list, check and restore | a local S3 server | Passed |
