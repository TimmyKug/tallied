# Trade Republic sync (pytr)

Trade Republic has no FinTS and no official API. Tallied can still sync it through
[pytr](https://github.com/pytr-org/pytr), an open-source client (MIT) for the private API
that Trade Republic's own web app uses. It reads your timeline (card payments, transfers,
buys, sells, savings plans, dividends, interest) and your depot's current positions.

> **Unofficial.** Trade Republic doesn't support this and has changed its API before. When
> that happens, the sync fails until pytr catches up; update Tallied (and with it pytr) and
> try again. Your data in Tallied stays as it is.

## What gets booked where

The first sync creates two accounts (rename them as you like):

- **Trade Republic**: the cash account. Card payments, transfers in and out, interest and
  dividends are ordinary bookings, categorised like any other.
- **Trade Republic Depot**: valued at market value from the positions read on each sync.

Buys, sells, savings plans and round-ups are **transfers** between the two, so investing,
and moving between ETFs, never counts as income or spending in reports, budgets or the
cash flow. Order fees and taxes on sales are separate expenses ("Fees & taxes"). Shares
Trade Republic pays for (saveback, bonuses) are income first, then a transfer into the
depot. Share transfers, splits and spin-offs move no money and only show in the positions.

To match transfers from your other banks to Trade Republic, enter your Trade Republic IBAN
on the cash account (Accounts → Trade Republic → edit). Payments from a synced bank to that
IBAN then become transfers too.

## Read-only

pytr can place orders, change savings plans and pay money out. Tallied can't: every
request passes an allowlist in `backend/tallied/importers/traderepublic/guard.py`, which
lets through only the login, a session refresh and seven kinds of read (timeline, event
details, positions, cash, security names and prices). Orders, savings plans, alarms and
payouts are refused before they leave the server; the tests check this.

## Setting it up

**Operator** (once): the connector is an optional extra.

- Docker image: included.
- NixOS module / Nix package: included (`withTradeRepublic ? true` in `nix/package.nix`).
- From source: `uv sync --extra traderepublic`.

The server needs `TALLIED_SECRET_KEY` (as for FinTS): the PIN and the session are stored
encrypted with it.

**You**: Settings → Bank connections → **Add a bank** → Trade Republic, in the web app or the
Android/iOS app (0.2.3 or later). Enter the phone number
and 4-digit PIN you log in with, then confirm the login in the Trade Republic app (or enter
the code from your authenticator app, if you set one up). The first sync reads your whole
timeline, which can take a few minutes for a long history.

This is a web login, like opening app.traderepublic.com: **your phone stays logged in**.
If you also use Trade Republic in a browser, that browser session may end when Tallied logs
in, or the other way round.

## Day to day

The worker syncs about every 6 hours (`TALLIED_FINTS_SYNC_INTERVAL_MINUTES`). Tallied keeps
the web session and refreshes it on every sync. When Trade Republic ends it anyway, you get
a "login needed" notification; open Settings → Bank connections and press **Sync now** to
log in again.

Each sync reads the timeline from 10 days before the last one, so bookings that changed
(pending card payments) are updated; nothing is imported twice.

## Privacy

Tallied talks only to `api.traderepublic.com`. pytr's own logging of every event (payees,
amounts) is turned down to warnings, so it doesn't end up in the server's logs. The phone
number is shown only shortened in the app, and the export leaves out the PIN and session.
