<p align="center">
  <img src="frontend/public/favicon.svg" width="64" height="64" alt="">
</p>

<h1 align="center">Tallied</h1>

<p align="center"><b>Your finances, tallied.</b> Self-hosted, private, and actually nice to look at.</p>

<p align="center">
  <img src="docs/screenshots/dashboard.png" alt="Tallied dashboard: net worth, spending this month, cash flow and spending by category" width="900">
</p>

Tallied is a self-hosted personal finance app. It fetches your bank transactions
automatically, sorts them into categories, spots subscriptions and contracts (and notices
when they get more expensive), forecasts your balance, keeps budgets and pushes what
matters to your phone. Everything runs on your own server: no bank data leaves it, and no
code path in Tallied can move money.

> **Status: young.** The core works end to end and is tested, but expect rough edges and
> breaking changes before 1.0. Decisions and progress: [`docs/NOTES.md`](docs/NOTES.md).

## Features

- **Automatic bank sync** with German banks via FinTS, read-only. Approval in your banking
  app (decoupled TAN), photoTAN and chipTAN work. Syncs about four times a day unattended
  and reminds you when the bank wants a fresh approval. [Set-up guide](docs/fints.md).
- **Trade Republic** (optional, through the unofficial client pytr): card payments,
  savings plans and trades, with investing booked as transfers to your depot, never as
  spending. [Guide](docs/traderepublic.md).
- **Other banks** such as Revolut through Enable Banking, a licensed open-banking service
  (your own free application): read-only, consent on the bank's own page, reminders before
  it ends. [Guide](docs/openbanking.md).
- **Imports** for everything else: CSV and Excel (exports of Sparkasse, Volksbanks, DKB, ING,
  comdirect and N26 are recognised as they are; a column-mapping wizard handles the rest,
  remembers each format and carries over categories from other apps), Finanzguru and
  Firefly III exports (all accounts in one file, with categories, tags and notes), shared
  expenses from Splitwise, Finanzguru Split and Tricount, camt.052/053 and MT940. Re-imports never create duplicates, nor does importing a period the bank sync
  already fetched, and every import can be undone.
- **A real ledger**: double-entry accounts (checking, savings, cards, cash, loans), split
  transactions, transfers between your own accounts, categories with subcategories, tags,
  notes. Your raw bank data is kept unchanged next to your edits.
- **Rules** in the spirit of Firefly III ("if payee contains … set category …"), with a
  dry-run preview against your history; create one straight from a transaction. Rules and
  assistants never overwrite what you set by hand.
- **Categorises itself**: remembers the category you chose per payee, learns from your history
  (a small local classifier, no cloud) and knows common German and European chains out of the
  box, so even a first import of years of history arrives mostly sorted.
- **Subscriptions and contracts**: detected from recurring payments, with price-change and
  missed-payment alerts and cancellation deadlines.
- **Budgets** per category and week, month, quarter or year, with warnings before you run over.
- **Forecast** of your balance over the coming weeks, from known subscriptions and income.
- **Reports**: money flow (Sankey), spending by category, cash flow, top payees, net worth.
- **Paperless-ngx**: each transaction lists the invoices and receipts that match it.
- **Depots**: securities from the bank sync (or typed in), valued at market price, with
  gains and the depot's value over time; net worth uses the market value.
- **Notifications** via [ntfy](https://ntfy.sh) (no Google services needed) or webhooks.
- **Search** with operators: `category:groceries amount>50 after:2026-01-01 -tag:refunded`.
- **API and AI assistants**: a REST API with scoped tokens and a built-in
  [MCP server](docs/mcp.md), so an assistant can answer questions about your money and
  categorise for you, but never move money.
- **Your data stays yours**: export any search as CSV (opens in Excel), or everything as JSON.
- **Installable** on your phone (PWA), light and dark theme, command palette (<kbd>⌘K</kbd>).

<p align="center">
  <img src="docs/screenshots/reports.png" alt="Reports: income, spending and money flow" width="440">
  <img src="docs/screenshots/subscriptions.png" alt="Subscriptions: detected recurring payments and active contracts" width="440">
</p>

## Install

**NixOS**: a module with sandboxed services, a local PostgreSQL and secrets from files:

```nix
inputs.tallied.url = "github:TimmyKug/tallied";
# ...
imports = [ inputs.tallied.nixosModules.default ];
services.tallied = {
  enable = true;
  baseUrl = "https://money.example.org";
  secretKeyFile = "/run/secrets/tallied-key";   # tallied gen-key
};
```

**Docker Compose**:

```sh
git clone https://github.com/TimmyKug/tallied && cd tallied
cp deploy/.env.example deploy/.env
docker compose -f deploy/compose.yaml up -d     # → http://localhost:8000
```

Then open the app and create your account. HTTPS, backups and every
setting are in the **[operator guide](docs/deploy.md)**.

## Try it locally

```sh
# needs PostgreSQL with a database "tallied" (or set TALLIED_DATABASE_URL)
cd backend && uv sync --extra mcp
uv run tallied migrate && uv run tallied demo        # a year of made-up data
TALLIED_COOKIE_SECURE=false uv run tallied serve &
cd ../frontend && pnpm install && pnpm dev           # → http://localhost:5173
```

Log in as `demo` / `demo-password`.

## Docs

- [Operator guide](docs/deploy.md): NixOS, Docker, settings, HTTPS, backups
- [Bank sync with FinTS](docs/fints.md): product registration, connecting a bank, TANs
- [Trade Republic](docs/traderepublic.md): sync through pytr, what is booked where
- [Other banks (Enable Banking)](docs/openbanking.md): Revolut and banks without FinTS
- [AI assistants (MCP)](docs/mcp.md): scopes, tools, client set-up
- [Android](docs/android.md): install as an app, notifications
- [App for Android and iOS](docs/mobile.md): install with Obtainium, releases, iOS options
- [Design and architecture](docs/PLAN.md), [decisions and status](docs/NOTES.md)
- REST API: interactive docs at `/api/docs` on your instance

## How it's built

Python 3.13, FastAPI, SQLAlchemy 2 and PostgreSQL in the back (with a small job queue in
Postgres, so no Redis); React 19, TypeScript, Vite, Tailwind CSS and Recharts in the front.
Money is never a float. [`docs/PLAN.md`](docs/PLAN.md) explains the choices.

Contributions are welcome; please read [`AGENTS.md`](AGENTS.md) first (it applies to humans
too). Tests run against a real PostgreSQL:

```sh
cd backend && uv run pytest && uv run ruff check && uv run pyright
cd frontend && pnpm build
nix build .#checks.x86_64-linux.module    # NixOS VM test
```

## License

[MIT](LICENSE)
