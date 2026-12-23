"""The same booking or bank account known twice (Finanzguru export + bank connection).
Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from tallied.db.models import Account, Event, OpenBankingConnection, RawRecord, Transaction
from tallied.domain import duplicates, ledger
from tallied.importers.base import Entry, EntryPart
from tallied.importers.pipeline import import_entries

DAY = date(2026, 3, 2)
SHOPS = ["Example Shop", "Corner Cafe", "Sample Books", "Test Pharmacy", "Demo Cinema", "Bakery"]


def entry(day: date, amount: str, name: str, **kw) -> Entry:
    return Entry(booking_date=day, amount=Decimal(amount), counterparty_name=name, **kw)


def guru(n: int = 12) -> list[Entry]:
    """Finanzguru's view: names, categories, tags."""
    return [
        entry(
            DAY + timedelta(days=3 * i),
            f"-{10 + i}.50",
            SHOPS[i % 6],
            purpose=f"{SHOPS[i % 6]} purchase",
            category_hint="Shopping / Other",
            tags=["guru"] if i == 0 else [],
            notes="from the app" if i == 0 else "",
            bank_reference=f"finanzguru:b{i}",
        )
        for i in range(n)
    ]


def bank(shift: int = 0, n: int = 12) -> list[Entry]:
    """The bank's view of the same bookings: other texts, dates `shift` days later."""
    return [
        entry(
            DAY + timedelta(days=3 * i + shift),
            f"-{10 + i}.50",
            SHOPS[i % 6].upper(),
            purpose=f"CARD 1234 {i}",
            bank_reference=f"eb:{i}",
        )
        for i in range(n)
    ]


@pytest.fixture
def user_id(client):
    return client.get("/api/auth/me").json()["id"]


def account(db, user_id, name, *, connected=False, **kw) -> Account:
    acct = Account(user_id=user_id, type="asset", name=name, **kw)
    db.add(acct)
    db.flush()
    if connected:
        db.add(
            OpenBankingConnection(
                user_id=user_id,
                name=name,
                aspsp_name="Bank",
                aspsp_country="LT",
                account_map={f"hash-{acct.id}": acct.id},
            )
        )
        db.flush()
    return acct


def load(db, acct, entries, source, **kw):
    return import_entries(db, acct.user_id, acct, entries, source=source, notify=False, **kw)[1]


def txs(db, acct) -> list[Transaction]:
    return list(
        db.scalars(select(Transaction).where(ledger.touching(acct.id)).order_by(Transaction.date))
    )


def test_bank_connection_finds_the_account_finanzguru_made(db, user_id):
    old = account(db, user_id, "Everyday", account_number="fg-id", opening_balance=Decimal("70"))
    load(db, old, guru(), "finanzguru")
    new = account(db, user_id, "Bank EUR", connected=True, iban="LT121000011101001000")
    new_id = new.id
    stats = load(db, new, bank(), "enablebanking", absorb=True)
    db.commit()

    assert stats.account_id == old.id
    assert stats.created == 0 and stats.duplicates == 12
    assert db.get(Account, new_id) is None
    assert old.opening_balance == 70  # a first sync hasn't been aligned with the bank yet
    assert old.iban == "LT121000011101001000" and old.name == "Everyday"
    assert db.scalar(select(OpenBankingConnection)).account_map == {f"hash-{new_id}": old.id}
    rows = txs(db, old)
    assert len(rows) == 12
    assert all(t.category and t.category.name == "Other" for t in rows)
    assert [t.name for t in rows[0].tags] == ["guru"] and rows[0].notes == "from the app"
    event = db.scalar(select(Event).where(Event.type == "account.merged"))
    assert event is not None and event.data["account_id"] == old.id

    # Both sources recognise everything from now on, even with another text.
    assert load(db, old, bank(), "enablebanking", absorb=True).created == 0
    assert load(db, old, guru(), "finanzguru").created == 0
    renamed = bank()
    for e in renamed:
        e.purpose += " settled"
    assert load(db, old, renamed, "enablebanking").created == 0
    assert len(txs(db, old)) == 12


def test_finanzguru_after_the_bank_brings_its_categories(db, user_id):
    acct = account(db, user_id, "Bank", connected=True)
    load(db, acct, bank(), "enablebanking")
    mine = txs(db, acct)[1]
    mine.category_id = ledger.get_or_create_category(db, user_id, "My own").id
    mine.provenance = {"category_id": {"by": "user", "locked": True}}
    load(db, acct, guru(), "finanzguru")
    rows = txs(db, acct)
    assert len(rows) == 12
    assert rows[1].category.name == "My own"
    assert {t.category.name for i, t in enumerate(rows) if i != 1} == {"Other"}


def test_bookings_dated_days_apart_are_merged(db, user_id):
    acct = account(db, user_id, "Everyday", connected=True)
    load(db, acct, guru(), "finanzguru")
    stats = load(db, acct, bank(shift=2), "enablebanking")
    # At either end one source doesn't cover the other's day: those are only suggested.
    assert stats.merged == 10 and stats.created == 2
    pairs = duplicates.find_pairs(db, user_id, acct.id)
    assert [(p.days, p.sure) for p in pairs] == [(2, False)] * 2


def test_real_repeats_and_other_payees_stay(db, user_id):
    acct = account(db, user_id, "Everyday", connected=True)
    coffee = [entry(DAY + timedelta(days=i), "-3.50", "Corner Cafe") for i in range(5)]
    load(db, acct, coffee, "finanzguru")
    load(db, acct, coffee, "enablebanking")
    assert len(txs(db, acct)) == 5
    # Same amount in the same days, but the payees' IBANs differ.
    a = entry(DAY, "-40.00", "Shop A", counterparty_iban="DE89370400440532013000")
    b = entry(DAY, "-40.00", "Shop B", counterparty_iban="DE02120300000000202051")
    load(db, acct, [a], "finanzguru")
    load(db, acct, [b], "enablebanking")
    assert len(txs(db, acct)) == 7
    assert duplicates.find_pairs(db, user_id, acct.id) == []


def test_different_accounts_are_left_alone(db, user_id):
    old = account(db, user_id, "Everyday")
    load(db, old, guru(), "finanzguru")
    # Same rent and salary amounts, everything else different.
    other = [entry(DAY + timedelta(days=3 * i), f"-{70 + i}.00", SHOPS[i % 6]) for i in range(10)]
    new = account(db, user_id, "Bank", connected=True)
    stats = load(db, new, other + bank(n=2), "enablebanking", absorb=True)
    assert stats.account_id == new.id and stats.created == 12
    assert duplicates.find_same_accounts(db, user_id) == []


def test_transfers_between_duplicated_accounts_merge(db, user_id):
    """The bank sync sees a top-up from the other bank: with the account doubled, so is the
    transfer. Afterwards there is one, claimed by every statement."""
    giro = account(db, user_id, "Giro", iban="DE89370400440532013000")
    old = account(db, user_id, "Pocket")
    out = entry(DAY, "-100.00", "Me", transfer_account_id=old.id)
    into = entry(DAY, "100.00", "Me", transfer_account_id=giro.id)
    load(db, giro, [out], "finanzguru")
    load(db, old, [into, *guru()], "finanzguru")
    new = account(db, user_id, "Bank", connected=True)
    topup = entry(DAY, "100.00", "Me", counterparty_iban="DE89370400440532013000")
    stats = load(db, new, [topup, *bank()], "enablebanking", absorb=True)
    assert stats.account_id == old.id
    assert len(txs(db, giro)) == 1 and len(txs(db, old)) == 13
    assert ledger.balances(db, user_id, [giro.id])[giro.id] == Decimal("-100")


def test_existing_duplicates_are_listed_and_merged_on_request(client, db, user_id):
    old = account(db, user_id, "Everyday", opening_balance=Decimal("500"))
    new = account(db, user_id, "Bank EUR", connected=True)
    load(db, old, guru(), "finanzguru")
    load(db, new, bank(), "enablebanking")
    new.opening_balance, new.opening_date = Decimal("1000"), DAY
    balance = ledger.balances(db, user_id, [new.id])[new.id]
    db.commit()
    out = client.get("/api/duplicates").json()
    assert out["count"] == 1 and out["sure"] == 1
    assert out["accounts"][0]["keep_id"] == old.id and out["accounts"][0]["matched"] == 12

    r = client.post("/api/duplicates/merge-certain")
    assert r.json() == {"accounts": 1, "transactions": 12}
    db.expire_all()
    # The balance stays the bank's.
    assert ledger.balances(db, user_id, [old.id])[old.id] == balance
    assert db.scalar(select(func.count()).select_from(Transaction)) == 12
    assert client.get("/api/duplicates").json()["count"] == 0


def test_accounts_the_user_called_different_stay(client, db, user_id):
    old = account(db, user_id, "Everyday")
    new = account(db, user_id, "Bank EUR", connected=True)
    load(db, old, guru(), "finanzguru")
    load(db, new, bank(), "enablebanking")
    db.commit()
    r = client.post("/api/duplicates/dismiss", json={"accounts": [[old.id, new.id]]})
    assert r.status_code == 204
    assert client.get("/api/duplicates").json()["count"] == 0
    db.expire_all()
    assert load(db, new, bank(), "enablebanking", absorb=True).account_id == new.id


def test_merging_accounts_by_hand(client, db, user_id, checking, savings):
    old = account(db, user_id, "Old")
    new = account(db, user_id, "New")
    # Two equal coffees on one day are two records in each source.
    twice = [entry(DAY, "-3.50", "Corner Cafe", purpose="x") for _ in range(2)]
    load(db, old, twice, "finanzguru")
    load(db, new, twice, "enablebanking")
    db.commit()
    r = client.post(f"/api/accounts/{new.id}/merge-into/{old.id}")
    assert r.status_code == 200, r.text
    db.expire_all()
    assert len(txs(db, old)) == 2
    assert load(db, old, twice, "enablebanking").created == 0
    db.commit()

    # Money moved between them: they can't be one account.
    split = {
        "date": "2026-03-01",
        "amount": "5",
        "source_id": checking["id"],
        "destination_id": savings["id"],
    }
    assert client.post("/api/transactions", json={"splits": [split]}).status_code == 201
    r = client.post(f"/api/accounts/{checking['id']}/merge-into/{savings['id']}")
    assert r.status_code == 422 and "transfer" in r.json()["detail"]


def test_the_same_file_in_both_accounts(client, db, user_id):
    one, two = account(db, user_id, "One"), account(db, user_id, "Two")
    load(db, one, guru(), "finanzguru")
    load(db, two, guru(), "finanzguru")
    db.commit()
    assert client.post(f"/api/accounts/{two.id}/merge-into/{one.id}").status_code == 200
    db.expire_all()
    assert len(txs(db, one)) == 12
    assert db.scalar(select(func.count()).select_from(RawRecord)) == 12


def test_merging_and_dismissing_transactions_by_hand(client, db, user_id, checking):
    def add(amount: str, day: str, **kw) -> int:
        split = {
            "date": day,
            "amount": amount,
            "source_id": checking["id"],
            "destination_name": "Shop",
            **kw,
        }
        r = client.post("/api/transactions", json={"splits": [split]})
        assert r.status_code == 201, r.text
        return r.json()["splits"][0]["id"]

    a = add("20", "2026-03-01", tags=["one"], category_name="Food")
    b = add("20", "2026-03-20", tags=["two"], notes="receipt")
    c = add("21", "2026-03-20")
    r = client.post("/api/duplicates/merge", json={"transactions": [[a, c]]})
    assert r.status_code == 422 and "amounts differ" in r.json()["detail"]
    r = client.post("/api/duplicates/merge", json={"transactions": [[b, a]]})
    assert r.status_code == 200, r.text
    kept = client.get(f"/api/transactions/{r.json()['kept'][0]}").json()["splits"][0]
    assert {t["name"] for t in kept["tags"]} == {"one", "two"}
    assert kept["notes"] == "receipt" and kept["category"]["name"] == "Food"
    assert client.get("/api/transactions").json()["total"] == 2

    acct = db.get(Account, checking["id"])
    load(db, acct, [entry(DAY, "-9.99", "Stream")], "finanzguru")
    load(db, acct, [entry(DAY + timedelta(days=3), "-9.99", "STREAM")], "enablebanking")
    db.commit()
    pair = client.get("/api/duplicates").json()["transactions"][0]
    assert pair["days"] == 3 and not pair["sure"]
    ids = [pair["a"]["id"], pair["b"]["id"]]
    assert client.post("/api/duplicates/dismiss", json={"transactions": [ids]}).status_code == 204
    assert client.get("/api/duplicates").json()["count"] == 0


def test_a_split_booking_keeps_its_parts(db, user_id):
    acct = account(db, user_id, "Everyday")
    load(db, acct, [entry(DAY, "-50.00", "Example Shop")], "finanzguru")
    tx = txs(db, acct)[0]
    second = ledger.build_split(
        db,
        user_id,
        ledger.SplitSpec(
            date=DAY, amount=Decimal(20), source_id=acct.id, destination_name="Example Shop"
        ),
        1,
    )
    tx.amount = Decimal(30)
    tx.group.splits.append(second)
    db.flush()
    stats = load(db, acct, [entry(DAY, "-50.00", "EXAMPLE SHOP", purpose="card")], "enablebanking")
    assert stats.duplicates == 1 and stats.created == 0
    assert sorted(t.amount for t in txs(db, acct)) == [20, 30]


def test_undoing_one_import_keeps_what_the_other_has(client, db, user_id):
    acct = account(db, user_id, "Everyday")
    batch, _ = import_entries(db, user_id, acct, guru(), source="finanzguru", notify=False)
    load(db, acct, bank(n=4), "enablebanking")
    db.commit()
    r = client.delete(f"/api/imports/{batch.id}")
    assert r.json() == {"deleted": 8, "kept": 4}
    db.expire_all()
    assert len(txs(db, acct)) == 4


def test_merging_needs_the_right_scope(token_client):
    c = token_client("read", "write:annotations")
    assert c.get("/api/duplicates").status_code == 200
    assert c.post("/api/duplicates/merge-certain").status_code == 403


def reworded(entries: list[Entry]) -> list[Entry]:
    """Another app's export of the same bookings."""
    return [
        entry(e.booking_date, str(e.amount), (e.counterparty_name or "").upper(), purpose=f"#{i}")
        for i, e in enumerate(entries)
    ]


def plain(n: int = 12, start: int = 0) -> list[Entry]:
    return [
        entry(DAY + timedelta(days=3 * i), f"-{10 + i}.50", SHOPS[i % 6], purpose=f"bought {i}")
        for i in range(start, n)
    ]


def test_two_csv_accounts_without_a_connection(db, user_id):
    one = account(db, user_id, "One", opening_balance=Decimal("500"))
    two = account(db, user_id, "Two")
    load(db, one, plain(), "csv", absorb=True)
    # Not identical: one booking is missing and the second file goes on longer.
    other = reworded(plain(16))
    del other[3]
    stats = load(db, two, other, "csv", absorb=True)
    assert stats.account_id == one.id and stats.created == 4
    assert len(txs(db, one)) == 16 and one.opening_balance == 500


def test_two_csv_formats_in_one_account(db, user_id):
    acct = account(db, user_id, "Everyday")
    load(db, acct, plain(), "csv")
    assert load(db, acct, reworded(plain()), "csv").created == 0
    # Each app's next export repeats known rows and has new ones.
    load(db, acct, plain(20), "csv")
    assert load(db, acct, reworded(plain(20)), "csv").created == 0
    assert len(txs(db, acct)) == 20


def test_a_newer_export_in_the_same_format_keeps_repeats(db, user_id):
    acct = account(db, user_id, "Everyday")
    days = [
        entry(DAY + timedelta(days=2 * i), f"-{3 + i % 4}.50", "Corner Cafe") for i in range(30)
    ]
    load(db, acct, days[:20], "csv")
    assert load(db, acct, days[10:], "csv").created == 10
    assert len(txs(db, acct)) == 30


def test_both_accounts_connected(db, user_id):
    one = account(db, user_id, "FinTS", connected=True)
    two = account(db, user_id, "Aggregator", connected=True)
    load(db, one, plain(), "fints-camt", absorb=True)
    stats = load(db, two, bank(), "enablebanking", absorb=True)
    assert stats.account_id == one.id and len(txs(db, one)) == 12
    maps = [c.account_map for c in db.scalars(select(OpenBankingConnection))]
    assert [list(m.values()) for m in maps] == [[one.id], [one.id]]


def test_the_same_account_three_times(client, db, user_id):
    accts = [account(db, user_id, n) for n in ("A", "B", "C")]
    load(db, accts[0], guru(), "finanzguru")
    load(db, accts[1], plain(), "csv")
    load(db, accts[2], reworded(plain()), "csv")
    db.commit()
    r = client.post("/api/duplicates/merge-certain").json()
    assert r == {"accounts": 2, "transactions": 24}
    db.expire_all()
    assert len(txs(db, accts[0])) == 12


def test_accounts_of_one_connection_and_paypal_stay(db, user_id):
    one, two = account(db, user_id, "One", connected=True), account(db, user_id, "Two")
    conn = db.scalar(select(OpenBankingConnection))
    conn.account_map = {"a": one.id, "b": two.id}
    load(db, one, bank(), "enablebanking")
    load(db, two, plain(), "csv")
    assert duplicates.find_same_accounts(db, user_id) == []
    # The bank account shows every PayPal payment, but only as PayPal's.
    conn.account_map = {}
    giro, pal = account(db, user_id, "Giro"), account(db, user_id, "PayPal")
    paid = [entry(DAY + timedelta(days=2 * i), f"-{200 + i}.00", "PayPal") for i in range(10)]
    load(db, giro, paid, "camt")
    shops = [entry(e.booking_date, str(e.amount), SHOPS[i % 6]) for i, e in enumerate(paid)]
    stats = load(db, pal, shops, "csv", absorb=True)
    assert stats.account_id == pal.id


def split_entries() -> list[Entry]:
    out = guru()
    out[6].parts = [
        EntryPart(out[6].amount + 4, category_hint="Groceries", notes="weekly"),
        EntryPart(Decimal(-4), category_hint="Household"),
    ]
    return out


def test_a_split_from_finanzguru_wins_over_the_bank_copy(db, user_id):
    acct = account(db, user_id, "Everyday")
    load(db, acct, bank(shift=3), "enablebanking")
    stats = load(db, acct, split_entries(), "finanzguru")
    assert stats.split == 1 and stats.merged == 10  # the two at the edges are only suggested
    parts = [t for t in txs(db, acct) if t.group_parts == 2]
    assert len(txs(db, acct)) == 15
    assert {t.category.name for t in parts if t.category} == {"Groceries", "Household"}


def test_the_same_split_in_two_accounts(db, user_id):
    one, two = account(db, user_id, "One"), account(db, user_id, "Two")
    load(db, one, split_entries(), "finanzguru")
    load(db, two, split_entries(), "finanzguru")
    assert duplicates.merge_accounts(db, user_id, two, one) == 12
    assert len(txs(db, one)) == 13


def test_refund_links_survive_a_merge(db, user_id):
    acct = account(db, user_id, "Everyday")
    pair = [entry(DAY, "-50.00", "Shop"), entry(DAY + timedelta(days=9), "50.00", "Friend")]
    load(db, acct, pair, "csv")
    cost, back = txs(db, acct)
    copies = [entry(e.booking_date, str(e.amount), e.counterparty_name or "") for e in pair]
    other = account(db, user_id, "Other")
    load(db, other, copies, "enablebanking")
    cost2, back2 = txs(db, other)
    # Linked on the copy with less to it, which is the one that goes.
    cost.notes, cost.provenance = "mine", {"notes": {"locked": True}}
    back.provenance = {"notes": {"locked": True}}
    back2.refund_of = cost2
    db.flush()
    keep = (cost.id, back.id)
    duplicates.merge_accounts(db, user_id, other, acct)
    db.expire_all()
    left = txs(db, acct)
    assert tuple(t.id for t in left) == keep
    assert left[1].refund_of_id == left[0].id and left[0].refunded == 50


def test_refunds_that_do_not_fit_stop_the_merge(db, user_id):
    acct = account(db, user_id, "Everyday")
    load(db, acct, [entry(DAY, "-50.00", "Shop"), entry(DAY, "40.00", "Ann")], "csv")
    load(
        db,
        acct,
        [entry(DAY + timedelta(days=3), "-50.00", "Shop"), entry(DAY, "30.00", "Bo")],
        "enablebanking",
    )
    costs = [t for t in txs(db, acct) if t.amount == 50]
    backs = [t for t in txs(db, acct) if t.amount != 50]
    for c, b in zip(costs, backs, strict=True):
        b.refund_of = c
    db.flush()
    db.expire_all()
    with pytest.raises(ledger.LedgerError, match="refunds"):
        duplicates.merge_groups(db, user_id, costs[0].group_id, costs[1].group_id)
    # An import carries on and leaves them for the user.
    duplicates.merge_certain(db, user_id, acct.id)
    assert len(txs(db, acct)) == 4


def test_a_split_never_replaces_a_transfer(db, user_id):
    acct, savings = account(db, user_id, "Everyday"), account(db, user_id, "Savings")
    split = entry(DAY, "-50.00", "Savings")
    split.parts = [EntryPart(Decimal(-30)), EntryPart(Decimal(-20))]
    load(db, acct, [split], "finanzguru")
    group = ledger.create_group(
        db,
        user_id,
        [
            ledger.SplitSpec(
                date=DAY, amount=Decimal(50), source_id=acct.id, destination_id=savings.id
            )
        ],
    )
    other = next(t for t in txs(db, acct) if t.group_id != group.id)
    with pytest.raises(ledger.LedgerError, match="transfer"):
        duplicates.merge_groups(db, user_id, group.id, other.group_id)


# --- together with rules that make transfers ----------------------------------------------------

PAYPAL = "PayPal Europe"


def paypal_rule(client, acct):
    r = client.post(
        "/api/rules",
        json={
            "name": "PayPal",
            "triggers": [{"field": "payee", "op": "contains", "value": "paypal"}],
            "actions": [{"type": "transfer_to_account", "value": str(acct.id)}],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def debits(ref: str, shift: int = 0) -> list[Entry]:
    return [
        entry(
            DAY + timedelta(days=5 * i + shift),
            f"-{20 + i}.00",
            PAYPAL,
            purpose=f"{ref} {i}",
            bank_reference=f"{ref}:{i}",
        )
        for i in range(6)
    ]


def paypal_account(db, user_id) -> Account:
    """As its first sync leaves it: the opening balance makes it 0."""
    acct = account(db, user_id, "PayPal", iban="LT601010012345678901")
    rows = [entry(DAY + timedelta(days=5 * i), f"-{20 + i}.00", SHOPS[i]) for i in range(6)]
    load(db, acct, rows, "enablebanking")
    acct.opening_balance = Decimal(135)
    acct.opening_date = DAY - timedelta(days=1)
    db.commit()
    return acct


def balance(db, acct) -> Decimal:
    db.expire_all()
    return ledger.balances(db, acct.user_id, [acct.id])[acct.id]


@pytest.mark.parametrize("both", [True, False])
def test_transfers_a_rule_made_in_both_copies_count_once(client, db, user_id, both):
    paypal = paypal_account(db, user_id)
    one, two = account(db, user_id, "Giro"), account(db, user_id, "Giro bank")
    load(db, one, debits("fg"), "finanzguru")
    if both:
        load(db, two, debits("eb", 1), "enablebanking")
    db.commit()
    rid = paypal_rule(client, paypal)
    r = client.post(f"/api/rules/{rid}/apply", json={"dry_run": False})
    assert len(r.json()) == (12 if both else 6)
    db.expire_all()
    if not both:  # the second copy arrives later, and the rule applies to it at once
        load(db, two, debits("eb", 1), "enablebanking")
        db.commit()
    assert duplicates.merge_accounts(db, user_id, two, one) == 6
    db.commit()
    assert [t.type.value for t in txs(db, one)] == ["transfer"] * 6
    assert balance(db, paypal) == 0


def test_a_rule_follows_the_account_it_transfers_to(client, db, user_id):
    old = account(db, user_id, "PayPal old")
    new = account(db, user_id, "PayPal")
    db.commit()
    paypal_rule(client, old)
    assert client.post(f"/api/rules/suggestions/{old.id}/dismiss").status_code == 204
    db.expire_all()
    duplicates.merge_accounts(db, user_id, old, new)
    db.commit()
    assert client.get("/api/rules").json()[0]["actions"][0]["value"] == str(new.id)
    from tallied.db.models import User

    db.expire_all()
    assert db.get(User, user_id).settings["dismissed_transfer_suggestions"] == [new.id]


def test_accounts_the_user_chose_are_not_merged_into_a_rules_transfer(client, db, user_id):
    paypal = paypal_account(db, user_id)
    giro = account(db, user_id, "Giro")
    load(db, giro, debits("fg")[:1], "finanzguru")
    db.commit()
    rid = paypal_rule(client, paypal)
    client.post(f"/api/rules/{rid}/apply", json={"dry_run": False})
    load(db, giro, [entry(DAY + timedelta(days=9), "-20.00", "Someone")], "enablebanking")
    db.commit()
    a, b = txs(db, giro)
    r = client.patch(f"/api/transactions/{b.id}", json={"destination_name": "Gift"})
    assert r.status_code == 200, r.text
    db.expire_all()
    with pytest.raises(ledger.LedgerError, match="you chose"):
        duplicates.merge_groups(db, user_id, a.group_id, b.group_id)


def test_a_rules_transfer_and_the_other_sources_copy_become_one(client, db, user_id):
    """The rule's account has an IBAN the bank's statement doesn't give."""
    paypal = paypal_account(db, user_id)
    paypal_rule(client, paypal)
    giro = account(db, user_id, "Giro")
    load(db, giro, debits("fg"), "finanzguru")
    other = [
        entry(
            e.booking_date + timedelta(days=3),
            str(e.amount),
            PAYPAL,
            purpose="direct debit",
            counterparty_iban="LU120010001234567891",
        )
        for e in debits("eb")
    ]
    load(db, giro, other, "enablebanking")
    db.commit()
    # At either end of the period only one source covers the day, so the user decides.
    assert len(txs(db, giro)) == 8
    pairs = duplicates.find_pairs(db, user_id, giro.id)
    assert len(pairs) == 2
    for p in pairs:
        duplicates.merge_groups(db, user_id, p.a.group_id, p.b.group_id)
    db.commit()
    assert [t.type.value for t in txs(db, giro)] == ["transfer"] * 6
    assert balance(db, paypal) == 0
