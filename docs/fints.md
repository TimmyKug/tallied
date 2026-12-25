# Bank sync with FinTS

FinTS (formerly HBCI) is the standard online-banking interface of German banks. Tallied uses
it to **read** balances and transactions directly from your bank: no aggregator, no third
party, no monthly fee. It cannot send money. Every message Tallied sends to the bank passes
an allowlist of read-only message types (`backend/tallied/importers/fints/guard.py`); anything
else is refused before it leaves the server, and a test checks this against every message
type python-fints knows.

## 1. Register a FinTS product ID (once, free)

Banks only answer FinTS clients that are registered with the Deutsche Kreditwirtschaft
(the German banking associations). Registration is free and takes a few days to a few
weeks. Each person who runs Tallied registers their own ID; it is never part of this
repository.

1. Open the registration page of the Deutsche Kreditwirtschaft (search for
   "FinTS Produktregistrierung"; it is on hbci-zka.de).
2. Fill in the form:
   - **Product name**: what you call your installation, e.g. "Tallied (private)".
   - **Manufacturer**: your name. Private individuals are accepted.
   - **Product type / use**: a private finance manager for your own accounts.
   - **Version**: e.g. `0.1`.
3. Accept the terms. You get a confirmation email, then (usually within one to three
   weeks) an email with your **product registration number**: a hex string of about 25
   characters.

Keep that number like a password. It is not secret in a cryptographic sense, but it is tied
to your name, and banks may block registrations that are misused.

## 2. Give Tallied the product ID and a secret key

Tallied needs two settings:

| Setting | What | How |
|---|---|---|
| FinTS product ID | the number from step 1 | an admin enters it in the app: **Settings → Banks → FinTS product ID** |
| `TALLIED_SECRET_KEY` (or `_FILE`) | encrypts your banking PIN (and a product ID entered in the app) at rest | `tallied gen-key` |

The product ID is stored encrypted with the secret key. The app only ever shows its length
and last four characters, to compare with your letter.

The secret key comes from the server config:

- **NixOS**: `services.tallied.secretKeyFile` (point it at an agenix or sops-nix secret).
  See [`deploy.md`](deploy.md).
- **Docker**: `TALLIED_SECRET_KEY` in `deploy/.env`.

Once the product ID is saved, **Settings → Banks** shows "Connect a bank"; no restart needed.

## 3. Connect your bank

In **Settings → Banks → Connect a bank**:

1. **Bank code (BLZ)** and **FinTS server URL**. Your bank publishes the URL in its online
   banking help ("FinTS", "HBCI-PIN/TAN" or "Finanzsoftware"). It is the same address
   desktop tools such as Hibiscus, MoneyMoney or StarMoney use. Volksbanks and
   Raiffeisenbanks almost all use `https://fints1.atruvia.de/cgi-bin/hbciservlet`; Tallied
   offers it when the bank code belongs to a cooperative bank.
2. **Login name** (sometimes called VR-NetKey, Anmeldename, Legitimations-ID or customer
   number) and your **online banking PIN**. The PIN is encrypted with your secret key
   before it is stored. Tallied needs it for unattended syncs.
3. **TAN method**: Tallied asks the bank which methods you have and lists them. Choose the
   app approval method (often called SecureGo, pushTAN, or "Decoupled") if there is one:
   then you confirm in your banking app and never type a TAN. photoTAN and chipTAN work too.
   If the bank asks for a **TAN medium** (the name of your device), pick it from the list.
4. **First sync**: choose how far back to go (up to what your bank keeps, usually 1–2
   years; some banks give more), then approve in your banking app or enter the TAN.
   Tallied creates an account for every IBAN it finds and matches its opening balance to
   the bank's balance.

If the login also has a **depot** and the bank offers holdings over FinTS (HKWPD), each
sync stores the day's holdings (ISIN, quantity, price, market value) on a depot account,
created on first sight. The depot then counts at market value. Brokers without FinTS: open
the depot account and enter the holdings by hand (**Add holdings**).

From then on the worker syncs in the background (default every 6 hours,
`TALLIED_FINTS_SYNC_INTERVAL_MINUTES`). PSD2 allows about four syncs a day without you.

## Every 90 days: approve again

PSD2 requires strong customer authentication at least every 90 days (some banks: 180). When
the bank asks for it, Tallied pauses that connection, marks it "approval needed" and sends a
notification (**bank.tan_required**). Open **Settings → Banks → Sync now** and approve in
your app; unattended syncs resume.

## Older history

FinTS returns only what the bank still has online. Import older years from statement files
(**Import**: CSV, Excel, camt.052/053, MT940; exports from other finance apps keep their
categories when you map the category column). The file may overlap the synced months:
re-imports are deduplicated, and a booking that is in both a file and the FinTS sync is
recognised as the same one (same account and amount, about the same date, no other payee
IBAN). An account that a Finanzguru export created without an IBAN is recognised by its
bookings and merged; unsure cases are listed under **Duplicates**.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| "Bank sync isn't set up yet" | no product ID (Settings → Banks) or no `TALLIED_SECRET_KEY` |
| "The bank refused Tallied's FinTS product ID" (9078, often with 9050/9800) | a typo in the ID (compare length and last four characters in Settings → Banks with your letter), or the registration isn't active at your bank yet |
| PIN errors (9910, 9931) | wrong PIN or login name. Stop after two attempts: three wrong PINs usually lock online banking |
| TAN method list is empty | wrong login name or server URL |
| "Bank does not support this" | the bank lacks the segment (e.g. camt statements); Tallied falls back to MT940 automatically |
| No pending payments | not every bank sends them over FinTS. The worker log says how many each sync got ("fints-camt: 12 booked, 0 pending") |
| No new transactions, no error | the connection waits for a TAN: look for "approval needed" in Settings → Banks |

The job list (`GET /api/jobs` with an admin token) and the worker log show what
happened during background syncs. The log never contains PINs or TANs.
