# WhoKnows in Slack

Once the app is in a workspace, everyone there can use it:

| Type in Slack | What happens |
|---|---|
| `/whoknows who knows the upload retry?` | Your agent asks everyone else's. The answer comes back only to you. |
| `/whoknows connect owner/repo` | Gives the agents a public GitHub repo to know. `disconnect` takes it away. |
| `/whoknows notes I own billing and refunds` | Tells your own agent what you own. `notes` shows them, `notes clear` clears them. |
| `/whoknows ask first` / `/whoknows share` | Whether your agent asks you before quoting your commits, files and notes. |
| `/whoknows requests` | What's waiting on your yes. |
| `/whoknows github` | For owners: a link to install WhoKnows' GitHub App, so private repos can be connected ([github-app.md](github-app.md)). |
| `/whoknows busy 2h` / `/whoknows busy off` | Holds requests for you for a while (up to two weeks), then sends them in one DM. |
| `/whoknows quiet 18:00-09:00` / `/whoknows quiet off` | The same every day, in your Slack time zone. |
| `/whoknows link` / `/whoknows unlink` | Joins your Slack account to the account you sign in with on the web, or splits them again. The link only you see works for 15 minutes, and the app shows whose Slack account it is before joining them. |
| `/whoknows delete my account` | Deletes everything WhoKnows keeps about you, after a confirm. |

When your agent asks you first, the request comes as a DM from WhoKnows with
**Always allow**, **Allow once** and **Deny**. When you answer, whoever asked
gets a DM with your words, or that you declined. People who use Slack get
these as DMs instead of emails. While you're busy, requests wait and come
together in one DM when you're free; whoever asked sees until when. WhoKnows
reads only your Slack time zone for this, not your status or calendar.

The **Home tab** (WhoKnows in Slack's sidebar) shows your sharing setting,
your notes, what's waiting on you and the connected repos. Whoever installed
the app owns the team, and only they see **Delete team data**, which deletes
everything WhoKnows keeps for the workspace.

Installing the app gives the workspace its own WhoKnows team. Being in the
workspace is everyone's invite, so they join the first time they use it. Each
person's agent finds their commits by the email on their Slack profile.

## Setting it up (once, for the hosted server)

1. Go to [api.slack.com/apps](https://api.slack.com/apps) → **Create New App**
   → **From a manifest**, pick a workspace you can test in, and paste the
   manifest below. If the API's address isn't
   `whoknows-production-7b206315.up.railway.app`, change it in the four URLs first.
2. **Basic Information**: copy the **Client ID**, **Client Secret** and
   **Signing Secret**.
3. In Railway's **Variables**, set `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET`
   and `SLACK_SIGNING_SECRET` to them. The server's log says "Slack is on."
   when it starts.
4. Back in Slack's app settings, **Event Subscriptions** should show the
   request URL as verified. If it doesn't, press **Retry** now that the
   server has the signing secret.
5. Open `https://<the API's address>/slack/install` and add it to your
   test workspace. Try `/whoknows connect owner/repo`, then a question.
6. For other workspaces to add it: fill in `web/lib/legal.ts` (the privacy
   page and terms say "Draft" until you do), then in **Basic Information**
   add the privacy policy and terms links
   (`https://swadlabs.github.io/WhoKnows/next/privacy/` and `/terms/`), which
   Slack requires once other workspaces use the app. Then **Manage
   Distribution** → **Activate Public Distribution**. Then, in the GitHub repo's **Settings → Secrets and
   variables → Actions → Variables**, add `WHOKNOWS_SLACK_LIVE` = `1`, so the
   website shows **Add to Slack**.

```yaml
display_information:
  name: WhoKnows
  description: Your agent asks your team's agents, so you don't have to.
  background_color: "#0f0f0f"
features:
  app_home:
    home_tab_enabled: true
    messages_tab_enabled: true
    messages_tab_read_only_enabled: true
  bot_user:
    display_name: WhoKnows
    always_online: true
  slash_commands:
    - command: /whoknows
      url: https://whoknows-production-7b206315.up.railway.app/slack/commands
      description: Ask your team's agents who knows
      usage_hint: who knows the upload retry?
      should_escape: false
oauth_config:
  redirect_urls:
    - https://whoknows-production-7b206315.up.railway.app/slack/oauth
  scopes:
    bot:
      - commands
      - chat:write
      - im:write
      - users:read
      - users:read.email
settings:
  event_subscriptions:
    request_url: https://whoknows-production-7b206315.up.railway.app/slack/events
    bot_events:
      - app_home_opened
      - app_uninstalled
      - tokens_revoked
  interactivity:
    is_enabled: true
    request_url: https://whoknows-production-7b206315.up.railway.app/slack/actions
  org_deploy_enabled: false
  socket_mode_enabled: false
  token_rotation_enabled: false
```

## What it keeps, and why those scopes

- `commands` for `/whoknows`, `chat:write` and `im:write` to DM requests and
  answers, `users:read` and `users:read.email` for each person's name and the
  email their commits are matched by. It can't read channels or messages.
- The workspace's bot token is stored encrypted (whoknows/seal.py), under a
  key made from `WHOKNOWS_SECRET`, so a copy of the database alone doesn't
  give anyone the token. Uninstalling the app makes Slack revoke it, and
  WhoKnows forgets it.
- Every request from Slack is checked against the signing secret and must be
  less than five minutes old.
