# Tallied

**Your finances, tallied.** Self-hosted, private, and actually nice to look at.

Tallied is a self-hosted personal finance app: it fetches your bank transactions
automatically, sorts them into categories, spots subscriptions and contracts (and when they
get more expensive), forecasts your balance, keeps budgets, and tells you what matters
with push notifications. Everything runs on your own server; no bank data leaves it.

> **Status: early design.** Nothing is usable yet. Decisions live in [`docs/NOTES.md`](docs/NOTES.md),
> the roadmap in [`docs/PLAN.md`](docs/PLAN.md).

## Planned features

- **Automatic bank sync**, read-only. First: German banks via FinTS. Importers are
  pluggable (CSV import, other countries later).
- **Categories and tags**: rules first, an optional AI assistant for the rest. Your own
  edits always win.
- **Subscriptions and contracts**: detected from recurring payments, with price-change
  alerts, notice periods and cancellation dates.
- **Balance forecast** from known recurring payments and income.
- **Budgets** and monthly reviews.
- **Push notifications** (ntfy, webhooks) for new transactions, salary, price changes,
  low balance forecasts and bank re-authorisation.
- **Receipts**: optional link to Paperless-ngx documents.
- **Full history**: import old statements and CSV exports, keep the raw bank data forever.
- **An API for assistants** that may tag and categorise, but can never move money.

## Bank access (FinTS)

Tallied never initiates payments; it only reads balances, transactions and holdings.
German banks only accept FinTS connections from registered products, so **each person
running Tallied registers their own (free) FinTS product ID** with the Deutsche
Kreditwirtschaft. A how-to will follow here; the ID is never part of this repository.

## License

[MIT](LICENSE)
