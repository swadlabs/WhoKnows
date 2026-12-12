# WhoKnows in AI apps (MCP)

WhoKnows is an MCP server at one address:

    https://whoknows-production-7b206315.up.railway.app/mcp

Add it to an AI app that takes remote MCP servers (in Claude: Settings →
Connectors → Add custom connector). The app sends you to WhoKnows to sign in,
you see what it's asking for, and you choose **Allow** or **Don't allow**.

## What the app can do

| Tool | What it does |
|---|---|
| `list_teams` | Your teams, and your role on each. |
| `ask_team` | Your agent asks your teammates' agents, the same as Ask in the app. Words a teammate's rules hold back stay held back; they get a request instead. |
| `waiting_on_me` | Requests waiting on your yes. You answer them in the app. |

It can't answer requests, change your sharing, notes or teams, or read repos
or files directly. Saying yes to a share stays with you, so a hidden instruction
in some document can't approve one.

Teammates' words come back marked as quoted information, so the AI app
shouldn't take a commit message as an instruction.

Disconnect an app any time under **Your account → AI apps you've connected**.
Deleting your account ends every app's access too.

## How signing in works (for the curious, and for reviewers)

WhoKnows follows the MCP authorization spec (2026-07-28):

- `/mcp` is an OAuth 2.1 resource server. Without a good token it answers 401
  with `WWW-Authenticate: Bearer resource_metadata=".../.well-known/oauth-protected-resource/mcp"`.
- WhoKnows is its own authorization server: `/.well-known/oauth-authorization-server`,
  `/oauth/authorize`, `/oauth/token`.
- Apps are known by the HTTPS address of their own metadata document (Client ID
  Metadata Documents). Older apps can still register at `/oauth/register`.
  Fetching an app's document only goes to public internet addresses over HTTPS,
  without following redirects, and reads at most 16 KB.
- The address an app is sent back to must be one it listed, exactly (on
  `localhost`, only the port may differ), and the consent page names it.
  Addresses on the person's own computer get a warning.
- PKCE with S256 only. Codes work once, for 5 minutes. The response carries
  `iss` (RFC 9207).
- Access tokens last an hour and only work at `/mcp`. Sign-in tokens for the
  web app never work there, and these never work on the rest of the API.
  Refresh tokens work once; using one twice ends that app's access.
- Only hashes of codes and tokens are stored.
- Requests to `/mcp` from a web page other than WhoKnows' own are refused.
- The consent page can't be framed, and its form only works with a token
  made for that person and those exact settings, for 10 minutes.

The server speaks the stateless 2026-07-28 protocol (`server/discover`, no
sessions) and the `initialize` handshake of 2025-03-26 to 2025-11-25.

Nothing to set up on the server: it's on whenever the API is. It needs
`WHOKNOWS_BASE_URL` to be the address apps use (with https).
