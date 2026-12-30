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
- **Pluggable importers**: FinTS, CSV/statement import, PSD2 aggregators (Enable Banking) for
  banks without FinTS and other countries.
- **Home page in `site/`** (2026-12-20): a static page served by this repository's
  GitHub Pages at `timothykugler.de/tallied/`, using the site's shared header (`/nav.js`)
  and fonts like the author's other projects. No build step, no third-party requests.
- **Demo on the home page: recorded, not hosted** (2026-12-23): `/tallied/demo/` is the real web
  app built with `--mode demo`, answering from API responses recorded off a `tallied demo`
  instance when the page is published. No public server to run or protect, and the UI can't
  drift from the app. Read-only; the clock stays on the recording's day, so it never looks
  empty. Search runs in the browser (`frontend/src/demo/search.ts`, a port of
  `domain/search.py`: change both). Bank connections, import, exports and passwords are left
  out, so nobody types real details into it. Hash addresses, because GitHub Pages can't
  answer deep links. Next, if wanted: category edits kept in the browser.
- **Trade Republic through pytr** (2026-12-13): no FinTS, no official API, so the
  community client pytr (MIT) is used as an optional extra, behind its own read-only
  allowlist (`importers/traderepublic/guard.py`): pytr itself can trade and pay out. v2
  web login (confirmed in the app, no browser-made WAF token, phone stays logged in);
  cookies kept encrypted in `broker_connections`. Trades are booked as transfers between
  a cash and a depot account (fees and taxes apart) until trades get their own model.
  Accepted risk: Trade Republic can break it at any time; the sync then fails visibly.
- **Enable Banking for banks without FinTS** (2026-12-19, Timmy; first for Revolut): a
  licensed PSD2 aggregator, picked over reverse-engineering Revolut's app API (no
  maintained client, risk of the account being frozen) and over GoCardless (no new
  sign-ups). Each instance uses its own Enable Banking application in the free restricted
  mode (own linked accounts only); the app ID and key are an encrypted `AppSetting`.
  Accepted: transactions pass through Enable Banking (they say they don't store them).
  Read-only allowlist in `importers/enablebanking/guard.py`. Consent on the bank's page,
  back to `/api/open-banking/callback` (the state is the credential, so it works from the
  phone app's browser too). User-started syncs send PSU headers (all the bank requires or
  none), so the 4-a-day unattended limit doesn't apply; the worker syncs every 12 h.
  Accounts are keyed by Enable Banking's identification hash, so a renewed consent keeps
  them; currency accounts sharing one IBAN (Revolut) get separate Tallied accounts.
- **Duplicates across sources** (2026-12-23, Timmy; `domain/duplicates.py`): a booking or a
  whole account known from Finanzguru and from a bank connection is merged automatically
  when certain, otherwise suggested. Bookings pair only across different sources (one source
  lists a booking once, so equal ones there are real). Certain: same amount and account,
  no contradicting IBAN, and within 1 day with a matching payee/reference/text, or up to 5
  days if both sources cover both dates; with only amount and day agreeing, just when no
  other booking fits. Accounts, connected or not (changed the same day): at least 5 matches
  with 3 different amounts, 80% of the shorter and half of the longer list in the period both
  cover, most with a matching payee or text (else PayPal looks like the bank account it is
  funded from). Two accounts of one connection or one Finanzguru file are never the same.
  Two files (CSV, camt, MT940) of one account in different wording follow the same limits.
  The older account stays; a connected one's balance counts. Refund links move to the copy that
  stays. Pairs that would lose something (refunds that don't fit, two different splits, a
  split against a transfer) aren't merged until the user changes one of them. Merges can't be undone, but the dropped booking is in the audit log.
- **Raw bank data is kept unchanged** (append-only), separate from the editable data, so
  imports can be replayed and nothing is lost.
- **A split never replaces the real transaction** (2026-12-23, Timmy: "we never just have
  fake transactions"): the transaction group is the booking, its rows are parts that always
  add up to it and share its date, accounts and currency, and every list shows the whole
  above its parts. Bank records stay linked when parts are removed, and imports compare a
  group's total, so a split booking is never imported again. No parent row in the
  `transactions` table: balances and reports sum parts and would count it twice. A part's
  category isn't remembered for the payee. Splits from Finanzguru lock the parts' categories,
  so rules don't flatten them; a split or merge made in Tallied wins over the file's.
- **Refunds are links** (2026-12-23): `refund_of_id` on the incoming part points to the
  expense part. Reports, budgets and the forecast count the expense less its refunds, on the
  expense's date, and leave the refund out of income; balances and the bookings themselves
  don't change. One incoming part belongs to one expense and can't exceed it: a payment that
  covers several is split first.
- **Shared expenses are an account per group** (2026-12-25; `importers/shared/`): Splitwise's
  CSV and Tricount's sharing link give the same entries. The group's account gets only what an
  entry changes between the user and the others, so its balance is the app's. The others' part
  of what the user paid is a refund of the bank's booking (nothing is booked twice), and
  settling up is linked to the bank's booking as a transfer. A bank booking has to agree on the
  exact amount, from 3 days before to 7 after; the closest wins, one sharing a word with the
  entry first, and several payees fitting equally means none is taken. Payments not found are
  reported, not booked: the refund alone would be income that never was. A file is the whole
  group, so entries missing from a later one are taken back. In a Splitwise file with two
  payers it isn't known who paid what; such an entry of the user's is reported too. Tricount
  dropped its file export, and its service (`api.tricount.bunq.com`) is undocumented: requests
  are allowlisted to starting a session and reading one group, and the link, which also allows
  editing, isn't stored. It answers only its own app in a recent version (approved by Timmy),
  so `_APP` in `tricount.py` needs a newer version and build number when it says to update.
  The preview is the real import, rolled back. Finanzguru Split was built and taken out again
  (2026-12-25, Timmy's call): it has no export, its personal data download holds only the entries
  added from the user's own devices, and its group link shows nothing outside the app.
- **Assistant API**: an AI assistant may read everything and write categories, tags,
  notes, payee names, rules and contracts. It may not delete transactions or change
  amounts/dates. The user's own edits always win over automatic ones.
- **AI only through MCP** (2026-12-23, Timmy): no built-in AI features with the user's own
  model key ("bring your own key") for now. With MCP the user picks the assistant and
  model, and Tallied itself never sends financial data to a model provider and needs no
  chat UI, prompts or provider support. Considered and left out: a model as the last
  categorisation step, and plain-language search.
- **Login for the MCP server** (2026-12-23, Timmy): OAuth, so cloud-hosted assistants can be
  added by address and each user approves their own. Served by the web app, off unless
  `TALLIED_MCP_PUBLIC_URL` is set; that address may differ from the app's, which can then stay
  private. Only client ID metadata documents, no dynamic registration (deprecated, and an
  open write endpoint). Small own routes, as the MCP SDK has no server side for these
  documents. Design: [`mcp-login.md`](mcp-login.md).
- **Full history**: FinTS gives what the bank still holds (often up to 2 years); older
  data comes from statement PDFs/CSV exports, including exports from other apps
  (categories carried over).

- **Feature scope modelled on Firefly III** (2026-12-07): double-entry accounts, splits,
  rules, subscriptions, budgets, piggy banks, reports, webhooks, REST API; plus FinTS sync,
  subscription detection, forecast, learned categorisation and an assistant API.
- **Stack** (2026-12-07, no owner preference; chosen for fit): Python 3.13 + FastAPI +
  SQLAlchemy 2/Alembic, PostgreSQL; React 19 + TypeScript + Vite, TanStack Query, Tailwind
  v4, Recharts. PWA first; ntfy for push (works without Google services). Docker image and
  Nix flake with a NixOS module. Reasons per item in [`PLAN.md`](PLAN.md) §2.
- **Changed while building** (2026-12-07):
  - Job queue: a small own queue on PostgreSQL (`SELECT … FOR UPDATE SKIP LOCKED`, ~150
    lines) instead of Procrastinate: fewer dependencies, sync SQLAlchemy throughout.
  - UI kit: own components on Tailwind instead of shadcn/ui; no visx (Recharts covers
    area, bar, donut and Sankey).
  - English only for now (no Lingui yet); dates and amounts use the browser locale.
  - Password login only; passkeys later. No sign-in from a proxy header (removed
    2026-12-08: a finance app shouldn't trust whatever proxy sits in front of it, and it
    put people into a second, passwordless account).
  - The MCP server is a thin client of the REST API with a scoped token, so it can never
    do more than that token allows.
- **CSRF** (2026-12-08): writes without an API token need the `X-Tallied-Client` header and,
  where the browser sends it, `Sec-Fetch-Site: same-origin`. Needed because the session
  cookie is attached to every request from the user's browser, and SameSite cookies don't
  separate services on different ports of one host.
- **Supply chain**: pnpm installs only versions published at least a day ago
  (`minimumReleaseAge`); the Nix build uses nixpkgs' Python packages, and CI runs the test
  suite against both those and `uv.lock`.
- **Money is never a float**: `Decimal` / `NUMERIC(20,4)` / strings in JSON.
- **Native app instead of a WebView wrapper** (2026-12-09): `mobile/`, Expo (React Native) +
  TypeScript, one code base for Android and iOS, on the same API as the web app. Chosen over
  a TWA/WebView shell for a phone-native feel (gestures, sheets, haptics, biometric lock)
  and over Kotlin/Swift to keep one language with the web frontend. It signs in once with
  the password and keeps only an API token (admin scope, so edits count as the user's and
  lock fields like the web app's) in the Keystore/Keychain; bearer auth skips the CSRF check.
- **App distribution: GitHub Releases + Obtainium** (2026-12-09): no Play Store account,
  works without Google services, updates are signed with one key held in repository
  secrets; tags `android-v*` keep app releases apart from server releases. iOS needs an
  Apple account and is left to EAS/TestFlight, a Mac, or AltStore ([`mobile.md`](mobile.md)).
- **App releases happen on merge** (2026-12-09, as in the owner's other Expo app): a merge
  to main that changes `mobile/app.json`'s version is tagged and built by CI, after the pull
  request's version check; no tags by hand. versionCode = (major·10⁶ + minor·10³ + patch)·100
  + N, N = beta number or 99 for a release, so `-beta.N` prereleases sort first. (0.1.0 was
  released under an earlier scheme with versionCode 1000; every new code is higher.)
- **App release builds without R8** (2026-12-09): Expo's template minifies Android release
  builds, and Expo modules warn that this can break native types crossing to JavaScript, in
  ways a debug build never shows. `mobile/plugins/android-build.js` turns it off; the APK is
  a few MB larger. The app's JavaScript runs on Hermes, which lacks some `Intl` APIs a browser
  has (`RelativeTimeFormat` crashed 0.1.0 after sign-in), so `src/lib` avoids them and has
  tests that simulate their absence.
- **App APK: arm64 only, native code compressed** (2026-12-09): the default builds four
  CPU variants (two of them only for emulators), which made 0.1.1 117 MB; one variant and
  compressed native libraries (Android unpacks them on install) make the download a fraction
  of that. 32-bit-only phones can't install it; add an armeabi-v7a APK if one ever needs to.
- **App design: Material 3, adapted on iOS** (2026-12-13): the app follows Material 3
  (m3.material.io) on both platforms, as Google's own iOS apps do, instead of a second,
  Apple-style design that would double the UI and can't be tested without a Mac. Colours
  are a Material scheme generated (`@material/material-color-utilities`) from a seed:
  Tallied's teal (`#0d9488`), or on Android 12+ the wallpaper colour read by the local
  module `mobile/modules/system-colors` (dynamic colour; the user can switch back). Money
  colours (green/red/amber) are fixed. Text is the system font (Roboto, SF) on the Material
  type scale; the web app's Inter/Instrument Serif are no longer bundled. On iOS the app
  keeps the platform's switch, alert, navigation bar, back gesture and row chevrons, and
  drops Material's Roboto-tuned letter spacing. Icons stay Lucide (shared names with the
  web app's category icons).
- **No approval inbox in Tallied** (2026-12-23): assistants already ask before they use a
  tool, so a "proposal mode" here would mean approving twice. Tallied limits what an assistant
  may do (scopes, only `read` ticked at first) and shows what a rule would change before it is
  saved (`POST /api/rules/preview`, MCP tool `preview_new_rule`), so the assistant's own
  question can say so.

## Open

- Details are decided per milestone; see [`PLAN.md`](PLAN.md) §16 for the order.
- The MCP login still has to be tried with Claude on the web, a phone and Claude Code
  ([`mcp-login.md`](mcp-login.md), step 4).

## Status

- 2026-12-07: repository created; README, license (MIT), these notes.
- 2026-12-07: implementation plan written ([`PLAN.md`](PLAN.md)).
- 2026-12-07: backend (ledger, importers for CSV/camt/MT940, read-only FinTS sync with
  decoupled TAN, rules, subscription detection, budgets, forecast, notifications, MCP
  server) and frontend (all main pages) built; 50 backend tests.
- 2026-12-08: packaging: Nix package + NixOS module (+ VM test), Docker image + compose,
  CI. Operator docs in `docs/`.
- 2026-12-08: Excel (.xlsx) import through the CSV wizard (exports of other finance apps,
  categories carried over); smarter decimal-separator detection.
- 2026-12-08: security hardening (CSRF header check, login rate limit, CSP); declarative
  users and notification channels in the NixOS module.
- 2026-12-08: cold start and everyday use: known-merchant categorisation for a first
  import, "file the payee's other transactions too" after categorising one, CSV exports of
  six common German banks recognised as they are, monthly recap notification, CSV/JSON
  export, savings goals UI, ZIP size limits on imports. 75 backend tests.
- Holdings: FinTS HKWPD snapshots (or entered by hand) per depot; depots count at market
  value from their latest snapshot, the cash forecast excludes them.
- 2026-12-08 (later): "charged twice?" alert, cancellation letters, Paperless-ngx link
  (owner's session only), money flow by income subcategory, fix for a blank page after
  client-side navigation in current Chromium (window.scrollTo returns a Promise there), and
  a browser smoke test in CI (`e2e/smoke.cjs`). 96 backend tests.
- 2026-12-09: native app for Android and iOS in `mobile/` with full feature parity (all
  pages, transaction editing, import, FinTS sync with TAN, settings), biometric lock, light
  and dark theme; signed APK releases via `.github/workflows/android-release.yml` for
  Obtainium, CI build of an unsigned APK on pull requests ([`mobile.md`](mobile.md)).
- 2026-12-13: Trade Republic sync through pytr (optional extra): timeline into a cash
  account, trades as transfers to a depot account, positions at market value; login
  confirmed in the app; read-only allowlist. 167 backend tests.
- 2026-12-19: other banks (Revolut first) through Enable Banking: admin enters the
  application, users connect on the bank's page and sync; consent reminders; a booked
  entry now replaces its pending version by bank reference too (it stayed pending when the
  source keeps the reference). App 0.2.2 connects too: approval in an in-app browser
  session; a `.app` suffix on the (hashed) state makes the callback return to
  `tallied://settings/banks`. 190 backend tests.
- 2026-12-20: web bank connections page unified: one list for FinTS, Enable Banking and
  Trade Republic (the method is only a small label), one plus button that opens "Add a
  bank": pick the bank (Enable Banking's list per country, Trade Republic, or "not listed?
  use the bank code" for FinTS), then the credentials that bank needs; a German bank in
  Enable Banking's list can switch to bank code and PIN. Admin setup (FinTS product ID,
  Enable Banking application, pytr) moved to a "Connection methods" card. The app's
  screen works the same way (plus in the header, one "Add a bank" sheet); its Enable
  Banking application is still set up in the web app.
- 2026-12-20: app 0.2.4 sets up the Enable Banking application too (Connection methods →
  Set up: pick the `.pem` with the document picker, copy the redirect URL), so everything
  the web app does, the app does: a check of every API call each client makes found this
  the only gap.
- 2026-12-23: duplicates between Finanzguru and bank connections: automatic merging of
  accounts and bookings, a Duplicates page, merging by hand (web and app 0.2.9).
  Merging two copies of a transfer a rule made puts one back into the opening balance; a
  rule's target follows a merged account; a booking whose accounts the user chose is never
  merged into a rule's transfer.
- 2026-12-23: "Add a bank" was very slow for Germany (1,000+ banks, every row and full-size
  logo drawn, all again per keystroke). App 0.2.5 uses a virtualised list, sorts once and
  asks Enable Banking for 96 px logos; the web page adds rows while scrolling. The web list
  shows a plain icon: the CSP (`img-src 'self'`) always blocked the logos there.
- 2026-12-23: an Enable Banking approval that shares no accounts (not linked to the
  restricted application) is an error now; the callback used to report success and the
  first sync cleared the warning. Its session is ended, so clients offer Approve. The API
  can't tell which banks or accounts are linked, nor that some were left out.
- 2026-12-23: app 0.2.6 keeps the open screens mounted while locked: the lock screen covers
  them (a window overlay on iOS, a modal on Android) instead of replacing them, so
  unlocking returns to the same screen. A cold start still locks before anything is mounted.
- 2026-12-23: splitting transactions and refunds in the web app and the mobile app, splits
  imported from Finanzguru. App 0.2.7. 212 backend tests.
- 2026-12-23: PayPal goes through Enable Banking (its own API needs a business account).
- 2026-12-23: rule action `transfer_to_account` and a suggestion for it
  (`automation/transfers.py`), instead of PayPal-specific code in the sync: the user sees and
  controls it, and it fits any own account the bank names only by the service. PayPal reports
  a purchase funded from the bank without the funding, so the bank's debit becomes the
  transfer; accounts that do report the incoming side (Revolut) get both (merged then, linked since 0011). Transfers for
  bookings of an account's first sync come out of its opening balance, which had made up for
  them. Such rules need `write:transactions`, so an assistant's rules token can't make them.
  Split bookings and expenses with a linked refund stay as the user arranged them.
  App 0.2.8 has the action and the suggestion too.
- 2026-12-23: read-only demo on the home page, built and recorded by the Pages workflow; CI
  walks it with the smoke test.
- 2026-12-23: login for the MCP server (OAuth), connected assistants in the web app and the
  mobile app (0.2.10); a new password now signs out other browsers and disconnects
  assistants. Tested with the MCP SDK's own client (2.x) and the tools on SDK 1.26 (nixpkgs).
- 2026-12-23: Firefly III import (`importers/firefly.py`), format taken from Firefly's
  `ExportDataGenerator`: formula-escaped amounts (`'-1.00`), direction from the account
  types, not the sign. Decisions: rows on or after an account's first bank-synced booking
  are left out (dates and texts differ too much to always recognise the same booking) and
  the opening balance absorbs the older ones; a transfer is never booked into an account
  that is synced or skipped; the account mapping is remembered in the batch stats
  (`source_account`), and undo restores the opening balance. Reconciliations are ordinary
  bookings. Not tried with a real export yet. An account that turns out to be one the bank
  already syncs is merged into it (`duplicates.absorb`), and undo still keeps the bank's balance.
- 2026-12-23: `/imports/detect` returns `source` (what the file was recognised as, or null);
  `format=csv` skips recognition for mapping by hand. Web and app show it.
- 2026-12-25: transfers get a sign and a dimmed green or red only from one account's side (its
  page, the search `account:<id>`, and the details opened from there); across accounts they
  stay neutral, "from → to", since nothing was gained or lost. Spending is full red (it was plain
  text), or a transfer out would stand out more than an expense. App 0.2.11.
- 2026-12-25: `origins` on transactions (`domain/origins.py`) come from the raw records, not from
  `created_by`, which only knows who brought a booking first. A new connector must be added to
  `CONNECTIONS` there and in both `lib/origins.ts`; any other import source counts as a file.
  The files' own category is "set by the imported file", no longer "by the bank". App 0.2.12.
- 2026-12-25: the owner decided: one record per bank booking, so a transfer both statements list
  is two linked transactions (`linked_id`), no longer one joined. `side` says which account a
  booking belongs to and changes; null means it is the only record and counts for both. Always
  use `ledger.leaves`/`enters`/`touching` for "the account's bookings", not `source_id` or
  `destination_id` alone. Imports still match first and then call `transfers.separate`, which
  gives the second account its own booking from its raw record; migration 0011 does the same
  for old data and stops if any balance would change. Found by an own IBAN on either side, a
  rule, or Finanzguru's flags; two bookings where neither names the other account are left
  alone (too easy to get wrong) and are linked by hand. Unlinking or linking by hand locks
  `provenance.accounts`, so nothing automatic undoes it. Undoing an import leaves the other
  booking counting for both accounts; deleting one, or resetting an account, leaves it
  counting for its own only. Firefly's transfers stay one entry, as Firefly has them.
  App 0.2.13.
- 2026-12-25: totals across currencies (`domain/currencies.py`): amounts stay in their own
  currency, and only sums are converted, in Python, grouped by currency and day. Income and
  spending use the rate of the booking's day; balances that of the day shown; what is still to
  come today's. No rate: the amount is left out and its currency named in `unconverted`, never
  added as it is. The clients add up a few totals themselves (accounts, budgets, subscriptions)
  with the factors from `/insights/currencies`. Rates (`tallied/rates.py`) come from Frankfurter,
  as the ECB's own list lacks the dong; every request asks for all currencies and a fixed
  10 years (weekly, then daily), which says nothing about the user. Accounts by hand were always
  in euros, so the currency can be edited; bookings in the account's old currency follow.
  Savings goals have no currency of their own, Phoenix wants them in the main one; changing it
  leaves their numbers as they are. App 0.2.15.
- 2026-12-25: pending bookings a connection stops listing are removed (`importers/unlisted.py`).
  Only a complete fetch that covers the booking's day counts, and only after three days,
  because banks drop a pending booking over a weekend before they list the booked one. Syncs
  reach back to the oldest pending booking (at most 80 days) for this; bookings the user
  deleted in that stretch stay deleted. Kept: ones entered by hand or from a file, and ones
  with the user's notes, a refund or a transfer link made by hand. A category or tags don't
  keep one. Removals are in the audit log, and a booking the bank lists again comes back.
- 2026-12-25: FinTS fetches have no end date any more: banks date weekend card payments on the
  next banking day, so "until today" hid them. The MT940 fallback now reads the pending part
  (MT942) too, through our own `fints/client.py`, since python-fints leaves it out or mixes it
  with the booked ones. A bank may list such payments among the booked ones, so whatever is
  dated after today is pending; ones imported as booked before this rule become pending at
  the next sync, and booked again once their day has come. In camt, only the status BOOK (or
  none) is booked. A bank may also date a waiting payment "today" every day: an entry with the
  same text and amount as a booking up to 5 days away that is gone from a complete fetch is
  that booking, moved. The log has a line per recent entry (list, status, dates, codes; no
  names or amounts) to see how a bank marks them.
- 2026-12-26: raw records keep the source's own words too: every importer sets `Entry.original`
  (camt XML, MT940 lines, the JSON of an API, a file's row by column name). It is not part of
  the content hash, so it can change without making a booking new, and `pipeline.py` adds it to
  older records when the source lists the booking again. A new importer must set it. Shared
  expenses keep it on `SharedEntry`; the group's key is taken out of Tricount's answer first. Shown under
  "Original data" (`GET /transactions/{id}/raw`); app 0.2.17.
- 2026-12-26: bookings in another currency than their account's (Phoenix: show the original and
  the conversion). The amount stays as booked; `ledger.balances` and `daily_changes` convert it
  at its day's rate, each booking rounded to the cent, so a balance is the sum of the values
  shown (`in_accounts`). The bank's own rate differs, so for accounts with such bookings every
  sync moves the opening balance to match the bank (`ledger.follow_bank`); a real gap in one of
  those isn't reported as "not in sync". Rates that arrive or change between two syncs shift
  the balance until the next one, and an account whose connection has ended keeps the
  difference. Banks may say `XXX` or nothing for an account's currency: its first bookings
  decide (`ledger.settle_currency`), else the main currency; migration 0013 did the same for
  accounts already here. `domain/currency_codes.py` holds the list to choose from (ISO 4217,
  names as Frankfurter has them); codes a bank sends that aren't in it are kept. App 0.2.18.
- 2026-12-29: imported files are kept byte for byte (`import_files`, migration 0014) and can be
  downloaded (`GET /imports/{id}/file`). They are in the database, so backups have them; the same
  file is stored once per user. Undoing an import keeps its file, wiping the user's data
  deletes it. A sharing link (Tricount) has no file. App 0.2.19.
- Next: YNAB import, OFX import, passkeys, i18n (de); in the app: share target, quick-add tile, widget.
