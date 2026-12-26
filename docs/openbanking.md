# Other banks through Enable Banking

Many banks have no FinTS (Revolut, most banks outside Germany). The EU's PSD2 rules make
every bank offer read access to accounts, but only to licensed services. Tallied uses
[Enable Banking](https://enablebanking.com), a Finnish company licensed for this, through
**your own** Enable Banking application. Linking your own accounts is free.

What it reads: each account's transactions (booked and pending) and balance. The first
sync goes back as far as the bank allows (often 90 days to a few years; older data comes
from a file import).

## Privacy

Your transactions pass from the bank through Enable Banking to your server. Enable Banking
says it doesn't store or analyse them; it earns its money from businesses that pay for API
access, not from data. Still, it is a third party, unlike FinTS, where Tallied talks to
the bank directly. If you'd rather avoid that, import your bank's CSV exports instead.

## Read-only

Enable Banking also offers payments. Tallied can't use them: every request passes an
allowlist in `backend/tallied/importers/enablebanking/guard.py` (bank list, consent,
session, account details, balances, transactions). Anything else, payments included, is
refused before it leaves the server; the tests check this.

## Setting it up

**Admin, once:**

1. Sign up at [enablebanking.com](https://enablebanking.com) (email login) and open the
   control panel → **Applications** → register a new application in the **production**
   environment. Let the browser generate the key: it downloads a `.pem` file named after
   the application ID. Keep it safe; it's the application's password.
2. As redirect URL, enter Tallied's callback: your Tallied address followed by
   `/api/open-banking/callback`, e.g. `https://money.example.org/api/open-banking/callback`.
   Tallied builds it from `TALLIED_BASE_URL`, so that setting must be your real public
   address (Settings → Banks shows the exact URL to copy).
3. Click **Activate by linking accounts** and link your own accounts at each bank you want
   to sync. This is Enable Banking's free *restricted mode*: the application can only read
   accounts linked here. (Full activation is for businesses and needs a contract.) For each
   bank you add later, link its accounts here first too. Enable Banking has no way to ask
   which accounts are linked, so Tallied notices only after you approve at the bank: it then
   says no accounts were shared. Link them and press **Approve** again. If only some of a
   bank's accounts are linked, the others are missing without any notice.
4. In Tallied, on the web or in the Android/iOS app (0.2.4 or later): Settings → Bank
   connections → **Connection methods** (admins only) → Enable Banking → **Set up**, choose
   the `.pem` file (the application ID fills in from its name) and save. Steps 1 to 3 work
   from a phone's browser too; the key then lands in its downloads. The row then shows
   the application's name and warns if the redirect URL isn't registered or the
   application isn't active yet.

The key is stored encrypted with `TALLIED_SECRET_KEY`, like bank PINs.

**Each user:** Settings → Bank connections → **Add a bank** (the plus button in the app), in
the web app or the Android/iOS app (0.2.3 or later). Pick the country and the bank (Revolut is listed under
its home country, Lithuania), and continue. You approve read-only access on the bank's own
page (for Revolut: in the Revolut app) and come back to Tallied, which then runs the first
sync. From the phone app, the bank's page opens in an in-app browser and the callback sends
you back to the app (`tallied://settings/banks`).

## What gets booked where

Each account the bank shares becomes a Tallied account on the first sync, named after the
connection and the IBAN's last digits. Accounts in other currencies get their own Tallied
account in that currency (Revolut's pockets share one IBAN; only the first account carries
it, so transfers from your other banks match it). If the bank names no currency for an account,
it gets the one of its transactions. An existing account with the same IBAN
and currency is used instead of a new one. The opening balance is set so Tallied's balance
matches the bank's.

If you already have the account from a file without an IBAN (Finanzguru often exports its own
ID instead), Tallied recognises it by its bookings during the sync and continues that
account: categories, tags and notes stay, and nothing is there twice. With too few bookings
to be sure, it asks under **Duplicates** (linked from Accounts); you can also merge two
accounts yourself (account → Edit → "Same bank account as").

Pending card payments appear as pending and turn into booked ones when the bank books them.
One the bank stops listing without booking it (a released hotel deposit) is removed after
three days, unless you wrote a note on it or linked it to something yourself.

### PayPal

PayPal gets its own account. It reports a purchase as one booking, even when it collects the
money from your bank, and the bank shows that as a debit to "PayPal". Until Tallied knows that
the two belong together, the purchase counts twice.

After three such debits Tallied offers a rule on the overview: "payee contains PayPal → transfer
with PayPal". Review it, choose **Preview** to see what it would change, then **Save & apply to
existing**. From then on the bank's debits are transfers to the PayPal account and the purchase,
with the shop's name, is the expense.

- Debits from before the PayPal account's history stay expenses, as nothing else records them.
- Until the bank's debit arrives, the PayPal balance is negative by that amount.
- The offered rule covers debits only. Money PayPal sends to your bank still shows as income
  there; change its source to the PayPal account by hand.
- If you change a booking's accounts by hand, rules leave them alone.
- Should the PayPal connection stop working, switch the rule off until it's back: its transfers
  aren't spending, and the purchases would be missing.

The same rule works for other accounts, such as Revolut top-ups or cash withdrawals to a wallet
account you keep by hand.

## Day to day

- The worker syncs every 12 hours (`TALLIED_OPEN_BANKING_SYNC_INTERVAL_MINUTES`). Many banks
  allow only 4 unattended fetches a day per account, and each sync fetches transactions and
  the balance. **Sync now** from the app isn't limited: Tallied tells the bank you're there.
- A consent lasts as long as the bank allows, up to 180 days. Tallied reminds you a week
  before it ends; **Renew** sends you to the bank to approve again, and syncing continues
  with the same accounts.
- If the bank's daily limit is reached during an unattended sync, Tallied just tries again
  later. If the consent ends early (revoked at the bank), you get an "approval needed"
  notification.
- Removing the connection ends the consent at the bank. Accounts and bookings stay.
