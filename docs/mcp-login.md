# Login for the MCP server: design

Status: **built** (2026-12-23), not yet tried with a real assistant (last step below). How to
set it up: [`mcp.md`](mcp.md). Code: `backend/tallied/oauth/`, `api/routes_oauth.py`,
`mcp/remote.py`, `frontend/src/pages/Authorize.tsx`.

## Goal

Add Tallied to an assistant by URL, sign in with your Tallied account, tick what it may do.
No token file. Works with cloud-hosted assistants (Claude on the web and phone first),
several users per instance, and can be revoked per assistant. Off by default.

Not in scope: Tallied as a login provider for anything else, or signing in to Tallied
through another provider.

## How it works

```mermaid
sequenceDiagram
    participant A as Assistant (cloud)
    participant P as Tallied, public address
    participant B as Your browser
    participant T as Tallied, private address
    A->>P: call /mcp
    P-->>A: 401, "log in here"
    A->>B: open the approval page
    B->>T: sign in, tick permissions, Allow
    T-->>B: one-time code
    B->>A: code
    A->>P: swap code for tokens
    A->>P: use the tools
```

The assistant's servers only need four paths. The approval page is opened by the user's own
browser, so **the web app can stay on a VPN or home network**:

| Path | Reachable by |
|---|---|
| `/mcp` | internet |
| `/.well-known/oauth-protected-resource/mcp` | internet |
| `/.well-known/oauth-authorization-server` | internet |
| `/api/oauth/token` | internet |
| `/oauth/authorize` and everything else | wherever the web app is reachable today |

## Design

**One process.** `/mcp` is served by the web app instead of a second service, so there is no
shared token and each user gets their own access. Tools keep going through the REST API's
permission checks, called in-process with the grant's user and scopes. The assistant's token
is not passed on (the MCP spec forbids that). `tallied mcp` (stdio, or HTTP with a token
file) stays for local assistants.

**Settings**

- `TALLIED_MCP_PUBLIC_URL`, e.g. `https://mcp.example.org`; unset = feature off. It is the
  OAuth issuer, and `<url>/mcp` is the address users paste into the assistant. HTTPS is
  required except on localhost.
- `TALLIED_BASE_URL` (exists) is where the approval page lives. Both may be the same host.
- If the hosts differ, Tallied itself answers 404 on the public host for all but the four
  paths, so a proxy mistake doesn't expose the app.
- NixOS option and Compose variable for the same setting.

**Assistant identity: Client ID Metadata Documents only.** The client ID is an HTTPS URL
describing the assistant. The older dynamic registration is deprecated in the 2026-07-28 MCP
spec and would need a public endpoint where anyone can write to the database. Claude's docs
list support for metadata documents. Other assistants still have to be checked.

- The document is only fetched for a signed-in user, so strangers can't make the server
  fetch URLs. HTTPS, public IP addresses only (checked on the address connected to), no
  redirects, small size limit, short timeout.
- Redirect addresses must match exactly; for `localhost`/`127.0.0.1` the port may differ
  (Claude Code picks a random one).

**Approval page** (`/oauth/authorize`, a page of the web app)

- Shows the assistant's name, the domain of its client ID and the host it returns to, with
  an extra warning for localhost. The name alone is chosen by the assistant.
- Needs a browser session; an API token, even `admin`, can't approve.
- Offers `read`, `write:annotations`, `write:rules`, `write:subscriptions`,
  `write:budgets`, `sync:banks`. Only `read` is ticked. `write:transactions`, `as:owner`
  and `admin` are refused by the server, not just hidden.
- Login returns to this page afterwards (today it always goes to the dashboard); only paths
  on the same site are accepted.

**Tokens**

- Code: valid 60 seconds, once, PKCE S256 required, bound to client and redirect address.
- Access token: 1 hour. Refresh token: replaced on every use, expires after 30 days unused.
- Reuse of a replaced refresh token revokes the whole connection, after a 30-second grace
  period for a lost response.
- Only hashes are stored. Tokens are bound to `<public url>/mcp`: they don't work on the
  REST API, and API tokens don't work on `/mcp`.
- New tables: `oauth_grants`, `oauth_codes`, `oauth_tokens` (one Alembic migration).

**Managing access.** Settings lists connected assistants with permissions and last use, and
a Disconnect button, in the web app and the mobile app. Connecting and disconnecting are in
the audit log; edits carry the assistant's name.

## What needed care in the existing code (done)

- `api/app.py`: the page fallback answers unknown paths, `/.well-known/…` included, with
  `index.html` and status 200. The new routes go before it, and unknown well-known paths
  must be 404.
- `api/app.py`: the CSRF guard refuses writes without our header; the token endpoint uses no
  cookies and needs a narrow exception.
- `api/routes_auth.py`: changing the password ends no sessions and no tokens. It should end
  other sessions and disconnect assistants. (API tokens stay: the mobile app signs in with
  one, and scripts would break silently.)
- `mcp/server.py` supports SDK 1.x and 2.x, as the Nix build uses nixpkgs' version. Check
  that both can be mounted. The SDK (2.3.0) can check tokens, but doesn't advertise metadata
  documents on the server side, so the login endpoints are our own small routes.

## Risks that remain

- The assistant's provider sees what the assistant reads.
- Text in bank transactions is written by strangers and may try to steer the assistant. The
  limited permissions, audit log and locked fields bound the damage; `read` still exposes
  everything to it.
- Optional extra layer: a proxy can allow only the assistant provider's published address
  ranges. These are shared by all its customers, so they never replace the login.

## Order of work

Steps 1 to 3 are done.

1. **Login:** tables, well-known documents, approval API and page, token endpoint, login
   redirect, password change fix. Tests for each refusal: wrong PKCE, reused code, reused
   refresh token, wrong redirect, private-IP metadata address, forbidden scope, wrong
   audience.
2. **Serve `/mcp`:** in-process API calls, token check, host restriction, two-user isolation
   test, test run with the SDK's own client.
3. **Manage and ship:** connected assistants in web and mobile, NixOS option with VM test,
   Compose, `mcp.md` with proxy examples, changelog.
4. **Try it for real** against Claude on the web, on a phone and in Claude Code before
   release. This also has to confirm that Claude accepts an approval page on a different
   host than the public address; if not, both share a host and the proxy limits the paths.
