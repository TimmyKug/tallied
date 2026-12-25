"""Finanzguru exports: all linked accounts in one file. Synthetic data only."""

import json
from decimal import Decimal

from sqlalchemy import func

from tallied.importers.finanzguru import is_finanzguru, parse_finanzguru

HEADER = (
    "Booking date;Account number;Account name;Amount;Balance;Currency;Counterparty;"
    "Counterparty IBAN;Purpose;E-Ref;Mandate reference;Creditor ID;Analysis main category;"
    "Analysis sub category;Analysis contract;Analysis contract cycle;Analysis contract ID;"
    "Analysis transfer;Analysis excluded from available income;Analysis booking type;"
    "Analysis amount;Analysis week;Analysis month;Analysis quarter;Analysis year;Booking ID;"
    "Parent booking ID;Split type;Tags;Note"
)
CARD = "11111111-2222-3333-4444-555555555555"  # Finanzguru's own ID, not an IBAN
GIRO = "DE89370400440532013000"  # official example IBAN


def row(
    d,
    acct,
    name,
    amount,
    party,
    iban,
    purpose,
    main,
    sub,
    transfer,
    kind,
    bid,
    parent="",
    bal="",
    tags="",
    note="",
):
    return (
        f'{d};{acct};{name};{amount};"{bal}";EUR;"{party}";{iban};"{purpose}";;;;{main};{sub};'
        f'no;;;{transfer};no;{kind};{amount};2026-50;2026-12;2026-Q4;2026;"{bid}";{parent};;'
        f'"{tags}";"{note}"'
    )


FILE = "\n".join(
    [
        HEADER,
        # A card payment: counterparty and purpose span lines, like in the app's export.
        row(
            "12/6/26",
            CARD,
            "Card account",
            "-23.89",
            "\nExample Shop\n",
            "",
            "Example Shop Ref\n",
            "Shopping",
            "Other",
            "no",
            "Card payment",
            "\nb1",
            bal="4.72",
        ),
        row(
            "12/3/26",
            CARD,
            "Card account",
            "-15.00",
            "Savings pot",
            "",
            "EUR to savings",
            "Savings",
            "Savings",
            "yes",
            "Other",
            "b2",
            bal="28.61",
        ),
        row(
            "12/2/26",
            GIRO,
            "Giro",
            "289.49",
            "Example Buyer",
            "DE02120300000000202051",
            "Old laptop",
            "Lifestyle",
            "Electronics",
            "no",
            "Other",
            "b3",
            bal="1,289.49",
        ),
        # A split booking: the original (b4) and its two parts.
        row(
            "11/28/26",
            GIRO,
            "Giro",
            "-100.00",
            "Supermarket",
            "",
            "Groceries + drugstore",
            "Food",
            "Groceries",
            "no",
            "Card payment",
            "b4",
            bal="1,000.00",
        ),
        row(
            "11/28/26",
            GIRO,
            "Giro",
            "-70.00",
            "Supermarket",
            "",
            "part",
            "Food",
            "Groceries",
            "no",
            "Card payment",
            "b4a",
            "b4",
        ),
        row(
            "11/28/26",
            GIRO,
            "Giro",
            "-30.00",
            "Supermarket",
            "",
            "part",
            "Health",
            "Drugstore",
            "no",
            "Card payment",
            "b4b",
            "b4",
        ),
    ]
).encode()


def test_parse_splits_accounts_and_keeps_analysis():
    assert is_finanzguru(FILE)
    fg = parse_finanzguru(FILE)
    assert fg.errors == []
    assert fg.split_parts_skipped == 0 and fg.split_bookings == 1
    assert [(p.amount, p.category_hint) for p in fg.accounts[1].entries[1].parts] == [
        (Decimal("-70.00"), "Food / Groceries"),
        (Decimal("-30.00"), "Health / Drugstore"),
    ]
    card, giro = fg.accounts
    assert (card.key, card.name, card.iban) == (CARD, "Card account", None)
    assert (giro.name, giro.iban) == ("Giro", GIRO)
    shop = card.entries[0]
    assert str(shop.booking_date) == "2026-12-06"  # month first
    assert shop.amount == Decimal("-23.89")
    assert shop.counterparty_name == "Example Shop"
    assert shop.counterparty_iban is None  # never the account's own ID
    assert shop.category_hint == "Shopping / Other"
    assert shop.bank_reference == "finanzguru:b1"
    assert card.entries[1].extra["finanzguru_transfer"] is True
    assert [e.amount for e in giro.entries] == [Decimal("289.49"), Decimal("-100.00")]


def test_day_first_dates_are_recognised():
    data = FILE.replace(b"11/28/26", b"28/11/26")
    fg = parse_finanzguru(data)
    assert fg.errors == []
    assert str(fg.accounts[1].entries[1].booking_date) == "2026-11-28"


def test_import_into_chosen_accounts(client):
    det = client.post("/api/imports/detect", files={"file": ("export.csv", FILE)}).json()
    assert det["format"] == "finanzguru"
    assert det["count"] == 4 and det["split_bookings"] == 1
    keys = {a["name"]: a["key"] for a in det["accounts"]}
    assert set(keys) == {"Card account", "Giro"}

    giro = client.post("/api/accounts", json={"name": "My Giro", "iban": GIRO}).json()
    det = client.post("/api/imports/detect", files={"file": ("export.csv", FILE)}).json()
    assert {a["name"]: a["account_id"] for a in det["accounts"]}["Giro"] == giro["id"]

    mapping = f'{{"{keys["Card account"]}": "new", "{keys["Giro"]}": {giro["id"]}}}'
    r = client.post(
        "/api/imports",
        files={"file": ("export.csv", FILE)},
        data={"format": "finanzguru", "accounts": mapping},
    )
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["created"] == 4 and len(res["batches"]) == 2
    accounts = {a["name"]: a for a in client.get("/api/accounts").json()}
    assert accounts["Card account"]["iban"] is None  # the Finanzguru ID isn't an IBAN

    # Importing the same file again adds nothing.
    again = client.post(
        "/api/imports",
        files={"file": ("export.csv", FILE)},
        data={"format": "finanzguru", "accounts": mapping},
    ).json()
    assert again["created"] == 0 and again["duplicates"] == 4

    # Skipping everything is refused.
    r = client.post(
        "/api/imports",
        files={"file": ("export.csv", FILE)},
        data={"format": "finanzguru", "accounts": "{}"},
    )
    assert r.status_code == 422


def test_non_iban_values_never_become_ibans(client):
    r = client.post("/api/accounts", json={"name": "X", "iban": CARD})
    assert r.status_code == 422


def test_excel_export(client):
    """The app's .xlsx export: real dates and numbers in the cells."""
    import io
    from datetime import datetime

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(HEADER.split(";"))
    blank = [""] * 30
    r = blank.copy()
    r[0], r[1], r[2], r[3], r[4], r[5] = (
        datetime(2026, 12, 6),
        CARD,
        "Card account",
        -23.89,
        4.72,
        "EUR",
    )
    r[6], r[12], r[13], r[17], r[25] = "Example Shop", "Shopping", "Other", "no", "x1"
    ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    det = client.post("/api/imports/detect", files={"file": ("export.xlsx", buf.getvalue())}).json()
    assert det["format"] == "finanzguru", det
    assert det["preview"][0]["date"] == "2026-12-06"
    assert det["preview"][0]["amount"] == "-23.89"


def test_timestamps_with_fractions():
    """Some Excel cells hold a timestamp with milliseconds, not a plain date."""
    data = FILE.replace(b"12/2/26", b"2026-12-02 10:15:36.428000", 1).replace(
        b"11/28/26", b"2026-11-28 03:34:22.253000"
    )
    fg = parse_finanzguru(data)
    assert fg.errors == []
    assert [str(e.booking_date) for e in fg.accounts[1].entries] == ["2026-12-02", "2026-11-28"]


def test_booking_against_its_own_iban(client):
    """Out and back in on the same account (sub-accounts sharing an IBAN, or a reversal):
    two normal bookings, not a transfer from the account to itself."""
    data = "\n".join(
        [
            HEADER,
            row(
                "3/3/25",
                GIRO,
                "Giro",
                "-6.14",
                "Me",
                GIRO,
                "to sub-account",
                "Other",
                "Other",
                "yes",
                "Other",
                "s1",
            ),
            row(
                "3/3/25",
                GIRO,
                "Giro",
                "6.14",
                "Me",
                GIRO,
                "from sub-account",
                "Other",
                "Other",
                "yes",
                "Other",
                "s2",
            ),
        ]
    ).encode()
    giro = client.post("/api/accounts", json={"name": "My Giro", "iban": GIRO}).json()
    r = client.post(
        "/api/imports",
        files={"file": ("export.csv", data)},
        data={"format": "finanzguru", "accounts": f'{{"{GIRO}": {giro["id"]}}}'},
    ).json()
    assert r["created"] == 2 and r["errors"] == [], r
    assert Decimal(client.get(f"/api/accounts/{giro['id']}").json()["balance"]) == 0


def test_opening_balance_and_check_from_finanzguru_balances(client):
    """The export covers a period: the account's opening balance comes from Finanzguru's
    running balance, and the result compares Tallied's balance with Finanzguru's."""
    det = client.post("/api/imports/detect", files={"file": ("export.csv", FILE)}).json()
    mapping = "{" + ", ".join(f'"{a["key"]}": "new"' for a in det["accounts"]) + "}"
    r = client.post(
        "/api/imports",
        files={"file": ("export.csv", FILE)},
        data={"format": "finanzguru", "accounts": mapping},
    ).json()
    checks = {c["account"]: c for c in r["balances"]}
    assert checks["Card account"]["opening_set"]["to"] == "43.61"
    assert checks["Card account"]["finanzguru"] == "4.72"
    assert checks["Giro"]["opening_set"]["to"] == "1100.00"
    assert all(c["matches"] for c in checks.values()), checks
    balances = {
        a["name"]: Decimal(a["balance"])
        for a in client.get("/api/accounts").json()
        if a["balance"] is not None
    }
    assert balances["Card account"] == Decimal("4.72")
    assert balances["Giro"] == Decimal("1289.49")


def test_repeated_transfers_between_own_accounts_each_count(client):
    """Two transfers of the same amount a few days apart are two transfers, both when only
    one side is imported and when the other side's file follows."""
    savings_iban = "DE02120300000000202051"
    giro = client.post("/api/accounts", json={"name": "Giro", "iban": GIRO}).json()
    savings = client.post("/api/accounts", json={"name": "Savings", "iban": savings_iban}).json()

    def fg(acct, name, rows):
        return "\n".join(
            [
                HEADER,
                *[
                    row(
                        d,
                        acct,
                        name,
                        amt,
                        "Me",
                        iban,
                        "top-up",
                        "Other",
                        "Other",
                        "yes",
                        "Other",
                        bid,
                    )
                    for d, amt, iban, bid in rows
                ],
            ]
        )

    giro_file = fg(
        GIRO,
        "Giro",
        [("12/5/26", "50.00", savings_iban, "g2"), ("12/3/26", "50.00", savings_iban, "g1")],
    ).encode()
    r = client.post(
        "/api/imports",
        files={"file": ("giro.csv", giro_file)},
        data={"format": "finanzguru", "accounts": f'{{"{GIRO}": {giro["id"]}}}'},
    ).json()
    assert r["created"] == 2 and r["transfers_matched"] == 0, r

    savings_file = fg(
        savings_iban,
        "Savings",
        [("12/5/26", "-50.00", GIRO, "s2"), ("12/3/26", "-50.00", GIRO, "s1")],
    ).encode()
    r = client.post(
        "/api/imports",
        files={"file": ("savings.csv", savings_file)},
        data={"format": "finanzguru", "accounts": f'{{"{savings_iban}": {savings["id"]}}}'},
    ).json()
    assert r["created"] == 2 and r["transfers_matched"] == 2, r  # its own, linked bookings

    bal = {
        a["id"]: Decimal(a["balance"])
        for a in client.get("/api/accounts").json()
        if a["balance"] is not None
    }
    assert bal[giro["id"]] == Decimal("100.00")
    assert bal[savings["id"]] == Decimal("-100.00")


POT = "99999999-8888-7777-6666-555555555555"  # another Finanzguru-only account


def test_transfers_between_accounts_in_the_file_are_transfers(client, db):
    """Moving money between two of the file's accounts is a transfer (left out of income and
    spending), even when neither side has an IBAN Tallied could match."""
    from sqlalchemy import select

    from tallied.db.models import Transaction, TransactionType

    data = "\n".join(
        [
            HEADER,
            row(
                "12/3/26",
                CARD,
                "Card account",
                "-15.00",
                "Savings pot",
                "",
                "to pot",
                "Savings",
                "Savings",
                "yes",
                "Other",
                "t1",
            ),
            row(
                "12/3/26",
                POT,
                "Savings pot",
                "15.00",
                "Card account",
                "",
                "from card",
                "Savings",
                "Savings",
                "yes",
                "Other",
                "t2",
            ),
            row(
                "12/4/26",
                CARD,
                "Card account",
                "-9.99",
                "Shop",
                "",
                "socks",
                "Shopping",
                "Clothes",
                "no",
                "Card payment",
                "t3",
            ),
        ]
    ).encode()
    r = client.post(
        "/api/imports",
        files={"file": ("export.csv", data)},
        data={"format": "finanzguru", "accounts": f'{{"{CARD}": "new", "{POT}": "new"}}'},
    ).json()
    assert r["created"] == 3 and r["transfers_matched"] == 1, r
    assert r["transfers_unpaired"] == 0
    types = sorted(t.type for t in db.scalars(select(Transaction)))
    assert types == [TransactionType.TRANSFER] * 2 + [TransactionType.WITHDRAWAL]

    flow = client.get("/api/insights/cash-flow", params={"start": "2026-12-01"}).json()
    dec = [p for p in flow if p["period"].startswith("2026-12")]
    # Only the socks: the transfer is in neither income nor spending.
    assert Decimal(dec[0]["income"]) == 0 and Decimal(dec[0]["expense"]) == Decimal("9.99")


def test_rows_that_failed_before_are_retried(client, db):
    """A row whose earlier import produced no transaction (it failed, or its transaction was
    deleted) is imported again instead of being skipped as known."""
    from sqlalchemy import delete

    from tallied.db.models import TransactionGroup

    mapping = f'{{"{CARD}": "new", "{GIRO}": "new"}}'
    first = client.post(
        "/api/imports",
        files={"file": ("export.csv", FILE)},
        data={"format": "finanzguru", "accounts": mapping},
    ).json()
    assert first["created"] == 4
    db.execute(delete(TransactionGroup))
    db.commit()
    again = client.post(
        "/api/imports",
        files={"file": ("export.csv", FILE)},
        data={"format": "finanzguru", "accounts": mapping},
    ).json()
    assert again["created"] == 4 and again["duplicates"] == 0, again


def test_undoing_every_batch_leaves_nothing(client, db):
    from sqlalchemy import func, select

    from tallied.db.models import Transaction

    giro = client.post("/api/accounts", json={"name": "Giro", "iban": GIRO}).json()
    for _ in range(2):
        client.post(
            "/api/imports",
            files={"file": ("export.csv", FILE)},
            data={
                "format": "finanzguru",
                "accounts": f'{{"{CARD}": "new", "{GIRO}": {giro["id"]}, "{POT}": "new"}}',
            },
        )
    batches = client.get("/api/imports", params={"limit": 100}).json()
    for b in batches:
        client.delete(f"/api/imports/{b['id']}")
    assert db.scalar(select(func.count()).select_from(Transaction)) == 0


def test_reset_account(client, db):
    from sqlalchemy import func, select

    from tallied.db.models import Transaction

    giro = client.post("/api/accounts", json={"name": "Giro", "iban": GIRO}).json()
    mapping = f'{{"{CARD}": "new", "{GIRO}": {giro["id"]}, "{POT}": "new"}}'
    first = client.post(
        "/api/imports",
        files={"file": ("export.csv", FILE)},
        data={"format": "finanzguru", "accounts": mapping},
    ).json()
    total = db.scalar(select(func.count()).select_from(Transaction))
    r = client.post(f"/api/accounts/{giro['id']}/reset")
    assert r.status_code == 200 and r.json()["deleted"] > 0
    left = db.scalar(
        select(func.count())
        .select_from(Transaction)
        .where((Transaction.source_id == giro["id"]) | (Transaction.destination_id == giro["id"]))
    )
    assert left == 0 and db.scalar(select(func.count()).select_from(Transaction)) < total
    acct = client.get(f"/api/accounts/{giro['id']}").json()
    assert Decimal(acct["balance"]) == 0
    # Importing the same file again brings everything back instead of calling it known.
    again = client.post(
        "/api/imports",
        files={"file": ("export.csv", FILE)},
        data={"format": "finanzguru", "accounts": mapping},
    ).json()
    assert db.scalar(select(func.count()).select_from(Transaction)) == total, (first, again)
    expense = client.get("/api/accounts").json()
    other = next(a for a in expense if a["type"] not in ("asset", "liability", "cash"))
    assert client.post(f"/api/accounts/{other['id']}/reset").status_code == 422


def test_tags_and_notes_and_adding_them_on_reimport(client, db):
    from sqlalchemy import select

    from tallied.db.models import Transaction

    def file(with_extras: bool) -> bytes:
        extras = {"tags": "Holiday, Gift", "note": "for mum"} if with_extras else {}
        rows = [
            row(
                "12/5/26",
                GIRO,
                "Giro",
                "-30.00",
                "Shop",
                "",
                "present",
                "Shopping",
                "Gifts",
                "no",
                "Card payment",
                "n1",
                **extras,
            ),
            row(
                "12/6/26",
                GIRO,
                "Giro",
                "-4.00",
                "Cafe",
                "",
                "coffee",
                "Food",
                "Cafe",
                "no",
                "Card payment",
                "n2",
            ),
        ]
        return "\n".join([HEADER, *rows]).encode()

    giro = client.post("/api/accounts", json={"name": "Giro", "iban": GIRO}).json()
    mapping = f'{{"{GIRO}": {giro["id"]}}}'

    def run(data: bytes) -> dict:
        r = client.post(
            "/api/imports",
            files={"file": ("export.csv", data)},
            data={"format": "finanzguru", "accounts": mapping},
        )
        assert r.status_code == 200, r.text
        return r.json()

    # First imported without tags and notes (an older export, or before Tallied read them).
    first = run(file(False))
    assert first["created"] == 2
    shop = db.scalar(select(Transaction).where(Transaction.amount == Decimal("30.00")))
    assert shop.tags == [] and shop.notes == ""

    # Re-importing adds them to the booking that's already there; nothing is duplicated.
    again = run(file(True))
    assert again["created"] == 0 and again["duplicates"] == 2 and again["annotated"] == 1
    db.expire_all()
    shop = db.scalar(select(Transaction).where(Transaction.amount == Decimal("30.00")))
    assert sorted(t.name for t in shop.tags) == ["Gift", "Holiday"]
    assert shop.notes == "for mum"
    assert db.scalar(select(func.count()).select_from(Transaction)) == 2

    # Your own note is never overwritten, and a third import changes nothing.
    shop.notes = "my own note"
    db.commit()
    third = run(file(True))
    assert third["annotated"] == 0
    db.expire_all()
    assert db.get(Transaction, shop.id).notes == "my own note"


def test_new_import_brings_tags_and_note(client, db):
    from sqlalchemy import select

    from tallied.db.models import Transaction

    data = "\n".join(
        [
            HEADER,
            row(
                "12/5/26",
                GIRO,
                "Giro",
                "-30.00",
                "Shop",
                "",
                "present",
                "Shopping",
                "Gifts",
                "no",
                "Card payment",
                "n1",
                tags="Holiday",
                note="for mum",
            ),
        ]
    ).encode()
    giro = client.post("/api/accounts", json={"name": "Giro", "iban": GIRO}).json()
    r = client.post(
        "/api/imports",
        files={"file": ("export.csv", data)},
        data={"format": "finanzguru", "accounts": f'{{"{GIRO}": {giro["id"]}}}'},
    ).json()
    assert r["created"] == 1, r
    tx = db.scalar(select(Transaction))
    assert [t.name for t in tx.tags] == ["Holiday"] and tx.notes == "for mum"


PAYPAL = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"  # Finanzguru-only accounts, no IBAN
CASH = "12121212-3434-5656-7878-909090909090"


def _fg_import(client, rows, keys):
    data = "\n".join([HEADER, *rows]).encode()
    mapping = json.dumps({k: "new" for k in keys})
    r = client.post(
        "/api/imports",
        files={"file": ("export.csv", data)},
        data={"format": "finanzguru", "accounts": mapping},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _types(db):
    from sqlalchemy import select

    from tallied.db.models import Transaction

    return sorted(
        (str(t.amount), t.type.value, t.source.name, t.destination.name)
        for t in db.scalars(select(Transaction))
    )


def _r(d, acct, name, amount, party, iban, transfer, bid):
    return row(d, acct, name, amount, party, iban, "x", "Other", "Other", transfer, "Other", bid)


def test_funding_iban_on_a_credit_never_pairs_with_another_account(client, db):
    """A PayPal credit naming the bank's IBAN (how Finanzguru shows the funding source) and a
    cash booking of the same amount on the same day are two bookings, not a transfer; and as
    the bank's statement in the file has no such debit, none is invented on the bank."""
    rows = [
        _r("10/25/26", CASH, "Cash", "-41.75", "Market", "", "yes", "c1"),
        _r("10/25/26", PAYPAL, "Paypal", "41.75", "Friend", GIRO, "yes", "p1"),
        _r("10/20/26", GIRO, "Giro", "-5.00", "Bakery", "", "no", "g1"),
        _r("10/30/26", GIRO, "Giro", "-6.00", "Bakery", "", "no", "g2"),
    ]
    r = _fg_import(client, rows, [CASH, PAYPAL, GIRO])
    assert r["transfers_matched"] == 0 and r["transfers_unpaired"] == 2, r
    kinds = _types(db)
    assert ("41.7500", "transfer", "Cash", "Paypal") not in kinds, kinds
    assert not any(k[1] == "transfer" for k in kinds), kinds
    bal = {
        a["name"]: Decimal(a["balance"])
        for a in client.get("/api/accounts").json()
        if a["balance"] is not None
    }
    assert bal["Giro"] == Decimal("-11.00")  # only its own two bookings
    assert bal["Paypal"] == Decimal("41.75") and bal["Cash"] == Decimal("-41.75")


def test_real_top_up_from_the_bank_still_pairs(client, db):
    rows = [
        _r("10/11/26", GIRO, "Giro", "-9.00", "PayPal Europe", "", "yes", "g1"),
        _r("10/11/26", PAYPAL, "Paypal", "9.00", "Bank account", GIRO, "yes", "p1"),
        _r("10/10/26", CASH, "Cash", "-9.00", "Kiosk", "", "yes", "c1"),
    ]
    r = _fg_import(client, rows, [CASH, PAYPAL, GIRO])
    assert r["transfers_matched"] == 1, r
    kinds = _types(db)
    assert ("9.0000", "transfer", "Giro", "Paypal") in kinds, kinds
    assert ("9.0000", "transfer", "Cash", "Paypal") not in kinds, kinds


def test_equally_close_candidates_in_two_accounts_pair_with_neither(client, db):
    rows = [
        _r("10/11/26", CASH, "Cash", "-20.00", "Someone", "", "yes", "c1"),
        _r("10/12/26", PAYPAL, "Paypal", "20.00", "Someone", "", "yes", "p1"),
        _r("10/10/26", POT, "Savings pot", "20.00", "Someone", "", "yes", "s1"),
    ]
    r = _fg_import(client, rows, [CASH, PAYPAL, POT])
    assert r["transfers_matched"] == 0 and r["transfers_unpaired"] == 3, r
    assert not any(k[1] == "transfer" for k in _types(db))


def test_own_iban_outside_the_files_dates_still_becomes_a_transfer(client, db):
    """The other account's rows in the file start later: its older statement isn't here, so a
    booking naming its IBAN is still a transfer (matched when that statement comes)."""
    rows = [
        _r("9/1/26", PAYPAL, "Paypal", "15.00", "Bank account", GIRO, "no", "p1"),
        _r("10/20/26", GIRO, "Giro", "-5.00", "Bakery", "", "no", "g1"),
    ]
    _fg_import(client, rows, [PAYPAL, GIRO])
    assert ("15.0000", "transfer", "Giro", "Paypal") in _types(db)
