"""Finanzguru exports: all linked accounts in one file. Synthetic data only."""

from decimal import Decimal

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
    d, acct, name, amount, party, iban, purpose, main, sub, transfer, kind, bid, parent="", bal=""
):
    return (
        f'{d};{acct};{name};{amount};"{bal}";EUR;"{party}";{iban};"{purpose}";;;;{main};{sub};'
        f'no;;;{transfer};no;{kind};{amount};2026-50;2026-12;2026-Q4;2026;"{bid}";{parent};;;'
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
    assert fg.split_parts_skipped == 2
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
    assert det["count"] == 4 and det["split_parts_skipped"] == 2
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
