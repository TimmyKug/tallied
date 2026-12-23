"""Firefly III exports: all accounts in one transactions CSV. Synthetic data only.

Columns, signs and escaping follow Firefly III's ExportDataGenerator: withdrawals are
negative and escaped ("'-42.10"), everything else is positive.
"""

import csv
import io
import json
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from tallied.db.models import Account, OpenBankingConnection, Transaction, TransactionType
from tallied.importers.base import Entry
from tallied.importers.csv_import import parse_csv, sniff
from tallied.importers.firefly import is_firefly, parse_firefly
from tallied.importers.pipeline import import_entries

HEADER = next(
    csv.reader(
        [
            "user_id,group_id,journal_id,created_at,updated_at,group_title,type,currency_code,amount,"
            "foreign_currency_code,foreign_amount,primary_currency_code,pc_amount,pc_foreign_amount,"
            "description,date,source_name,source_iban,source_type,destination_name,destination_iban,"
            "destination_type,reconciled,category,budget,bill,tags,notes,sepa_cc,sepa_ct_op,sepa_ct_id,"
            "sepa_db,sepa_country,sepa_ep,sepa_ci,sepa_batch_id,external_url"
        ]
    )
)
ASSET, EXPENSE, REVENUE, LOAN = "Asset account", "Expense account", "Revenue account", "Loan"


def row(journal, kind, amount, day, source, destination, description="", **more):
    (sn, st), (dn, dt) = source, destination
    values = {
        "user_id": "1",
        "group_id": str(journal),
        "journal_id": str(journal),
        "created_at": "2026-01-01T08:00:00+01:00",
        "type": kind,
        "currency_code": "EUR",
        "amount": f"'-{amount}" if kind == "Withdrawal" else amount,
        "description": description,
        "date": f"{day}T00:00:00+01:00",
        "source_name": sn,
        "source_type": st,
        "destination_name": dn,
        "destination_type": dt,
        **more,
    }
    return [values.get(h, "") for h in HEADER]


def export(*rows) -> bytes:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows([HEADER, *rows])
    return out.getvalue().encode()


GIRO, POT = ("Giro", ASSET), ("Savings pot", ASSET)
SHOP, JOB = ("Corner Market", EXPENSE), ("Employer", REVENUE)
FILE = export(
    row(1, "Opening balance", "500.00", "2025-12-31", ("Initial", "Initial balance account"), GIRO),
    row(2, "Withdrawal", "42.10", "2026-01-05", GIRO, SHOP, "Weekly shop", category="Groceries",
        tags="food,weekly", notes="two\nlines"),
    row(3, "Deposit", "2000.00", "2026-01-06", JOB, GIRO, "Pay", category="Salary"),
    row(4, "Transfer", "300.00", "2026-01-07", GIRO, POT, "Save"),
    row(5, "Withdrawal", "30.00", "2026-01-08", GIRO, SHOP, "Food", group_id="50",
        group_title="Big shop", category="Groceries"),
    row(6, "Withdrawal", "12.50", "2026-01-08", GIRO, SHOP, "Soap", group_id="50",
        group_title="Big shop", category="Household", tags="home"),
)  # fmt: skip


def post(client, data, mapping):
    r = client.post(
        "/api/imports",
        files={"file": ("export.csv", data)},
        data={"format": "firefly", "accounts": json.dumps(mapping)},
    )
    assert r.status_code == 200, r.text
    return r.json()


def detect(client, data, **form):
    r = client.post("/api/imports/detect", files={"file": ("export.csv", data)}, data=form)
    assert r.status_code == 200, r.text
    return r.json()


def balances(client):
    return {
        a["name"]: Decimal(a["balance"])
        for a in client.get("/api/accounts").json()
        if a["type"] in ("asset", "liability")
    }


def test_parse():
    assert is_firefly(FILE) and not is_firefly(b"Date,Amount\n2026-01-01,1\n")
    ff = parse_firefly(FILE)
    assert not ff.errors
    giro, pot = ff.accounts
    assert [e.amount for e in giro.entries] == [
        Decimal("-42.10"),
        Decimal("2000.00"),
        Decimal("-300.00"),
        Decimal("-42.50"),
    ]
    assert [e.amount for e in pot.entries] == [Decimal("300.00")]
    shop = giro.entries[0]
    assert shop.booking_date == date(2026, 1, 5)  # the local day, not the UTC one
    assert (shop.counterparty_name, shop.category_hint) == ("Corner Market", "Groceries")
    assert (shop.tags, shop.notes) == (["food", "weekly"], "two\nlines")
    split = giro.entries[3]
    assert split.purpose == "Big shop"
    assert [(p.amount, p.category_hint) for p in split.parts] == [
        (Decimal("-30.00"), "Groceries"),
        (Decimal("-12.50"), "Household"),
    ]
    assert (giro.opening, giro.opening_date) == (Decimal("500.00"), date(2025, 12, 31))


def test_unreadable_rows_are_reported():
    ff = parse_firefly(
        export(
            row(1, "Deposit", "abc", "2026-01-01", JOB, GIRO),
            row(2, "Deposit", "NaN", "2026-01-01", JOB, GIRO),
            row(3, "Deposit", "1.00", "2026-13-01", JOB, GIRO),
            row(4, "Deposit", "1.00", "2026-01-01", JOB, SHOP),
            row(5, "Deposit", "1.00", "2026-01-01", JOB, GIRO),
        )
    )
    assert [e.split(":")[0] for e in ff.errors] == ["row 2", "row 3", "row 4", "row 5"]
    assert len(ff.accounts) == 1 and len(ff.accounts[0].entries) == 1


def test_import_reimport_and_undo(client, db):
    d = detect(client, FILE)
    assert (d["format"], d["source"], d["count"]) == ("firefly", "Firefly III", 4)
    assert [(a["key"], a["account_id"]) for a in d["accounts"]] == [
        ("Giro", None),
        ("Savings pot", None),
    ]
    r = post(client, FILE, {"Giro": "new", "Savings pot": "new"})
    assert (r["created"], r["transfers_matched"], r["split"]) == (4, 1, 1), r
    assert (r["errors"], r["transfers_unpaired"], r["already_synced"]) == ([], 0, 0)
    assert balances(client) == {"Giro": Decimal("2115.40"), "Savings pot": Decimal("300.00")}
    kinds = [t.type for t in db.scalars(select(Transaction))]
    assert kinds.count(TransactionType.TRANSFER) == 1
    # Remembered by where it went, even after a rename.
    giro = next(a for a in client.get("/api/accounts").json() if a["name"] == "Giro")
    client.patch(f"/api/accounts/{giro['id']}", json={"name": "Everyday"})
    assert detect(client, FILE)["accounts"][0]["account_id"] == giro["id"]
    again = post(client, FILE, {"Giro": "new", "Savings pot": "new"})
    assert (again["created"], again["duplicates"]) == (0, 5)
    assert sorted(balances(client).values()) == [Decimal("300.00"), Decimal("2115.40")]
    for b in client.get("/api/imports").json():
        assert client.delete(f"/api/imports/{b['id']}").status_code == 200
    assert set(balances(client).values()) == {Decimal(0)}


def test_another_installation_with_the_same_ids_is_not_a_duplicate(client):
    post(client, FILE, {"Giro": "new"})
    other = export(
        row(2, "Withdrawal", "7.00", "2026-02-01", GIRO, SHOP, "Bread",
            created_at="2026-02-01T09:00:00+01:00")
    )  # fmt: skip
    assert post(client, other, {"Giro": "new"})["created"] == 1


def test_loan_payment_splits_into_transfer_and_interest(client, db):
    loan = ("House", LOAN)
    data = export(
        row(1, "Liability credit", "1000.00", "2025-12-31", loan,
            ("Credit", "Liability credit account")),
        row(2, "Withdrawal", "80.00", "2026-01-05", GIRO, loan, "Principal", group_id="9"),
        row(3, "Withdrawal", "20.00", "2026-01-05", GIRO, ("Bank", EXPENSE), "Interest",
            group_id="9"),
    )  # fmt: skip
    r = post(client, data, {"Giro": "new", "House (liability)": "new"})
    assert (r["created"], r["transfers_matched"]) == (2, 1), r
    assert balances(client) == {"Giro": Decimal("-100.00"), "House": Decimal("-920.00")}


def test_transfer_between_currencies_keeps_both_balances(client):
    data = export(
        row(1, "Transfer", "100.00", "2026-01-05", GIRO, ("Dollars", ASSET), "Exchange",
            foreign_currency_code="USD", foreign_amount="110.00")
    )  # fmt: skip
    r = post(client, data, {"Giro": "new", "Dollars": "new"})
    assert (r["created"], r["transfers_unpaired"]) == (2, 1)
    assert balances(client) == {"Giro": Decimal("-100.00"), "Dollars": Decimal("110.00")}


def test_only_what_is_older_than_the_bank_sync_is_imported(client, checking, db):
    acct = db.get(Account, checking["id"])
    live = [
        Entry(booking_date=date(2026, 1, 6), amount=Decimal("2000.00"), purpose="SALARY JAN"),
        Entry(booking_date=date(2026, 1, 7), amount=Decimal("-300.00"), purpose="TO SAVINGS"),
    ]
    import_entries(db, acct.user_id, acct, live, source="fints-camt", notify=False)
    db.commit()
    before = balances(client)["Checking"]
    d = detect(client, FILE)
    assert d["synced_from"] == {str(checking["id"]): "2026-01-06"}
    r = post(client, FILE, {"Giro": checking["id"], "Savings pot": "new"})
    # Older: the weekly shop. The savings pot has no sync, so it gets its side of the
    # transfer, without booking it into the synced account a second time.
    assert (r["created"], r["already_synced"], r["transfers_unpaired"]) == (2, 3, 1), r
    after = balances(client)
    assert after["Checking"] == before  # the bank's balance was right already
    assert after["Savings pot"] == Decimal("300.00")
    for b in client.get("/api/imports").json():
        if b["importer"] == "firefly":
            client.delete(f"/api/imports/{b['id']}")
    assert balances(client)["Checking"] == before


def test_new_account_that_the_bank_already_syncs_is_merged_into_it(client, checking, db):
    acct = db.get(Account, checking["id"])
    days = [date(2026, 2, d) for d in range(1, 13)]
    live = [
        Entry(
            booking_date=d,
            amount=Decimal(f"-{10 + d.day}.50"),
            counterparty_name="CORNER MARKET",
            purpose=f"CARD {d.day}",
        )
        for d in days
    ]
    acct.opening_balance, acct.opening_date = Decimal("900.00"), date(2026, 1, 31)
    db.add(
        OpenBankingConnection(
            user_id=acct.user_id,
            name="Bank",
            aspsp_name="Bank",
            aspsp_country="LT",
            account_map={"hash": acct.id},
        )
    )
    import_entries(db, acct.user_id, acct, live, source="enablebanking", notify=False)
    db.commit()
    before = balances(client)
    data = export(
        row(1, "Opening balance", "500.00", "2025-12-31",
            ("Initial", "Initial balance account"), GIRO),
        row(2, "Withdrawal", "42.10", "2026-01-05", GIRO, SHOP, "Weekly shop"),
        *(
            row(10 + d.day, "Withdrawal", f"{10 + d.day}.50", d.isoformat(), GIRO, SHOP, "Shop",
                category="Groceries")
            for d in days
        ),
    )  # fmt: skip
    r = post(client, data, {"Giro": "new"})
    assert r["batches"][0]["account_id"] == checking["id"], r
    assert balances(client) == before  # one account, still with the bank's balance
    db.expire_all()
    rows = list(db.scalars(select(Transaction).where(Transaction.source_id == checking["id"])))
    assert len(rows) == 13
    assert sum(t.category is not None and t.category.name == "Groceries" for t in rows) == 12
    # Next time it goes into the same account.
    assert detect(client, data)["accounts"][0]["account_id"] == checking["id"]
    assert post(client, data, {"Giro": "new"})["created"] == 0
    for b in client.get("/api/imports").json():
        if b["importer"] == "firefly":
            assert client.delete(f"/api/imports/{b['id']}").status_code == 200
    assert balances(client) == before
    db.expire_all()
    rows = list(db.scalars(select(Transaction).where(Transaction.source_id == checking["id"])))
    assert len(rows) == 12


def test_skipped_account_is_left_alone(client, savings):
    pot_iban = "DE02120300000000202051"  # the existing Savings account's
    data = export(
        row(1, "Transfer", "300.00", "2026-01-07", GIRO, POT, "Save", destination_iban=pot_iban)
    )
    r = post(client, data, {"Giro": "new", "Savings pot": "skip"})
    assert (r["created"], r["transfers_unpaired"]) == (1, 1)
    assert balances(client) == {"Giro": Decimal("-300.00"), "Savings": Decimal(0)}


def test_bad_choices_are_rejected(client, checking):
    def status(mapping):
        return client.post(
            "/api/imports",
            files={"file": ("export.csv", FILE)},
            data={"format": "firefly", "accounts": json.dumps(mapping)},
        ).status_code

    same = {"Giro": checking["id"], "Savings pot": checking["id"]}
    assert [status(m) for m in ({}, [], {"Giro": "x"}, {"Giro": 999}, same)] == [
        422, 422, 422, 404, 422,
    ]  # fmt: skip


def test_columns_can_be_mapped_by_hand_instead(client):
    d = detect(client, FILE, format="csv")
    assert (d["format"], d["source"]) == ("csv", None)
    entries, errors = parse_csv(FILE, sniff(FILE)["config"])
    assert not errors and entries[1].amount == Decimal("-42.10")


@pytest.mark.parametrize(
    ("bank", "name"),
    [
        ("atruvia", "Volksbank Raiffeisenbank"),
        ("comdirect", "comdirect"),
        ("dkb_new", "DKB"),
        ("ing", "ING"),
        ("n26", "N26"),
        ("sparkasse_camt", "Sparkasse"),
    ],
)
def test_bank_exports_are_recognised(client, bank, name):
    from pathlib import Path

    data = (Path(__file__).parent / "data" / "banks" / f"{bank}.csv").read_bytes()
    assert detect(client, data)["source"] == name
    assert detect(client, data, format="csv")["source"] is None


def test_unknown_csv_is_not_recognised(client):
    d = detect(client, b"Date,Payee,Amount\n2026-01-05,Shop,-1.00\n")
    assert (d["format"], d["source"], d["count"]) == ("csv", None, 1)
