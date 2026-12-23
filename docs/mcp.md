# AI assistants (MCP)

Tallied includes a [Model Context Protocol](https://modelcontextprotocol.io) server, so an
assistant (Claude, a local agent, anything that speaks MCP) can answer questions about your
money and help with the tedious parts: categorising, tagging, writing rules.

## Safety model

- The MCP server is a client of the REST API with an **API token**. It can do exactly what
  that token's scopes allow, nothing more.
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
- Assistant edits are recorded with the token's name in the audit log
  (**Settings → Audit**) and never override your own edits: a field you set by hand is
  locked against automatic changes until you unlock it.
- **No scope can move money.** Tallied has no code that initiates payments.

## Tools

Read: `overview`, `list_accounts`, `search_transactions` (same search syntax as the app,
e.g. `category:Groceries after:2026-01-01 amount>50`), `get_transaction`,
`list_categories`, `spending_by_category`, `cash_flow`, `top_payees`, `forecast`,
`budgets`, `savings_goals`, `holdings` (depot securities and value), `subscriptions`, `notifications`, `preview_rule`.

Write: `categorize`, `tag`, `add_note`, `create_rule`, `set_subscription_status`.

## Setup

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
