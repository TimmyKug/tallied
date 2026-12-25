# Running Tallied

Tallied is one program with three roles:

- `tallied serve`: the web app and REST API (serves the built frontend too)
- `tallied worker`: background jobs: bank syncs, rules, subscription detection, notifications
- `tallied mcp`: optional MCP server for AI assistants ([`mcp.md`](mcp.md))

They share a PostgreSQL database (14 or newer). Pick one of the setups below.

## NixOS (recommended)

Add the flake and enable the module:

```nix
# flake.nix
{
  inputs.tallied.url = "github:TimmyKug/tallied";
  inputs.tallied.inputs.nixpkgs.follows = "nixpkgs";

  outputs = { nixpkgs, tallied, ... }: {
    nixosConfigurations.myhost = nixpkgs.lib.nixosSystem {
      modules = [ tallied.nixosModules.default ./configuration.nix ];
    };
  };
}
```

```nix
# configuration.nix
services.tallied = {
  enable = true;
  baseUrl = "https://money.example.org";
  secretKeyFile = config.age.secrets.tallied-key.path;  # `tallied gen-key`
};
# Bank sync: enter the FinTS product ID in the app, Settings → Banks (docs/fints.md).
```

This creates a local PostgreSQL database, runs migrations (`tallied-migrate.service`), then
starts `tallied.service` on `127.0.0.1:8000` and `tallied-worker.service`. All services run
as the `tallied` system user with systemd sandboxing; secrets are passed as systemd
credentials and never enter the Nix store.

Then open the site and create your account. Sign-up closes after the first account; add
more people with `sudo tallied-admin create-user other@example.org`.

### Options

| Option | Default | |
|---|---|---|
| `host`, `port` | `127.0.0.1`, `8000` | where the web app listens |
| `baseUrl` | (required) | public URL, used in notification links |
| `secretKeyFile` | `null` | encrypts bank PINs; required for bank connections |
| `cookieSecure` | `true` | set `false` only for plain HTTP |
| `allowSignup` | `true` | allow creating the first account in the browser |
| `database.createLocally` | `true` | otherwise set `database.url` (+ `database.passwordFile`) |
| `environment` | `{}` | any other `TALLIED_*` variable |
| `notifications.<name>` | `{}` | ntfy/webhook channels for an existing account, tokens from files |
| `mcp.publicUrl` | `null` | lets people connect assistants by address, with a login ([`mcp.md`](mcp.md)) |
| `mcp.enable`, `mcp.user`, `mcp.scopes` | off | separate MCP server with one auto-managed token and no login ([`mcp.md`](mcp.md)) |

Declarative example (pushes to a private ntfy; create the account first, see below):

```nix
services.tallied = {
  notifications.phone = {
    user = "me@example.org";
    url = "https://ntfy.example.org/money";
    tokenFile = config.age.secrets.ntfy-token.path;
    events = [ "transaction.salary" "subscription.price_change" "bank.tan_required" ];
  };
};
```

`tallied-admin` runs any CLI command as the service user with the service's environment,
e.g. `sudo tallied-admin create-token me@example.org --name phone --scopes read`.

### HTTPS

Any reverse proxy works. Two common ones:

```nix
# Caddy
services.caddy.virtualHosts."money.example.org".extraConfig = "reverse_proxy 127.0.0.1:8000";

# Tailscale (reachable only inside your tailnet)
#   tailscale serve --bg --https=443 http://127.0.0.1:8000
```

Everyone signs in with a password. Tallied never signs anyone in from a proxy header (such
as Tailscale's `Tailscale-User-Login`). Create accounts by signing up in the browser (first
account only) or with `tallied-admin create-user USERNAME [--admin]`, which asks for a
password. Logins are usernames (Tallied never sends email). Change one with
`tallied-admin rename-user OLD NEW`, make someone admin with `tallied-admin make-admin USERNAME`.
Admins can do all of this in the app too (Settings → Users). Remove one with
`tallied-admin delete-user USERNAME` (deletes all their data; people can also
delete their own account under Settings → Profile).

## Docker Compose

```sh
git clone https://github.com/TimmyKug/tallied && cd tallied
cp deploy/.env.example deploy/.env
docker compose -f deploy/compose.yaml run --rm web tallied gen-key   # paste into .env
docker compose -f deploy/compose.yaml up -d
```

Open <http://localhost:8000>. The image is published as `ghcr.io/timmykug/tallied`
(`--build` builds it locally instead). Settings go into `deploy/.env` as `TALLIED_*`
variables (table below). The MCP server is behind a profile:
`docker compose -f deploy/compose.yaml --profile mcp up -d`.

## Anything else

```sh
cd backend && uv sync --frozen --extra mcp
cd ../frontend && pnpm install --frozen-lockfile && pnpm build
export TALLIED_DATABASE_URL=postgresql+psycopg://tallied@localhost/tallied
export TALLIED_FRONTEND_DIR=$PWD/dist
cd ../backend
uv run tallied migrate
uv run tallied serve &      # web
uv run tallied worker       # jobs
```

## Settings

All settings are environment variables. Secrets also accept a `*_FILE` variant holding a path.

| Variable | Default | |
|---|---|---|
| `TALLIED_DATABASE_URL` | `postgresql+psycopg://tallied@localhost/tallied` | SQLAlchemy URL |
| `TALLIED_BASE_URL` | `http://localhost:8000` | public URL |
| `TALLIED_MCP_PUBLIC_URL` | (empty: off) | address where assistants connect with a login ([`mcp.md`](mcp.md)) |
| `TALLIED_FRONTEND_DIR` | (empty: API only) | built frontend to serve at `/` |
| `TALLIED_COOKIE_SECURE` | `true` | HTTPS-only session cookies |
| `TALLIED_SESSION_DAYS` | `30` | how long a login lasts |
| `TALLIED_ALLOW_SIGNUP` | `true` | first account via the browser |
| `TALLIED_SECRET_KEY` / `_FILE` | | 32-byte base64 key, `tallied gen-key` |
| `TALLIED_FINTS_SYNC_INTERVAL_MINUTES` | `360` | unattended sync interval |
| `TALLIED_OPEN_BANKING_SYNC_INTERVAL_MINUTES` | `720` | unattended Enable Banking sync interval ([open banking](openbanking.md)) |
| `TALLIED_EXCHANGE_RATES_URL` | `https://api.frankfurter.dev/v2` | [Frankfurter](https://frankfurter.dev) server for exchange rates (it can be self-hosted); empty: off. Asked once a day by the worker, and only if somebody has more than one currency; always for all currencies, so it learns nothing about your accounts |
| `TALLIED_PAPERLESS_URL`, `TALLIED_PAPERLESS_TOKEN` / `_FILE` | | Paperless-ngx API address and token: transactions show matching documents |
| `TALLIED_PAPERLESS_PUBLIC_URL` | `TALLIED_PAPERLESS_URL` | Paperless address for links in the browser |

## Notifications

In **Settings → Notifications** add an [ntfy](https://ntfy.sh) topic (self-hosted or
ntfy.sh) or a webhook, and choose which events it gets:

| Event | When |
|---|---|
| `transaction.new` | each new booked transaction (one summary if more than 5 arrive at once) |
| `transaction.salary` | an incoming payment categorised as salary |
| `transaction.double` | a recent payment of €10 or more matches another to the same payee within 2 days |
| `budget.warning`, `budget.exceeded` | a budget passes 80 % / 100 % |
| `subscription.detected`, `subscription.price_change` | a new recurring payment, or a different amount |
| `subscription.missed` | an expected payment is a week overdue |
| `subscription.deadline` | a contract's cancellation deadline is within 14 days |
| `forecast.low_balance` | the 30-day forecast drops below your minimum (Settings) |
| `bank.sca_due`, `bank.tan_required`, `bank.sync_failed` | the bank needs an approval, or a sync failed |
| `month.recap` | on the 1st: last month's spending, income and top categories |

`tallied set-channel --events` and the NixOS `events` option take these names. Webhooks
receive JSON with the event type, title, body, link and data.

## Backups

Everything lives in PostgreSQL. Back it up like any database:

```sh
pg_dump -Fc tallied > tallied-$(date +%F).dump        # restore: pg_restore -d tallied
```

On NixOS, `services.postgresqlBackup = { enable = true; databases = [ "tallied" ]; };`.
Also keep a copy of the secret key: without it, stored bank PINs cannot be decrypted (you
can re-enter them; nothing else depends on the key).

Each user can also download their own data under **Settings → Your data**: transactions as
CSV, or everything as JSON (`GET /api/export/tallied.json` with a `read` token, for scripted
copies). Those exports are for reading and moving elsewhere; restore from the database dump.

## Upgrading

Migrations run automatically (`tallied-migrate.service`, or `serve --migrate` in Docker).
Back up first; downgrades are not supported.
