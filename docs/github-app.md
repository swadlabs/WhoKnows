# Private repos: the WhoKnows GitHub App

The server's `GITHUB_TOKEN` reads public repos only, and must stay that way:
anyone can connect any repo by name, so a token that could see private ones
would show them to anyone. Private repos come through WhoKnows' own GitHub
App instead, which each team installs on its own organization:

1. An owner types `/whoknows github` in Slack (a button in the app is next),
   and gets a link only they can use, for 15 minutes.
2. On GitHub they install the app on their organization and pick the repos it
   may read. Organization owners may have to approve it first.
3. GitHub sends them back, and WhoKnows asks GitHub which installations they
   can really get at, using a one-time sign-in that's revoked straight away.
   Only an installation on that list is added to the team. Typing in someone
   else's installation number does nothing.
4. `owner/name` then connects a private repo like a public one. Each read gets
   a fresh token for that one repo, read-only, and no token is stored.

Uninstalling the app on GitHub, or suspending it, removes it from every team,
along with the private repos connected through it.

## Registering the app (once, for the hosted server)

At **GitHub → Settings → Developer settings → GitHub Apps → New GitHub App**
(under the swadlabs organization, so it isn't tied to one person):

| Setting | Value |
|---|---|
| GitHub App name | WhoKnows (or what the product is called by then) |
| Homepage URL | the website |
| Callback URL | `https://<the API's address>/github/setup` |
| Request user authorization (OAuth) during installation | **On**: this is what proves who installed it |
| Expire user authorization tokens | On |
| Webhook | Active, URL `https://<the API's address>/github/webhook`, and a secret you make (`openssl rand -hex 32`) |
| Repository permissions | **Contents: Read-only**, Metadata: Read-only (required). Nothing else |
| Organization and account permissions | None |
| Subscribe to events | None needed: installation events always arrive |
| Where can this app be installed | Any account |

Then on the app's page: note the **App ID** and **Client ID**, make a
**client secret**, and **Generate a private key** (a `.pem` file).

In Railway's **Variables**:

| Variable | Value |
|---|---|
| `WHOKNOWS_GH_APP_ID` | the App ID |
| `WHOKNOWS_GH_APP_SLUG` | the app's URL name, from `github.com/apps/<slug>` |
| `WHOKNOWS_GH_APP_CLIENT_ID`, `WHOKNOWS_GH_APP_CLIENT_SECRET` | from the app's page |
| `WHOKNOWS_GH_APP_PRIVATE_KEY` | the whole `.pem` file's contents |
| `WHOKNOWS_GH_APP_WEBHOOK_SECRET` | the secret you made for the webhook |

The private key can read every repo the app is installed on. Keep it only in
Railway's variables, never in the repo, a chat or a file anyone else can see,
and delete the downloaded `.pem` once it's in. If it's ever exposed, generate a
new one on the app's page and delete the old one there. The server's log says
"Private repos are on" when it starts with all six.
