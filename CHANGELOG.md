# Changelog

All notable changes. Tallied follows [semantic versioning](https://semver.org) once it
reaches 1.0; until then minor versions may change behaviour (always noted here).

## Unreleased (0.1.0)

First version.

**Demo**
- Try the web app without installing it, on the home page: made-up data, nothing is saved.

**Ledger and imports**
- Double-entry ledger: accounts, split transactions, transfers, categories with
  subcategories, tags, notes; raw bank data kept next to your edits.
- Split a transaction into parts, each with its own category, tags and notes, in the web app
  and the mobile app. The real transaction stays on top with the amount the bank booked, in
  lists too, and its parts always add up to it; the split can be changed or undone.
  Changed in the API: the parts of a transaction share its date, accounts and currency,
  transfers can't be split, and a part's amount changes only through
  `PUT /api/transactions/{id}/split`. The CSV export has two new columns at the end,
  `transaction` and `refund_of`.
- A transfer between your accounts that both statements list stays two transactions, one per
  account, each with its own date and text, linked to each other; neither counts as income
  or spending. Tallied links them by itself. In the details you can open the other side,
  unlink the two (they then stay apart) or link two transactions by hand, even if the
  amounts differ (fees, currencies). If only one statement lists the transfer, that one
  transaction counts for both accounts. Transfers joined into one so far are separated when
  the server updates, without changing any balance. Search with `is:linked`. New in the API:
  `side` and `linked` on transactions, `GET /api/transactions/{id}/link-candidates` and
  `PUT`/`DELETE /api/transactions/{id}/link`; the CSV export has a new last column,
  `linked_to`. Changed: `account:` and an account's list show only its own side of a linked
  transfer, and resetting an account no longer deletes the other account's side.
- Transfers show which way the money went: a dimmer green with a plus or red with a minus,
  counted in the day's total only inside one account. A transfer that is one transaction for
  both accounts stays neutral in lists of all accounts, with "from → to".
- Spending is red, as income is green: in lists, transaction details and import previews.
- See where a transaction came from: lists mark the ones from a connection and the ones
  imported from a file, the details name the connection or file, and "From a file" and "From a
  connection" (`origin:file`, `origin:connection`, `origin:manual`) show only those. A booking
  known from both has both marks. New in the API: `origins` on transactions.
- "Original data", folded away at the bottom of a transaction's details, shows exactly what the
  bank or the imported file said (the camt XML, MT940 lines, CSV columns or the service's
  answer) next to what Tallied read from it, for every import it came from, with a copy button.
  Transactions imported before this have only what Tallied read; the original is added when a
  sync or a file lists them again. In the app from 0.2.17. New in the API:
  `GET /api/transactions/{id}/raw`.
- Refunds: link money that came back (a friend paying their share, a returned order) to the
  expense, or the part of one, it was for. Reports and budgets then count only what was left
  to pay, in the month of the expense, and the refund isn't income; account balances don't
  change. Search with `is:refund` and `is:refunded`.
- Several currencies: net worth and its history, reports, budgets, the forecast, subscriptions
  and the sums of a search are in your main currency, converted with the exchange rate of the
  time, instead of adding up dong and euros as if they were the same. An amount without an
  exchange rate is left out, and the page says so. Accounts can be created in any currency, and
  the currency of an existing one can be corrected (its bookings follow); an account none
  of whose bookings are in its currency is pointed out. Files without a currency column are
  in the account's currency, and a detected subscription has the currency of its payments.
  Rates come from frankfurter.dev, fetched for all currencies at once, so nothing about your
  accounts is sent, and only if you have more than one currency; `TALLIED_EXCHANGE_RATES_URL`
  names another server or turns it off. New in the API: `GET /api/insights/currencies`,
  `unconverted` and `currency` next to totals.
- A transaction in another currency than its account shows both: the amount as booked and what
  it is worth in the account's currency at that day's exchange rate, which is also what the
  account's balance and its chart count. For an account with a bank connection the opening
  balance takes the difference to the bank's own rate, so the balance stays the bank's.
  Currencies are chosen from a list, and only real ones are accepted. An account whose bank
  names no currency (`XXX`) gets the one of its transactions; the update
  corrects those already here. New in the API: `GET /api/currencies`, `in_accounts` on
  transactions; `mismatched_accounts` in `GET /api/insights/currencies` lists only accounts
  without any booking in their own currency.
- Pending payments that are never booked (a released hotel deposit, or a payment booked at
  another amount) are removed once the bank has stopped listing them for three days, unless
  you wrote a note on them or linked them yourself.
- Pending payments over FinTS: ones the bank dates after today (card payments on a weekend)
  and ones from banks that only send MT940 are imported too, and stay pending until that day
  even if the bank lists them among the booked ones. Any status but "booked" counts as pending,
  and a waiting payment that the bank dates anew every day stays one transaction.
- Bank sync over FinTS (German banks), read-only by construction, with app approval
  (decoupled TAN) and reminders before the 90-day approval runs out.
- Trade Republic sync through pytr (optional `traderepublic` extra; unofficial API):
  card payments, transfers, interest and dividends are bookings on a cash account; buys,
  sells and savings plans are transfers to a depot account, so investing is never income
  or spending; fees and taxes are separate expenses; depot positions at market value.
  Login confirmed in the Trade Republic app, phone stays logged in; read-only allowlist
  blocks orders, savings plans and payouts. See `docs/traderepublic.md`.
- Other banks (e.g. Revolut) through Enable Banking with your own free application:
  connect on the bank's own page, transactions and balances read-only (allowlist blocks
  payments), accounts per currency, reminders before the consent ends and a Renew button.
  See `docs/openbanking.md`.
- A bank approved through Enable Banking whose accounts aren't linked to your application
  there no longer looks connected with 0 transactions: Tallied says what to do and offers
  Approve again. Existing connections like that show it after their next sync.
- Bank connections page: all connections in one list, and one plus button to add any
  bank: choose it from a search list, then log in the way it needs (bank's own page, bank
  code and PIN, or phone and PIN). The list stays quick with Germany's 1,000+ banks. Server setup sits under "Connection methods" for admins.
- Pending bookings whose source keeps the same reference when booking them now turn into
  booked ones instead of staying pending.
- File imports: CSV and Excel with a mapping wizard (exports of Sparkasse, Volksbanks, DKB,
  ING, comdirect and N26 recognised as they are, including the file's own account),
  camt.052/053 (also zipped) and MT940. Finanzguru exports (Excel or CSV) are imported
  account by account, with Finanzguru's categories, tags and notes (as Tallied tags and
  notes; re-importing a file adds them to bookings already imported, never overwriting a
  note you wrote) and contracts; bookings
  split in Finanzguru arrive as one transaction with the same parts (re-importing a file
  also splits bookings imported whole before, unless you chose their category or split
  yourself), and later bank syncs recognise them by their total; the opening balance comes from Finanzguru's running balance, and
  the result shows whether Tallied's balance matches Finanzguru's. Transfers between the
  file's accounts become transfers (left out of income and spending) even without IBANs.
  Both sides must agree: a row whose counterparty IBAN names another account never pairs
  with a third account's booking, equally close candidates in two accounts pair with
  neither, and a booking naming an account whose rows are in the same file, but that has
  no matching booking there, stays an ordinary booking instead of inventing one.
  Re-imports and overlaps with the bank sync never
  create duplicates; every import can be undone. The import list shows every import that is
  still active (a multi-account file is one entry with one Undo), plus "Undo all".
- Download the file you imported again, exactly as you uploaded it (an Excel file stays an
  Excel file): from the import list, and from "Original data" of a transaction. It stays after
  the import is undone; resetting all data deletes it. Files imported before this weren't kept:
  import one again to add it. New in the API: `GET /api/imports/{id}/file`, and `file` on
  imports and on the raw data of a transaction.
- Firefly III exports (the transactions CSV) are imported account by account, with
  categories, tags, notes, splits, transfers, loans and opening balances. Where a bank
  connection already covers an account, only older transactions are imported and the
  balance stays the bank's. Transfers between currencies stay two bookings. Budgets, rules
  and recurring transactions are not imported.
- Shared expenses from Splitwise (the CSV of a group) and Tricount (a sharing link). A group
  becomes an account whose balance is what the others owe you. What others paid counts with
  your share; what you paid is matched with the bank's booking, of which only your share
  counts as spent; paying each other back is a transfer. Before importing you see what will
  happen to each entry and which bank payment it matched, and can reject a wrong match.
  Payments the bank doesn't show are
  listed and left out, or booked in an account you choose (cash). Importing a group again
  follows what was changed or deleted in the app, and an import can be undone. Tricount has no
  official way to read a group, so this may stop working.
- The import page says what a file was recognised as (Finanzguru, Firefly III, Sparkasse,
  Volksbank, DKB, ING, comdirect, N26, a saved mapping) and is ready to import; "Map columns
  yourself" overrides it. Files it doesn't recognise start with the column mapping.
- Duplicates between a Finanzguru export (or another file) and a bank connection are merged
  by themselves, after each import and sync: if the connection created a second account
  because Finanzguru gave no IBAN, both accounts become one (you get a notification), and
  bookings the two sources date up to 5 days apart are recognised. Your own edits stay,
  Finanzguru's categories replace automatic ones, tags and notes are combined, and the
  balance stays the bank's. Less certain pairs are listed under "Duplicates" (linked from
  Accounts and Transactions when there are any) to merge or keep. By hand: select two
  transactions → Merge, or account → Edit → "Same bank account as". In the app from 0.2.9.
  This works for any two accounts with the same bookings, also without a bank connection:
  two CSV exports from different apps are recognised in two accounts or in one.
- Undoing an import keeps bookings that another import has too.
- "Start over" (Settings → Profile) deletes all your finance data (accounts, transactions,
  imports, budgets, subscriptions, rules, tags, bank connections; categories back to the
  defaults) after you type your username; login, tokens and notification settings stay.
- API token scopes `write:budgets` (budgets and savings goals, before only with
  `write:transactions`), `sync:banks` (start a bank sync like the nightly one: no logins,
  PINs or TAN dialog) and `as:owner`: a token's edits count as the owner's own and lock
  fields, for a service that applies changes the owner approved. It opens no owner-only
  endpoint (tokens, users, bank connections, settings).
- Logins are usernames (e.g. `timmy`); Tallied never sends email, so it doesn't ask for one.
  Existing logins keep working. `tallied rename-user OLD NEW` changes a username,
  `tallied make-admin USERNAME` makes an admin.
- `tallied set-password USERNAME` sets a new password from the command line (signs them out).
- NixOS: `tallied-admin` works with a root-only secret key or database password file (it read
  them as the service user and failed with "Permission denied").
- Settings → Users (admins): list accounts, add one with a password, rename, make admin,
  set a new password (signs them out), delete. The last admin always stays.
- "Delete account" (Settings → Profile, with username and password) deletes the account and
  everything in it; the only admin can't leave other users without one. Operators can
  delete users with `tallied delete-user USERNAME`.
- "Reset account" (account → Edit) deletes all of an account's transactions, forgets its
  imports so the same files can be imported again, and clears the opening balance.
- Adding a bank with the same bank code and login again reuses the existing connection
  instead of creating another; leftover copies that never synced are removed.
- Repeated transfers of the same amount between own accounts each count once (they used to
  collapse onto the first). Rows that failed in an earlier import are retried, not skipped
  as known.
- Payees sharing a payment provider's IBAN stay separate. Values that aren't IBANs (e.g. an
  app's internal IDs in an IBAN column) are never stored as IBANs.
- When the bank refuses a connection, the error says why in plain words (e.g. product ID
  not accepted, wrong PIN) with the bank's own code and text, and the half-made connection
  is removed.
- The FinTS product ID is entered in the app, Settings → Banks (admins; stored encrypted).
  It is no longer a server setting: `TALLIED_FINTS_PRODUCT_ID(_FILE)` and the NixOS option
  `fintsProductIdFile` are gone (the option now fails with a pointer to the app).
- Depot holdings: fetched over FinTS where the bank offers it (HKWPD), or entered by hand.
  Depots count at market value in balances and net worth, with gains on the purchase
  price and the value over time; the cash forecast leaves them out.
- Dates in the transaction list and on a transaction show the year when it isn't the
  current one, so imported history says which year it's from (web, and app 0.1.4).

**Automation**
- Rule action "Transfer with" one of your accounts, for payments the bank names only by the
  service: PayPal debits, card top-ups, cash withdrawals. If that account's own statement has
  the incoming side, both become one booking. Tallied notices when your accounts keep paying
  another of yours by name (e.g. a connected PayPal account) and offers the rule on the
  overview and the rules page, in the web app and the phone app.
- Rules with dry-run preview; payee memory; a small local classifier; built-in knowledge of
  common German and European merchants for the first import. Your own edits always win.
- After categorising one transaction by hand, file the payee's other uncategorised ones in
  one tap.
- Subscription and contract detection with price-change, missed-payment and
  cancellation-deadline alerts (after the minimum term, the next payment date still
  reachable with the notice period), and a cancellation letter (German or English) to copy
  or e-mail.

**Planning and insight**
- Budgets (week to year, rollover), savings goals with the monthly amount needed, balance
  forecast, reports (money flow from each income source, categories, cash flow, payees, net worth).
- Notifications via ntfy or signed webhooks, including a monthly recap and a "charged
  twice?" alert for matching recent payments to the same payee.

**App for Android and iOS**
- Native app (`mobile/`): overview, transactions with search, bulk edit and splits,
  accounts and depots, budgets and savings goals, subscriptions with cancellation letters,
  reports with money flow and forecast, rules, statement import, FinTS bank sync with TAN
  and app approval, notifications inbox, search, and all settings. Light and dark theme,
  optional fingerprint/face lock; it keeps only an API token, never your password.
- Signed APKs as GitHub Releases (`android-v*` tags), installable and updatable with
  Obtainium; see `docs/mobile.md`. A merge that changes the app's version releases it, and
  `X.Y.Z-beta.N` versions are published as prereleases.
- App 0.1.1: fixes a crash on Android right after signing in (and on every start after
  that); a screen that fails now shows a recovery screen (retry, restart, sign out) instead
  of closing the app.
- App 0.1.2: a much smaller download (64-bit ARM phones only, native code compressed).
- App 0.2.0: new design following Material 3, Google's design system: Material colours,
  type and shapes, a navigation bar with an active indicator, a search bar on the
  overview, grouped lists, outlined text fields with their label in the border, segmented
  buttons, filter chips, Material switches, snackbars and dialogs. On Android 12 and later
  the colours follow the wallpaper (Settings → Appearance → Colours switches back to
  Tallied's teal). Text uses the phone's own font; on iOS, switches, confirmations, back
  navigation and the title bar stay iOS's own.
- App 0.2.1: connect and sync Trade Republic (Settings → Bank connections), with the
  login confirmed in the Trade Republic app or by authenticator code.
- App 0.2.2: connect other banks through Enable Banking (e.g. Revolut): approve on the
  bank's page in an in-app browser, which returns to the app and starts the first sync;
  Renew, Sync now and Remove like on the web. The Enable Banking application itself is set
  up in the web app.
- App 0.2.3: bank connections in one list with one plus button, as on the web:
  choose your bank, then log in the way it needs.
- App 0.2.4: admins set up the Enable Banking application in the app too (Connection
  methods → Set up): choose the `.pem` key file, the application ID fills in from its name,
  and the redirect URL is one tap to copy. Nothing needs the web app any more.
- App 0.2.5: "Add a bank" no longer lags: the list only draws the banks on screen and loads
  small logos. Its search ignores accents ("koln" finds "Köln").
- App 0.2.6: unlocking after a while in the background returns to the screen you were on
  (with open sheets and typed text) instead of the start page.
- App 0.2.7: split a transaction into parts and link refunds, as on the web; lists show the
  whole transaction above its parts.
- App 0.2.8: rules can make payments transfers with one of your accounts ("Transfer with"),
  and the overview and the rules screen offer that rule when Tallied notices such payments.
- App 0.2.11: transfers show their direction inside an account, and spending is
  red, as on the web.
- App 0.2.12: marks, details and filters for where a transaction came from, as on the web.
- App 0.2.16: import shared expenses from Splitwise and Tricount, as on the web.
- App 0.2.19: save or share the original file of an import, as on the web.

**Everything else**
- Paperless-ngx link: a transaction shows the documents that probably belong to it
  (payee name, dates around the booking), searchable. Only in your own session; API tokens
  can't reach Paperless through Tallied.
- REST API with scoped tokens and an MCP server for AI assistants (never moves money).
- Connect AI assistants by address, cloud-hosted ones included: sign in to Tallied, tick what
  the assistant may do, disconnect it any time (Settings → API & assistants, web and app).
  Off unless the operator sets `TALLIED_MCP_PUBLIC_URL`. See `docs/mcp.md`.
- Assistants can preview a new rule before creating it: how many transactions it would change,
  and which (`POST /api/rules/preview`, MCP tool `preview_new_rule`). Rule previews no longer
  list transactions that already have the category.
- Excluding in a search (`-kiosk`, `-category:groceries`) no longer drops transactions where
  that field is empty; `-kiosk` used to find nothing at all. "Make a rule" fills in the
  transaction's category.
- Changing your password signs out your other browsers and disconnects assistants.
- CSV and JSON export; German or English number format.
- PWA, light and dark theme, command palette.
- Packaging: Nix package and NixOS module (with a VM test; the services retry instead of
  staying stopped when a first migration attempt fails, backing off to hourly retries;
  notification channel names may contain spaces), Docker image and compose file.
- Security: CSRF header check, login rate limit, Content-Security-Policy, encrypted bank
  PINs. No sign-in from proxy headers: everyone signs in with a password (the NixOS
  options `trustedUserHeader` and `users` were removed).
