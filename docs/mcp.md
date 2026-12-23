# AI assistants (MCP)

Tallied includes a [Model Context Protocol](https://modelcontextprotocol.io) server, so an
assistant (Claude, a local agent, anything that speaks MCP) can answer questions about your
money and help with the tedious parts: categorising, tagging, writing rules.

There are two ways to connect one:

- **By address, with a login** (below): works with cloud-hosted assistants, on the web and on
  phones too. You sign in to Tallied and tick what the assistant may do.
- **With a token**, for an assistant on your own computer or network
  ([Setup with a token](#setup-with-a-token)).

## Connect by address

**As the operator**, set `TALLIED_MCP_PUBLIC_URL` (NixOS: `services.tallied.mcp.publicUrl`) to
an HTTPS address that reaches the web app from the internet, e.g. `https://mcp.example.org`.
`TALLIED_BASE_URL` must be HTTPS too. Off by default.

**As a user**, open **Settings → API & assistants**, copy the address
(`https://mcp.example.org/mcp`) and add it in your assistant (in Claude: as a custom
connector). Your browser opens Tallied: sign in, check who is asking, tick the permissions,
**Allow**. The same settings page lists connected assistants and disconnects them.

### Keep the web app private

Only four paths have to be reachable from the internet: `/mcp`, `/api/oauth/token`,
`/.well-known/oauth-protected-resource/mcp` and `/.well-known/oauth-authorization-server`. The
approval page is opened by your own browser. So with a second host name the app itself can
stay on your VPN or home network:

```nix
services.tallied.baseUrl = "https://money.example.org";       # private
services.tallied.mcp.publicUrl = "https://mcp.example.org";   # public

services.caddy.virtualHosts."mcp.example.org".extraConfig = ''
  @assistants path /mcp /api/oauth/token /.well-known/oauth-protected-resource/mcp /.well-known/oauth-authorization-server
  reverse_proxy @assistants 127.0.0.1:8000
  respond 404
'';
```

Tallied also refuses everything else on that host name itself, but it only knows the name if
the proxy passes it on (`Host` or `X-Forwarded-Host`; Caddy does, nginx needs
`proxy_set_header Host $host;`). So restrict the paths in the proxy too.

### How it is protected

- Only `read` is ticked at first. An assistant can never get `write:transactions`,
  `as:owner` or `admin` this way.
- Only you, signed in with your password in a browser, can approve; an API token can't.
- Access lasts an hour and is renewed by the assistant; a connection unused for 30 days ends.
  A login code or renewal token used twice ends the connection at once.
- These tokens work only for the MCP server, not for the REST API.
- Changing your password disconnects all assistants (and signs out other browsers). API
  tokens stay; revoke those in the settings.
- What an assistant reads goes to its provider. Texts in bank transactions are written by
  strangers and could try to steer an assistant, so tick only what you need.

Assistants must support Client ID Metadata Documents (the way the MCP specification
recommends since 2026-07-28); Claude publishes them for its apps and for Claude Code. The
design and its reasons: [`mcp-login.md`](mcp-login.md).

## Safety model

- With a token, the MCP server is a client of the REST API with an **API token**. It can do
  exactly what that token's scopes allow, nothing more. An assistant connected by address has
  the permissions you ticked.
- Scopes:

  | Scope | Allows |
  |---|---|
  | `read` | read everything |
  | `write:annotations` | categories, tags, notes, payee names, budgets on transactions |
  | `write:rules` | create and change rules (rules that make transfers also need `write:transactions`) |
  | `write:subscriptions` | confirm, dismiss or cancel detected subscriptions |
  | `write:budgets` | create, change and delete budgets and savings goals |
  | `write:transactions` | create, edit and delete transactions, accounts and imports (implies every `write:` scope) |
  | `sync:banks` | start a bank sync (no logins, PINs or TANs; if the bank wants a TAN, you get a notification) |
  | `as:owner` | the token's edits count as yours: they lock fields like your edits in the app. Grants nothing else. For a service that applies changes you approved one by one; never give it to an assistant directly |
  | `admin` | everything, including tokens and bank connections |

  Give an assistant `read,write:annotations` (and `write:rules`, `write:subscriptions` if
  you like). It should not need the last two.
- Assistant edits are recorded with the token's or assistant's name in the audit log
  (**Settings → Audit**) and never override your own edits: a field you set by hand is
  locked against automatic changes until you unlock it.
- **No scope can move money.** Tallied has no code that initiates payments.

## Tools

Read: `overview`, `list_accounts`, `search_transactions` (same search syntax as the app,
e.g. `category:Groceries after:2026-01-01 amount>50`), `get_transaction`,
`list_categories`, `spending_by_category`, `cash_flow`, `top_payees`, `forecast`,
`budgets`, `savings_goals`, `holdings` (depot securities and value), `subscriptions`, `notifications`, `preview_rule`,
`preview_new_rule` (what a rule would change, before it is created; both previews need
`write:rules`).

Write: `categorize`, `tag`, `add_note`, `create_rule`, `set_subscription_status`.

Tallied has no approval inbox of its own: if you want to confirm changes first, let your
assistant ask before it uses a write tool. For rules it can show you the result of
`preview_new_rule` with the question.

## Setup with a token

Create a token (in **Settings → API tokens**, or on the command line):

```sh
tallied create-token me@example.org --name assistant \
  --scopes read,write:annotations --output ~/.config/tallied/token
```

### Local assistant (stdio)

For Claude Desktop, Claude Code and similar clients that start the server themselves:

```json
{
  "mcpServers": {
    "tallied": {
      "command": "tallied",
      "args": ["mcp", "--url", "https://money.example.org",
               "--token-file", "/home/me/.config/tallied/token"]
    }
  }
}
```

### Shared server (HTTP)

```sh
tallied mcp --http --host 127.0.0.1 --port 8765 --url http://127.0.0.1:8000 --token-file token
```

The endpoint is `http://127.0.0.1:8765/mcp` (streamable HTTP). **It has no login of its own**:
anyone who can reach the port acts with the token's scopes. Keep it on localhost or a
private network.

On NixOS the module does all of this, including creating and rotating the token:

```nix
services.tallied.mcp = {
  enable = true;
  user = "me@example.org";
  scopes = [ "read" "write:annotations" "write:rules" ];
};
```

## Example prompts

- "How much did I spend on eating out this year compared to last year?"
- "Categorise my uncategorised transactions from last month; ask me about anything unclear."
- "Which subscriptions got more expensive in the last six months?"
- "Make a rule so payments to my gym always land in Sports."
- "Will my balance stay above 500 € until the end of the month?"
