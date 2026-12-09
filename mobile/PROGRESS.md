# Mobile app: progress

Working file for the overnight build of the Tallied mobile app (Expo / React Native, one
codebase for Android and iOS). An hourly scheduled task resumes work from the first
unchecked item. Remove this file (or mark DONE) when the app has reached parity.

## Job spec (so a resumed session has it all)

- Expo SDK 58 + Expo Router + TypeScript in `mobile/`, pnpm (hoisted, `minimumReleaseAge`).
- Parity with the web app: every page and feature. Native, polished: Tallied's design
  tokens (teal accent, warm paper light theme, deep dark theme, Instrument Serif display
  numbers + Inter), dark mode, charts (own SVG), pull-to-refresh, empty/loading/error states.
- Read-only towards banks: no payment or transfer code paths.
- Auth: password login → the app creates an `admin`-scoped API token named after the device,
  stores it in SecureStore and drops the cookie session. Revocable under Settings → API tokens.
- Distribution: GitHub Releases + Obtainium. `.github/workflows/android-release.yml` on tag
  `android-v*` (and workflow_dispatch): prebuild + `assembleRelease`, signed with keystore
  from secrets `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`,
  `ANDROID_KEY_PASSWORD` (fail if missing, never a debug key), asset `tallied-<version>.apk`,
  versionCode derived from version. CI job builds an unsigned APK on PRs touching `mobile/`.
- Docs: `docs/mobile.md` (keystore, secrets, release, Obtainium setup, iOS options), update
  `docs/android.md`, `docs/NOTES.md`, `CHANGELOG.md`. Small commits, push to
  `claude/trusting-franklin-b81io8` after each step. No PR unless asked.
- Finally: mark DONE here, disable the hourly scheduled task ("Resume Tallied mobile app
  work"), summarise for the user (incl. reminder: create keystore + secrets, push first tag).

## Checklist

- [x] Scaffold Expo app, dependencies
- [x] Foundation: theme tokens, fonts, API client (token auth), query client, formatting
- [x] Server setup + login (+ first-user sign-up), biometric lock, logout
- [x] UI kit: Card, Button, Input, Sheet/Modal, Badge, Progress, Money, Skeleton, Empty, ErrorNote, CategoryDot, Segmented, Toast
- [x] Charts: balance area, cash-flow bars, category donut, sankey-ish flow, budget progress
- [x] Overview (dashboard): net worth + chart, uncategorised banner, month cards, cash flow, categories, budgets, upcoming, accounts, latest
- [x] Transactions: infinite list, search with filters (is:uncategorized etc.), bulk select (category/tags/reviewed), CSV export
- [x] Transaction sheet: details, edit category/tags/notes/payee/date/amount, splits, similar ("file the others too"), rule from transaction, documents (Paperless), delete
- [x] New transaction (withdrawal/deposit/transfer)
- [x] Accounts list (grouped, net worth), create/edit/delete/merge/reset, account detail with balance history + transactions, holdings
- [x] Budgets: list with progress, create/edit/delete
- [x] Savings goals
- [x] Subscriptions: list by status, detect, confirm/dismiss/cancel/edit, cancellation letter, upcoming
- [x] Reports: cash flow, categories, payees, net worth, forecast, money flow
- [x] Rules: list, create/edit (triggers/actions), apply, from transaction
- [x] Import: file picker, detect, preview, mapping, import, history (undo), profiles
- [x] Settings: profile, categories, tags, banks (FinTS connections, sync, TAN), notifications channels, API tokens, users (admin), activity/audit, jobs, export, danger zone
- [x] Notifications (events) inbox with unread badge, deep links
- [x] Search / command palette
- [x] App icon, splash, adaptive icon
- [x] Tests (unit), typecheck, lint
- [x] Web build screenshots against demo backend; polish
- [x] Android: local APK build check (release APK builds; unsigned without secrets, signed with TALLIED_KEYSTORE)
- [x] CI + release workflow, docs, NOTES, CHANGELOG
- [x] DONE
