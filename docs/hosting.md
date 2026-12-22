# Hosting the WhoKnows API

The website is static and lives on GitHub Pages. The API is a server that has
to stay running and keep a small database, so it needs a host with a
persistent disk. These steps use Railway. The same `Dockerfile.api` runs on
any container host with a volume (Fly.io, Render's paid plans, a VPS).

It takes about 15 minutes. You'll need a Railway account and a GitHub account
that can see this repo.

## 1. Deploy the container

1. On Railway: **New Project → Deploy from GitHub repo →** pick `WhoKnows`.
2. Open the new service's **Variables** and add `RAILWAY_DOCKERFILE_PATH` =
   `Dockerfile.api`. Without it Railway builds the root `Dockerfile`, which is
   the Discord bot.
3. **Settings → Volumes → Add volume**, mounted at `/data`. That's where the
   accounts database lives (`WHOKNOWS_ACCOUNTS_DB=/data/accounts.db` is set in
   the Dockerfile). Without a volume, every redeploy forgets every account.
4. **Settings → Networking → Generate Domain**, port `8400`. You get an
   address like `whoknows-api-production.up.railway.app`. Copy it; the next
   step needs it.
5. **Settings → Deploy → Healthcheck Path:** `/api/health`.

The first deploy fails until step 3 of the next section is done. That's the
server refusing to start without a secret, which is what it should do.

## 2. Make a GitHub sign-in app

1. On GitHub: **Settings → Developer settings → OAuth Apps → New OAuth App.**
2. **Homepage URL:** `https://<your domain>`
3. **Authorization callback URL:** `https://<your domain>/auth/github/callback`
4. Create it, then **Generate a new client secret.** Copy the client ID and
   the secret. The secret is shown once.

Google and Microsoft work the same way, with callbacks at
`/auth/google/callback` and `/auth/microsoft/callback`. GitHub alone is enough
to start, and it's the one that matches people to their commits.

## 3. Set the variables

Back in the Railway service's **Variables**:

| Variable | Value |
|---|---|
| `PORT` | `8400`. Railway sets its own `PORT` (8080) otherwise, and the domain from step 1 points at 8400, so every request is a 502 |
| `WHOKNOWS_SECRET` | 48+ random characters you make yourself: `openssl rand -hex 32`. WhoKnows signs its own cookies with it |
| `WHOKNOWS_BASE_URL` | `https://<your domain>`, with the `https://` and no trailing slash. The server won't start without the `https://`, because GitHub couldn't send anyone back |
| `WHOKNOWS_GITHUB_CLIENT_ID` | from step 2 |
| `WHOKNOWS_GITHUB_CLIENT_SECRET` | from step 2. It comes from GitHub, not from `openssl`: GitHub turns down anything else |
| `GITHUB_TOKEN` | a fine-grained token that can only read public repos (see below) |
| `WHOKNOWS_ALLOW` | optional: who may sign in, as GitHub logins, emails and `@domains`, separated by commas. Leave it out and anyone can sign up |
| `WHOKNOWS_WEB_ORIGIN` | optional: the web app's address, like `https://app.example.com`, if it's on another site (see below) |
| `RESEND_API_KEY` | optional: emails people when a request waits on them (see below). Without it the emails go to the log |
| `WHOKNOWS_ANTHROPIC_KEY` | optional: an Anthropic API key, for a short answer written by AI from the quotes each answer shares (never from what's held back). Off without it. Turning it on sends those quotes to Anthropic, which the privacy page says |
| `WHOKNOWS_PRIVACY_URL` | optional: your privacy page, linked from the one-time notice about what's changing (whoknows/notice.py). Defaults to WhoKnows' own |
| `WHOKNOWS_ANTHROPIC_MODEL` | optional: which model writes them (default `claude-haiku-5-5`) |
| `WHOKNOWS_MAIL_FROM` | optional: who the emails are from, like `WhoKnows <whoknows@yourdomain.com>` |
| `WHOKNOWS_APP_URL` | optional: the app's page, like `https://swadlabs.github.io/WhoKnows/next/app/`, so `/whoknows link` in Slack can send people there |
| `WHOKNOWS_GH_APP_*` (six) | optional: private repos through WhoKnows' GitHub App ([docs/github-app.md](github-app.md)) |
| `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET`, `SLACK_SIGNING_SECRET` | optional: the Slack app, from its Basic Information page ([docs/slack.md](slack.md)) |
| (nothing) | the MCP server for AI apps is always on, at `<WHOKNOWS_BASE_URL>/mcp` ([docs/mcp.md](mcp.md)) |
| `TEAMS_APP_ID`, `TEAMS_APP_PASSWORD`, `TEAMS_TENANT_ID` | optional: the Microsoft Teams app, from its Azure Bot ([docs/teams.md](teams.md)) |

Railway redeploys when variables change. Never commit any of these to the repo.

**Set `GITHUB_TOKEN`, and keep it to public repos.** The server reads repos
through small git clones, which need no token for public ones. It still asks
GitHub's API two things: how big the files are, once when a repo has new
commits, and which GitHub account a commit address belongs to, once per
address. Without a token GitHub allows 60 of those requests an hour; with one
it's 5,000. Make one at GitHub → Settings → Developer settings → Personal
access tokens (fine-grained), with **Public repositories** access and no other
permissions.

Don't give it private repos. Anyone who signs up can make a team and connect
any repo by name. Private repos come only through each team's own install of
the GitHub App ([docs/github-app.md](github-app.md)).

The token expires on the date you picked. Answers keep working when it does,
but new files aren't read and new commit addresses aren't matched to people.
The log says so: make a new one and update the variable.

## 4. Check it

- `https://<your domain>/api/health` answers `{"ok": true}`.
- `https://<your domain>/api/signin` lists GitHub.
- `https://<your domain>/auth/github/start?next=/api/me` takes you to GitHub
  and back, and shows your new WhoKnows account.

There are no app screens yet, so that JSON is the whole experience for now.
The routes the app will use are at the top of `whoknows/api.py`.

## What keeps it from being used up

Each person may only do so much in a while: 30 questions in 10 minutes, 5 new
teams a day, 20 invites and 20 repo changes an hour, and 10 tries at an
invite code in 10 minutes. Past that they get a 429 that says when to try
again. The numbers are `LIMITS` in `whoknows/api.py`. They're kept in memory,
so a restart resets them.

That stops one account from spending the GitHub token's allowance or the
hosting budget. It doesn't stop someone making many GitHub accounts; if that
happens, set `WHOKNOWS_ALLOW` until it passes.

## When the web app is on another site

A browser won't send this site's cookie from a page on another site (the
web app on GitHub Pages, say), and loosening that would let any site act as
whoever's signed in. Instead, set `WHOKNOWS_WEB_ORIGIN` to the web app's
address. Then:

1. The web app sends people to
   `https://<your domain>/auth/github/start?next=<a page of the web app>`.
2. They come back to that page with `?wk_code=...`, a one-time code that's
   good for a minute.
3. The page sends `POST /api/session` with `{"code": "..."}` and gets
   `{"token": "..."}` back.
4. Every call after that carries `Authorization: Bearer <token>`.

Only that one origin may read the API's answers, and never with cookies.
GitHub Pages puts all of an account's sites on one origin
(`https://<name>.github.io`), so every page there counts as the web app. A
custom domain for the web app avoids that.

The site in `web/` already does all of this at `/app/`. To turn it on:

1. On Railway, set `WHOKNOWS_WEB_ORIGIN` to `https://swadlabs.github.io`
   (just the origin, no path).
2. In the GitHub repo, **Settings → Secrets and variables → Actions →
   Variables**, add `WHOKNOWS_API_URL` = `https://<your domain>`. The site's
   build reads it, so the next deploy of the site has a working `/app/`.

## Emails about requests

When someone's agent asks them first, they get one email per request with the
words and three links: Always allow, Allow once, Deny. A link opens a page on
the API with one button, so a mail scanner opening links answers nothing.
People can turn the emails off in the app, under Your agent.

1. Make an account at [resend.com](https://resend.com) (the free plan is
   plenty to start).
2. **Domains → Add domain**, and add the DNS records it shows where your
   domain is registered. Until that's verified, Resend only delivers to your
   own address, from `onboarding@resend.dev`.
3. **API Keys → Create API key**, with sending access only.
4. In Railway's **Variables**, set `RESEND_API_KEY` to it and
   `WHOKNOWS_MAIL_FROM` to an address on the verified domain.

The server's log says at start which it's using. A failed send is logged and
loses nothing: the request still waits in the app.

## Cost

Railway bills a plan fee plus what the service uses. Check
[railway.com/pricing](https://railway.com/pricing) for the current numbers.
At the time of writing:

- **Free** ($0, no card): $1 of usage a month, one 0.5 GB volume, and the
  service sleeps after 5 to 10 minutes with no traffic and wakes on the next
  request. When the $1 runs out the service stops until next month, and the
  volume is kept. New accounts get a 30-day trial with more first.
- **Hobby** ($5 a month, $5 of usage included): no sleeping, custom domains,
  volumes at $0.15 per GB a month.

The API runs fine on Free. The catch is waking up: a team's agents live in
memory, so the first question after the service wakes rebuilds them from
GitHub, which takes a few seconds, and then it's fast again. Accounts,
teams and sessions are on the volume, so nobody is signed out by a sleep.

The Discord bot is different: it keeps a connection open to Discord, so it
never sleeps and would use up the Free plan's $1. Keep it off the Free plan.

## Backups

Everything that can't be rebuilt is in `/data/accounts.db`: accounts, teams,
invites and which repos are connected. The clones are in the container's own
temporary folder, not on the volume, so no repo's history is in a backup. Agents are rebuilt from the connected repos, so
they need no backup.

Without a backup, losing the volume loses all of it. There are two kinds, and
the first one matters more, because Railway's snapshots go away with the
volume they're of.

**A nightly copy in a bucket.** The server copies the database, encrypts it
with a key made from `WHOKNOWS_SECRET`, uploads it, and reads it back to make
sure. Copies are kept 14 days. With Cloudflare R2:

1. In the Cloudflare dashboard, open **R2** and create a bucket named
   `whoknows-backups`. Leave public access off. Check the free tier's current
   limits when you sign up; this is a few MB.
2. **Manage R2 API tokens → Create**: permission **Object Read & Write**, for
   that bucket only. You get an access key ID and a secret, shown once.
3. In Railway's **Variables**, add:

   | Variable | Value |
   |---|---|
   | `WHOKNOWS_BACKUP_URL` | `https://<account id>.r2.cloudflarestorage.com` |
   | `WHOKNOWS_BACKUP_BUCKET` | `whoknows-backups` |
   | `WHOKNOWS_BACKUP_KEY_ID` | from step 2 |
   | `WHOKNOWS_BACKUP_KEY_SECRET` | from step 2 |

4. **Save `WHOKNOWS_SECRET` in a password manager.** Nothing opens a backup
   without it, and if the server is lost, so is its copy.
5. In `web/lib/legal.ts`, set `backupDays` to `"14"` and `updated` to today.
   The privacy page says there are no backups until you do.

The log says `Backed up the database` within a minute or two of the deploy.
`/api/health` then has `"backup": "ok"`, or `"late"` when the newest copy is
more than 36 hours old.

**Try a restore before you need one.** From a machine with the same five
variables set (`WHOKNOWS_SECRET` too):

```bash
python3 -m whoknows.backup check                  # opens the newest copy and counts what's in it
python3 -m whoknows.backup list
python3 -m whoknows.backup restore restored.db    # never writes over a file that exists
```

To put one back for real: stop the service, restore to a new file on the
volume, set `WHOKNOWS_ACCOUNTS_DB` to it, and start again. Anyone who deleted
their account after that copy was made is in it again, so delete them again.

**Railway's snapshots.** In the service's **Backups** tab, pick a daily
schedule if your plan offers it. They're quick to go back to after a mistake.
