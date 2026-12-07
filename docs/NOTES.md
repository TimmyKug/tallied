# Tallied: goals, decisions, status

Single source of truth for *why* things are the way they are. Keep it current.

## Goal

A self-hosted personal finance app in the spirit of Finanzguru: automatic bank sync,
categories, contracts/subscriptions, forecasts, budgets and push notifications, with a
UI that is pleasant to use. Records *and* budgeting.

## Decisions (and why)

- **Build our own** (2026-12). Evaluated Firefly III, Actual Budget, Ghostfolio,
  Beancount/Fava, hledger and Maybe/Sure. Firefly III came closest on features (rules,
  subscriptions, REST API, webhooks), but none had the look and feel we want.
- **License: MIT** (2026-12): maximum freedom, short and simple. Apache 2.0 was considered
  (adds a patent grant); MIT chosen for simplicity.
- **Read-only bank access.** Balances, transactions and holdings only; no payments, ever.
  Even a compromised server cannot move money.
- **FinTS first** (Germany), via `python-fints`, including decoupled TAN (app approval).
  Each operator registers their own FinTS product ID; it is configuration, never in the
  repo. PSD2 allows about 4 background fetches per day without the user present, so the
  default interval is ~6 h; strong re-authentication (every 90–180 days) is requested by
  push notification.
- **Pluggable importers**: FinTS, CSV/statement import, later PSD2 aggregators for
  banks without FinTS and other countries.
- **Raw bank data is kept unchanged** (append-only), separate from the editable data, so
  imports can be replayed and nothing is lost.
- **Assistant API**: an AI assistant may read everything and write categories, tags,
  notes, payee names, rules and contracts. It may not delete transactions or change
  amounts/dates. The user's own edits always win over automatic ones.
- **Full history**: FinTS gives what the bank still holds (often up to 2 years); older
  data comes from statement PDFs/CSV exports, including exports from other apps
  (categories carried over).

## Open

- Stack: backend language, storage (SQLite vs Postgres), UI framework, mobile (PWA vs
  native Android app).
- Data model: accounts, transactions, raw records, categories, tags, rules, contracts,
  budgets.
- Contract detection algorithm and forecast model.
- Packaging: NixOS module, container image.

## Status

- 2026-12-07: repository created; README, license (MIT), these notes.
