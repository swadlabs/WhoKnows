# A staging copy

Staging is a second copy of the API that only test accounts can use, so sign-in,
Slack, private repos and email can be tried for real without touching anyone's
data. Aadharsh owns it. It costs nothing to $5 a month on Railway.

Never put a secret in the repo, an issue or a chat. They go in Railway's
**Variables**, and `WHOKNOWS_SECRET` also in a password manager.

## 1. The server

1. In your own Railway account, make a **new project** and follow
   [hosting.md](hosting.md) from step 1, with the branch you want to try. Its
   own project can't touch production: nothing is copied, so there's no
   production secret or volume to forget about.
2. Give it these variables:

   | Variable | Staging's value |
   |---|---|
   | `RAILWAY_DOCKERFILE_PATH` | `Dockerfile.api` |
   | `PORT` | `8400` |
   | `WHOKNOWS_SECRET` | a new one: `openssl rand -hex 32` |
   | `WHOKNOWS_BASE_URL` | `https://<staging domain>` |
   | `WHOKNOWS_GITHUB_CLIENT_ID`, `WHOKNOWS_GITHUB_CLIENT_SECRET` | from step 2 below |
   | `WHOKNOWS_ALLOW` | the test accounts' GitHub logins, separated by commas |
   | `GITHUB_TOKEN` | its own token, public repos only |

   Backups, Slack, Teams, private repos and email stay off until you get to
   them. Backups need a different bucket, `whoknows-backups-staging`.
3. Check it: `python3 tools/staging.py check https://<staging domain>`. It
   needs no account, and says so if anything still points at production.

An environment in the production project works too, but a duplicated one starts
with production's variables. Railway holds it until you press **Deploy**:
before you do, replace every variable above, remove `WHOKNOWS_BACKUP_*`,
`SLACK_*`, `TEAMS_*`, `WHOKNOWS_GH_APP_*` and `RESEND_API_KEY`, and check it
has its own volume.

### The web app

The app at `/next/app/` only talks to production, because the API's address is
built in. The checklist needs one for staging: build `web/` with
`NEXT_PUBLIC_API_URL=https://<staging domain>`, put `web/out` on any static
host, and set `WHOKNOWS_WEB_ORIGIN` to that site's origin and
`WHOKNOWS_APP_URL` to its `/app/` page.

## 2. Test sign-in

GitHub → **Settings → Developer settings → OAuth Apps → New OAuth App**. The
callback is `https://<staging domain>/auth/github/callback`. Google and
Microsoft can wait.

You need two test accounts. Yours can be one; the second can be a teammate, or
an extra GitHub account made for testing.

## 3. A test organization

Make a free GitHub organization with two empty repos: `staging-public`
(public) and `staging-private` (private). Then make what goes in them, with
commits by both test accounts, a `CODEOWNERS` file, a README, a PDF and a
`.docx` in each:

```bash
python3 tools/staging.py repos /tmp/staging --org <test org> --a <login>:<id> --b <login>:<id>
```

It prints how to push them and what to ask. A login's id is at
`https://api.github.com/users/<login>`.

For the private one, make a second GitHub App for staging, following
[github-app.md](github-app.md) with the staging domain in its addresses, and
install it on the test organization.

## 4. Slack, then Teams

Make a free Slack workspace and install a second Slack app from the manifest
in [slack.md](slack.md), with the staging domain in its addresses. Microsoft
Teams goes last: it needs a tenant where you may add your own apps
([teams.md](teams.md)).

## 5. Try it

```bash
export SMOKE_TOKEN_A=... SMOKE_TOKEN_B=...    # python3 tools/smoke.py --help says how to get them
python3 tools/smoke.py https://<staging domain> --repo <test org>/staging-public --ask "who knows the login page?"
```

Then go through the checklist in [testing.md](testing.md).
