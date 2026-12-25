# Tallied: implementation plan

The roadmap from empty repo to 1.0. Decisions behind it are in [`NOTES.md`](NOTES.md);
when this plan and the notes disagree, the notes win and this file gets fixed.

Feature scope is modelled on **Firefly III** (double-entry bookkeeping, rules,
subscriptions, budgets, piggy banks, reports, webhooks, a full REST API), plus what
Firefly lacks: automatic FinTS sync, subscription *detection*, a balance forecast,
learned categorisation, an assistant API and a UI that is a pleasure to use.

---

## 1. Architecture

```
                ┌───────────────────────────────────────────────┐
  Browser/PWA ──┤  Frontend (React SPA, served as static files)  │
  (phone/desk)  └───────────────┬───────────────────────────────┘
                                │ JSON REST (OpenAPI), cookies / passkeys
                ┌───────────────▼───────────────────────────────┐
  Assistant ────┤  API (FastAPI)          MCP server (same app)  │
  (token/MCP)   └───────┬──────────────────────────┬────────────┘
                        │ SQLAlchemy               │ enqueue jobs
                ┌───────▼────────┐        ┌────────▼───────────┐
                │  PostgreSQL     │◄──────┤  Worker             │
                │  (ledger, raw   │       │  (Procrastinate:    │
                │  records, jobs) │       │  sync, import,      │
                └────────────────┘        │  detection, alerts) │
                                          └───┬───────┬────────┘
                                   FinTS (read)│       │ ntfy / webhooks
                                         Banks ◄       ► Phone, other services
```

One Python codebase, two processes (`tallied api`, `tallied worker`), one database.
No Redis, no message broker, no extra services: easy to self-host.

## 2. Technology choices

| Area | Choice | Why |
|---|---|---|
| Backend language | **Python 3.13** | `python-fints` is the most complete open-source FinTS client (incl. decoupled TAN, camt, holdings); the best data/ML libraries for categorisation and parsing. Personal-finance load is tiny: performance comes from good queries, not the language. |
| Packaging/tooling | **uv**, **ruff**, **pyright** (strict), **pytest** | Fast, reproducible, one lockfile. |
| Web framework | **FastAPI** + **Pydantic v2** | Async, typed, generates the OpenAPI spec the frontend client is built from. |
| Database | **PostgreSQL 16+** | Exact `NUMERIC` money, transactions, full-text search + `pg_trgm` for payee matching, `SKIP LOCKED` job queue, materialized views for reports. |
| ORM/migrations | **SQLAlchemy 2** (async) + **Alembic** | Mature, explicit SQL when needed. |
| Background jobs | **Procrastinate** (Postgres-backed queue + periodic tasks) | Retries, schedules, locks, all in the existing database. |
| FinTS | **python-fints**, wrapped in a read-only adapter | See §6. |
| Parsing | `mt-940`, `lxml` (camt.052/053/054), `ofxtools`, `pdfplumber` (statements, later) | Standard formats covered by maintained libraries. |
| Categorisation ML | **scikit-learn** (TF-IDF + linear model), trained locally per user | Small, fast, explainable, no cloud. |
| Frontend | **React 19 + TypeScript + Vite** | Largest ecosystem for polished UI work. |
| Routing/data | **TanStack Router, Query, Table, Virtual** | Type-safe routes, cached server state, fast virtualised tables with 10k+ rows. |
| Styling/components | **Tailwind CSS v4** + **shadcn/ui** (Radix primitives) + **Motion** | Accessible primitives, fully owned components, smooth micro-interactions. |
| Charts | **Recharts** (via shadcn charts) for standard charts, **visx** for custom ones (Sankey, forecast band, calendar heatmap) | Good defaults plus full control where it matters. |
| Forms | React Hook Form + Zod (schemas generated from OpenAPI) | One source of truth for validation. |
| API client | **openapi-ts** (Hey API) generated from FastAPI's spec | No hand-written fetch code, types always in sync. |
| i18n | **Lingui** | English + German from day one; `Intl` for money/dates (de-DE `1.234,56 €`). |
| Frontend tests | **Vitest** + Testing Library; **Playwright** end-to-end | |
| Mobile | **PWA first** (installable, offline read cache); optional **Capacitor** Android wrapper later | Works on de-Googled phones; no app store needed. |
| Push | **ntfy** (incl. UnifiedPush) and generic **webhooks**; Web Push optional | Web Push depends on Google services on most Android phones; ntfy doesn't. |
| Auth | Local users, **passkeys (WebAuthn)** + password, optional **OIDC**; scoped **API tokens** | Secure without passwords; fits Tailscale/Authelia setups. |
| Secrets at rest | Bank credentials encrypted with **libsodium** (sealed box / secretbox); master key from file or env | Stolen database alone does not leak PINs. |
| Packaging | **Docker image** + compose file; **Nix flake** with NixOS module | The two common self-hosting paths. |
| CI | **GitHub Actions** (free for public repos): lint, type-check, tests, build image | |

## 3. Repository layout

```
backend/
  tallied/
    api/            routers (accounts, transactions, rules, ...), auth, schemas
    domain/         ledger logic: balances, splits, transfers, budgets, forecast
    importers/      base protocol + csv/, camt/, mt940/, ofx/, fints/, apps/ (Firefly, Finanzguru)
    automation/     rules engine, payee memory, classifier, subscription detection
    notify/         events, channels (ntfy, webhook, email), templates
    mcp/            MCP server exposing the assistant tools
    worker/         Procrastinate tasks and schedules
    db/             models, Alembic migrations
  tests/            unit + integration (real Postgres in CI), synthetic fixtures
frontend/
  src/
    routes/  components/  features/<area>/  lib/api (generated)  i18n/
  e2e/
docs/               NOTES.md, PLAN.md, user and operator docs
nix/                flake module, package
docker/             Dockerfile, compose.yaml
```

## 4. Domain model (Firefly-style double entry)

Every movement of money goes *from* one account *to* another. "Expense accounts" and
"revenue accounts" stand for counterparties (REWE, employer), so totals per payee fall out
of the bookkeeping for free.

| Entity | Key fields | Notes |
|---|---|---|
| `user` | username, passkeys, locale, timezone, default currency | Multi-user instance; each user has their own ledger. Household sharing later. |
| `account` | type (`asset`, `expense`, `revenue`, `liability`, `cash`, `initial_balance`, `reconciliation`), subtype (`checking`, `savings`, `credit_card`, `depot`, `loan`...), name, IBAN/BIC, currency, opening balance, active, group | Asset/liability = yours; expense/revenue = counterparties, created automatically on import. |
| `transaction_group` | title, created_by | The real transaction; its splits divide it and always add up to it (e.g. supermarket receipt split into food + household). |
| `transaction` (split) | type (`withdrawal`, `deposit`, `transfer`), date, booking/value dates, source → destination account, amount (`NUMERIC(20,4)`), currency, foreign amount/currency, description, category, budget, bill, notes, expense it refunds, external refs (end-to-end ID, mandate ID, creditor ID, bank reference) | Amount is always positive; direction comes from source/destination. |
| `category`, `tag` | name, parent (categories nest one level), colour, icon | |
| `budget` | name, period (week/month/quarter/year), amount per period, auto-budget (reset / rollover / adjust), currency | Like Firefly's budgets + auto-budgets. |
| `subscription` (Firefly: bill) | name, match rule, expected amount range, interval, next due, notice period, cancellation deadline, contract end, linked document, status (`detected`, `confirmed`, `cancelled`) | Detected automatically (§7.4). |
| `piggy_bank` | name, target amount, target date, linked asset account, saved amount history | Savings goals. |
| `recurring_transaction` | template splits, repetition, next occurrence, auto-create or remind | Also feeds the forecast. |
| `rule_group`, `rule` | order, active, strict (all/any), stop processing, triggers, actions | §7.1. |
| `raw_record` | source (importer + connection), payload (JSON, unchanged), content hash, fetched at, linked transaction(s) | Append-only; imports can be replayed. |
| `import_profile` | importer, column mapping, date/decimal format, encoding, account | Saved CSV mappings per bank. |
| `bank_connection` | FinTS URL, BLZ, login, encrypted PIN, TAN method, system ID, SCA valid until, last sync, status | §6. |
| `field_provenance` | transaction field → set_by (`user`, `rule`, `memory`, `ml`, `assistant`, `import`), locked | "User edits win" (§7.3). |
| `attachment` | file, hash, mime, linked object; optional external link (Paperless document ID) | |
| `exchange_rate` | date, from, to, rate, source (ECB) | Multi-currency reports. |
| `webhook`, `notification_rule`, `api_token` (scopes), `audit_log` (who changed what, before/after) | | Audit log also powers undo. |

Money is never a float: `Decimal` in Python, `NUMERIC` in Postgres, strings in JSON.

## 5. Import pipeline

All sources go through the same path:

```
source ─► fetch/parse ─► raw_record (append-only, hashed)
       ─► normalise (common Statement/Entry model)
       ─► deduplicate ─► match counterparty account ─► create transaction
       ─► automation (rules → memory → ML) ─► events (notifications, webhooks)
```

**Importers** (each implements `discover() / fetch() / parse() -> Entries`):

| Importer | Phase | Notes |
|---|---|---|
| CSV | M2 | Wizard: upload, auto-detect encoding/delimiter/decimal comma/date format, map columns (with live preview), save as profile. Ships presets for common German banks (built from public documentation and synthetic samples). |
| camt.052/053/054 (XML) | M2 | ISO 20022, what most German banks export; richest data (end-to-end IDs, mandate/creditor IDs). |
| MT940 | M2 | Older SWIFT format, still common. |
| OFX/QFX | M2 | International banks. |
| Firefly III export | M2 | Migration path, keeps categories/tags/budgets. |
| Finanzguru export | M2 | If an export is available: transactions with categories (seeds rules and ML). |
| FinTS | M3 | Automatic, §6. |
| PDF statements | M9 | Per-bank templates via `pdfplumber`, optional assistant-assisted extraction for odd layouts; always shown for review before import. |
| PSD2 aggregators (Enable Banking etc.) | ✅ Enable Banking (2026-12) | Banks without FinTS, other countries. |

**Deduplication**, in order: bank reference / end-to-end ID → content hash of (account,
booking date, amount, counterparty IBAN, purpose) → fuzzy match (same amount, date ±3 days,
similar payee) shown to the user as "possible duplicate". Re-importing an overlapping CSV
or statement never creates duplicates.

**Transfers between own accounts** are detected (IBAN of the counterparty is one of your
asset accounts) and kept as two linked `transfer` bookings, one per account, instead of two
unrelated transactions.

**Pending entries**: FinTS can return pre-bookings (camt.052, MT942); they show as pending and
are replaced by the booked entry, or removed once the bank has stopped listing them for three
days.

## 6. FinTS integration

- **Enabled only when the operator configures a FinTS product ID** (env/config file).
  Without it, everything else works; the bank connection UI explains how to register
  (free, at the Deutsche Kreditwirtschaft) and links the how-to in the docs.
- **Read-only by construction.** The adapter around `python-fints` exposes only:
  accounts (HKSPA), balances (HKSAL), transactions (HKKAZ MT940 / HKCAZ camt), holdings
  (HKWPD), TAN methods (HKTAB). A unit test asserts no payment segments (HKCCS, HKDSE,
  HKCCM, ...) can be sent. No code path can move money.
- **Setup flow (UI)**: pick bank (search by BLZ/name; operator can load the official FinTS
  bank list, which may not be redistributed, so it is not bundled; manual URL always
  possible) → login + PIN → choose TAN method → first SCA (decoupled: "approve in your
  banking app", polled; photoTAN/chipTAN: challenge shown in the UI) → select accounts →
  initial import of everything the bank provides.
- **Scheduled sync**: default every 6 h (PSD2 allows ~4 unattended fetches/day), jittered;
  manual "sync now" counts against the limit and says so.
- **SCA renewal**: track `sca_valid_until`; notify 7 days before and when expired; one tap
  opens the renewal flow.
- **Credentials**: PIN encrypted at rest (libsodium, master key outside the DB); option
  "don't store PIN, ask on each sync" for the cautious. FinTS client state (system ID, BPD/UPD)
  persisted to avoid re-registration and extra TANs.
- **Robustness**: per-connection lock (never two dialogs at once), backoff on bank errors,
  clear status in UI (last success, last error in plain language), raw responses kept for
  debugging (redacted).
- **Testing**: recorded, anonymised FinTS dialogues replayed against the adapter; no real
  bank in CI. A manual test checklist for real banks lives in the docs.

## 7. Automation

### 7.1 Rules engine (Firefly-compatible concepts)
- Rule groups (ordered) → rules (ordered) with **triggers** (description/payee/IBAN/amount
  comparisons, account, category, tag, date ranges, regex, creditor ID, has attachment...)
  and **actions** (set category/budget/tag/description/notes, link subscription, convert to
  transfer, set counterparty, mark reviewed).
- Strict (all) or non-strict (any); "stop processing"; run on new transactions, on edit,
  or on demand over a filter ("apply to the last 2 years", with a preview of what changes).
- "Create rule from this transaction" pre-fills triggers from the selected one.

### 7.2 Learned categorisation
1. Rules (deterministic, highest priority after user edits).
2. **Payee memory**: last confirmed category for this counterparty/creditor ID.
3. **Classifier**: TF-IDF over payee + purpose + amount bucket + weekday → linear model,
   retrained nightly per user; only applied above a confidence threshold, otherwise left
   as a suggestion. (Built: pure-Python Naive Bayes, `automation/classifier.py`.)
4. **Known merchants** (`automation/known.py`): a built-in list of common chains mapped to
   the default categories, for the cold start; skipped if the category was renamed.
5. **Assistant** (optional, via API/MCP) for what's still uncategorised.
6. The user.

### 7.3 Provenance and "user edits win"
Every automatically set field records who set it. A field the user changed is locked:
rules, ML and the assistant never overwrite it (shown with a small lock; "unlock" re-enables
automation). Bulk re-application previews skip locked fields.

### 7.4 Subscription & contract detection
- Candidate groups: same **SEPA creditor ID + mandate ID** (strongest signal, direct
  debits), else same normalised counterparty / IBAN.
- Interval detection: weekly, monthly, quarterly, half-yearly, yearly with tolerance
  (±5 days monthly, scaled for longer intervals); at least 3 occurrences (2 for yearly with
  matching amount).
- Amount model: fixed, range, or variable (utilities).
- Output: "detected" subscription for the user to confirm (one tap), with next due date.
- Alerts: **price change** (new amount outside range), **missed payment**, **new
  subscription detected**, **cancellation deadline approaching** (from notice period +
  contract end entered by the user or read from a linked document).

## 8. Budgets, piggy banks, forecast

- **Budgets**: per period, auto-budget (fixed reset, rollover of leftovers, or adjust for
  overspending), progress bars, "spent per day left" hint, alert at 80/100 %.
- **Piggy banks**: target + date, linked asset account, "save X per month to reach it".
- **Forecast**: daily projected balance per asset account for 30/90/365 days from
  confirmed subscriptions, recurring transactions, expected income (detected salary
  pattern) and average variable spending per category (with an uncertainty band).
  Alert when the projected balance drops below a user-set minimum.

## 9. Reports and dashboard

- **Dashboard**: net worth, this month's in/out, budget status, upcoming payments (next 14
  days), forecast sparkline, uncategorised count, recent transactions, alerts.
- **Reports**: cash flow over time; categories (donut + trend); **Sankey** income →
  categories; budgets vs actual; payees ranking; net worth history; subscriptions total per
  month/year; tag reports (e.g. tax-relevant); **year in review**.
- Every chart drills down to the filtered transaction list.
- Export: CSV, JSON, Firefly-compatible export; scheduled backups via the operator's tooling
  (Postgres dump), documented.

## 10. Search

Firefly-style query language with autocomplete in the UI:
`category:groceries amount>50 date:2026-11 tag:tax payee:"deutsche bahn" -has:attachment`.
Postgres full-text + trigram indexes; saved searches; search drives bulk actions
(categorise, tag, apply rule, export).

## 11. Notifications & webhooks

- **Events**: new transaction (optional amount threshold), salary received, budget
  80/100 %, subscription detected / price change / missed / deadline, forecast below
  minimum, sync failed, SCA renewal due, import finished, possible duplicate.
- **Channels**: ntfy (topic, server, token; click opens the transaction), generic webhook
  (signed JSON, Firefly-like payload), email (SMTP), Web Push (optional).
- Per-event channel choice, quiet hours, digest mode (daily summary instead of single
  pushes).

## 12. Assistant API & MCP

- **Scoped API tokens**: `read`, `write:annotations` (category, tags, notes, payee names,
  budgets assignment), `write:rules`, `write:subscriptions`. No scope can create, delete or
  change amounts/dates of transactions, or touch bank connections.
- **MCP server** (built into the API process, separate port or path) exposing tools:
  `search_transactions`, `get_transaction`, `summarise` (period/category totals),
  `list_uncategorised`, `set_category`, `add_tags`, `set_note`, `propose_rule` /
  `create_rule`, `list_subscriptions`, `confirm_subscription`, `forecast`.
- Every assistant write is in the audit log with undo; approval happens in
  the assistant, not in Tallied (see the decision in [`NOTES.md`](NOTES.md)).
- Locked (user-set) fields are refused with a clear error.

## 13. Frontend: design and UX

- **Design system first** (M0): typography scale, spacing, colour tokens for light/dark,
  semantic money colours (in/out/neutral) that pass contrast checks, chart palette, motion
  guidelines. Built as shadcn/ui components owned in the repo.
- **Layout**: sidebar on desktop, bottom navigation on mobile; every screen designed
  mobile-first.
- **Speed**: optimistic updates, virtualised lists, skeletons instead of spinners,
  prefetch on hover; target < 100 ms interactions on a mid-range phone.
- **Power features**: command palette (⌘K / Ctrl+K: jump, search, actions), keyboard
  shortcuts, inline editing in tables, multi-select bulk actions, undo toasts.
- **Transactions view**: grouped by day, payee logos/initials, category chips, split
  indicator, pending state, provenance lock, swipe actions on mobile.
- **Onboarding**: create first account → import (CSV or bank connection) → review
  suggested categories → done. Empty states that explain the next step.
- **PWA**: installable, app icon/splash, offline read-only cache of recent data, share target
  (share a receipt image to Tallied → attachment).
- **Accessibility**: keyboard navigable, screen-reader labels on charts (data tables as
  fallback), respects reduced motion.
- **i18n**: English and German, locale-correct numbers, dates and currency.

## 14. Security & privacy

- Read-only bank access (§6), encrypted credentials, master key outside the database.
- Passkeys, CSRF protection, strict CSP, secure cookies, rate limits on auth.
- No telemetry, no external calls except to banks, configured notification targets and
  (optional) ECB exchange rates.
- Audit log of every change (user, rule, assistant), retained.
- Public repo hygiene: synthetic fixtures only; secret scanning in CI.

## 15. Testing & quality

- Backend: unit tests per module; integration tests against real Postgres (service
  container); property tests (Hypothesis) for money math, dedupe and interval detection;
  replayed FinTS dialogues; golden files for each importer.
- Frontend: component tests; Playwright flows (onboarding, CSV import, categorise, rule
  creation, budget) on desktop and mobile viewports; visual regression snapshots for the
  design system.
- CI on every PR: ruff, pyright, pytest, frontend typecheck/lint/test, Playwright, Docker
  build. Main must stay green.

## 16. Milestones

Each milestone ends usable and documented; nothing half-built is merged behind it.

| # | Milestone | Contents | Done when |
|---|---|---|---|
| **M0** | Foundations | Tooling (uv, pnpm), CI, Docker + compose, Nix flake skeleton, FastAPI app, Postgres + Alembic, auth (passkeys + password), API tokens, audit log, frontend shell, design system, i18n setup | Log in on desktop and phone, see an empty, good-looking app |
| **M1** | Core ledger | Accounts (all types), transactions with splits, transfers, categories, tags, attachments, balances, transaction list + detail + inline edit, search v1 | Manually track an account end to end |
| **M2** | Import | Raw records, common entry model, CSV wizard + profiles + presets, camt, MT940, OFX, Firefly/Finanzguru import, dedupe, transfer detection, import history | Full history imported from exports, no duplicates on re-import |
| **M3** | FinTS | Read-only adapter, connection setup UI, TAN flows (decoupled, photoTAN), scheduled sync, SCA tracking, holdings fetch | Bank syncs 4×/day unattended; renewal by push |
| **M4** | Automation | Rules engine + UI, payee memory, classifier, provenance/locks, apply-to-existing with preview | > 90 % of new transactions categorised without manual work |
| **M5** | Subscriptions | Detection, confirmation inbox, price-change/missed/deadline alerts, recurring transactions, upcoming payments calendar | All contracts listed with next due date |
| **M6** | Budgets & goals | Budgets + auto-budgets, piggy banks, forecast with alerts | Month planned and tracked; forecast on dashboard |
| **M7** | Reports | Dashboard, all reports incl. Sankey and year in review, drill-down, exports | Answers "where did my money go?" visually |
| **M8** | Integrations | Notifications engine (ntfy, webhooks, email), assistant scopes + MCP server | Pushes arrive; an assistant can categorise safely |
| **M9** | Polish | PWA offline + share target, PDF statements, investments view (holdings, value over time), Paperless link, performance pass, accessibility audit | Daily use on the phone feels native |
| **1.0** | Release | Operator docs (Docker, NixOS, FinTS registration how-to, backups), user docs, migration guide from Firefly, screenshots, versioned releases | Someone else can install and use it |

**Post-1.0 ideas**: household sharing, Capacitor Android app, receipt OCR,
tax report exports, multi-currency investment tracking, Ghostfolio-style portfolio analytics.

## 17. Firefly III parity checklist

| Firefly III | Tallied | Milestone |
|---|---|---|
| Asset/expense/revenue/liability accounts | ✅ same model | M1 |
| Split transactions, transfers | ✅ | M1 |
| Categories, tags | ✅ (+ nested categories) | M1 |
| Attachments | ✅ (+ Paperless link) | M1 / M9 |
| Data importer (CSV, Spectre/GoCardless) | ✅ CSV, camt, MT940, OFX, FinTS (direct) | M2 / M3 |
| Rules + rule groups | ✅ same concepts (+ preview, create-from-transaction) | M4 |
| Bills / subscriptions | ✅ (+ automatic detection, price alerts, deadlines) | M5 |
| Recurring transactions | ✅ | M5 |
| Budgets + auto-budgets | ✅ | M6 |
| Piggy banks | ✅ | M6 |
| Reports, charts | ✅ (+ Sankey, forecast, year in review) | M7 |
| Search operators | ✅ similar syntax | M1 / M7 |
| Webhooks | ✅ (+ ntfy) | M8 |
| REST API, personal access tokens | ✅ (+ scoped tokens, MCP) | M0 / M8 |
| Multi-currency, exchange rates | ✅ ECB rates | M1 / M7 |
| Multi-user | ✅ separate ledgers (sharing later) | M0 |
| Object groups | ✅ account groups | M1 |
| Liabilities (loans, debts) with interest | ✅ basic; interest schedules later | M1 / post-1.0 |
