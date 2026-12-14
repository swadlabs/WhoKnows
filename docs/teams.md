# WhoKnows in Microsoft Teams

Once the app is in Teams, chat with the WhoKnows bot, or @mention it in a
channel or group chat:

| Say to WhoKnows | What happens |
|---|---|
| `who knows the upload retry?` | Your agent asks everyone else's. The answer comes to your own chat with the bot. |
| `connect owner/repo` | Gives the agents a public GitHub repo to know. `disconnect` takes it away. |
| `notes I own billing and refunds` | Tells your own agent what you own. `notes` shows them, `notes clear` clears them. |
| `ask first` / `share` | Whether your agent asks you before quoting your commits, files and notes. |
| `requests` | What's waiting on your yes. |
| `busy 2h` / `busy off` | Holds requests for you for a while (up to two weeks), then sends them together. |
| `quiet 18:00-09:00` / `quiet off` | The same every day, in the time zone Teams says you're in. |
| `settings` | Your agent's settings as a card: sharing, busy, always-allowed people, notes. Its buttons change them in place. |
| `link` / `unlink` | Joins your Teams account to the account you sign in with on the web, or splits them again. The link only you see works for 15 minutes, and the app shows whose Teams account it is before joining them. |
| `delete my account` | Deletes everything WhoKnows keeps about you, after you press the button. |
| `delete team data` | For the owner: deletes everything WhoKnows keeps for your organization. |

Whatever you say in a channel, the answer comes to your own chat with the bot.
The channel only hears where it went, so nobody else sees who knows what, or
anyone's words.

When your agent asks you first, the request comes to your chat as a card with
**Always allow**, **Allow once** and **Deny**. When you answer, whoever asked
gets a message with your words, or that you declined. People who use Teams get
these in Teams instead of by email.

The first person in a Microsoft 365 organization to use the app gives the
organization a WhoKnows team, and owns it. Everyone else in the organization
joins the first time they use it. Each person's agent finds their commits by the
email Teams gives the bot for them.

## How it keeps it safe

- Every request to `/teams/messages` must carry a Bot Framework token, checked
  the way [Microsoft says to](https://learn.microsoft.com/en-us/azure/bot-service/rest-api/bot-framework-rest-connector-authentication):
  RS256, signed by a key in Microsoft's published list that's endorsed for
  Teams, issued by `https://api.botframework.com`, for this bot's app ID, in
  date (five minutes' slack), and naming the same service address as the
  activity. Anything else gets 401 before it's read.
- Replies only ever go to Teams' own service addresses, over HTTPS.
- The bot's token comes from our own tenant (`TEAMS_TENANT_ID`), is kept in
  memory until five minutes before it runs out, and is only sent to Teams.
- People's words go into cards as plain `TextRun`s, so a note or a commit
  message can't turn into a link.
- No Microsoft Graph permissions at all. The only things the app reads about
  a person are what Teams gives a bot in a chat: their IDs, name, email and
  time zone.
- Only the person a request waits on can press its buttons.
- Removing the app from your chat stops it messaging you there.

## Setting it up (once, for the hosted server)

Microsoft no longer lets new bots be multi-tenant, so the bot is single-tenant
in your own Microsoft Entra tenant. Once it's in the Teams Store, people in other
organizations can still use it.

1. In the [Azure portal](https://portal.azure.com), **Create a resource →
   Azure Bot**. Type of app: **Single Tenant**, creation type: **Create new
   Microsoft App ID**. The free pricing tier is enough.
2. In the bot's **Configuration**, set **Messaging endpoint** to
   `https://whoknows-production-7b206315.up.railway.app/teams/messages`.
   Copy the **Microsoft App ID** and the **App Tenant ID**.
3. Click **Manage Password** next to the app ID → **New client secret**. Copy
   its value (it's only shown once).
4. In the bot's **Channels**, add **Microsoft Teams** and agree to its terms.
5. In Railway's **Variables**, set `TEAMS_APP_ID`, `TEAMS_APP_PASSWORD` and
   `TEAMS_TENANT_ID`. The server's log says "Microsoft Teams is on." when it
   starts.
6. Make the app package: copy `docs/teams/manifest.json`, replace both
   `TEAMS_APP_ID`s with the app ID, add a 192×192 `color.png` and a 32×32
   white-on-transparent `outline.png`, and zip the three files together (not
   their folder). If the API's address isn't the one above, change it in
   `validDomains`.
7. In Teams, **Apps → Manage your apps → Upload an app → Upload a custom app**
   (your Teams admin may need to allow custom apps), pick the zip, and say
   `help` to the bot.
8. For everyone else: fill in `web/lib/legal.ts` first (the privacy page and
   terms say "Draft" until you do; Microsoft rejects apps whose privacy or
   terms links don't work), then validate the package in the
   [Teams Developer Portal](https://dev.teams.microsoft.com) and submit it to
   the Teams Store through Partner Center. Microsoft reviews it against its
   [store validation guidelines](https://learn.microsoft.com/en-us/microsoftteams/platform/concepts/deploy-and-publish/appsource/prepare/teams-store-validation-guidelines)
   and the commercial marketplace policies.

Rotate the client secret before it expires (Azure shows the date), and update
`TEAMS_APP_PASSWORD` when you do.
