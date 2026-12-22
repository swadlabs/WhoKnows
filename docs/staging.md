# A staging copy

Staging is a second copy of the API that only test accounts can use, so sign-in,
Slack, private repos and email can be tried for real without touching anyone's
data. Aadharsh owns it. It costs nothing to $5 a month on Railway.

Never put a secret in the repo, an issue or a chat. They go in Railway's
**Variables**, and `WHOKNOWS_SECRET` also in a password manager.

## 1. The server

1. In Railway, open the WhoKnows project (ask Swayam for an invite if it's in
   his account) and add an environment called `staging`, copied from
   production. In your own account instead, follow
   [hosting.md](hosting.md) from step 1 in a new project.
2. Give it **its own volume** at `/data` and **its own domain**. Check that
   it isn't production's volume before going on.
3. Give it its own variables. A copied environment starts with production's,
   so replace every one of these:

   | Variable | Staging's value |
   |---|---|
   | `WHOKNOWS_SECRET` | a new one: `openssl rand -hex 32` |
   | `WHOKNOWS_BASE_URL` | `https://<staging domain>` |
   | `WHOKNOWS_GITHUB_CLIENT_ID`, `WHOKNOWS_GITHUB_CLIENT_SECRET` | from step 2 below |
   | `WHOKNOWS_ALLOW` | the test accounts' GitHub logins, separated by commas |
   | `GITHUB_TOKEN` | its own token, public repos only |
   | `WHOKNOWS_BACKUP_BUCKET` | a different bucket, `whoknows-backups-staging`, or remove all four |
   | `SLACK_*`, `TEAMS_*`, `WHOKNOWS_GH_APP_*`, `RESEND_API_KEY` | remove until you get to them |

4. Set the environment to deploy the branch you want to try.

## 2. Test sign-in

GitHub → **Settings → Developer settings → OAuth Apps → New OAuth App**. The
callback is `https://<staging domain>/auth/github/callback`. Google and
Microsoft can wait.

You need two test accounts. Yours can be one; the second can be a teammate, or
an extra GitHub account made for testing.

## 3. A test organization

Make a free GitHub organization with two small repos, one public and one
private. In each, commit something as each test account, and add a
`CODEOWNERS` file, a README, a PDF and a `.docx`.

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
python3 tools/smoke.py https://<staging domain> --repo <test org>/<public repo> --ask "who knows <something account B committed>?"
```

Then go through the checklist in [testing.md](testing.md).
