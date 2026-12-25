"""A transfer that both accounts' statements list is two linked bookings, one per account."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from alembic import command
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from tallied.cli import _alembic_config
from tallied.db import get_engine
from tallied.db.models import Account, RawRecord, Transaction, TransactionType, User
from tallied.domain import ledger
from tallied.importers.base import Entry
from tallied.importers.pipeline import import_entries

GIRO = "DE89370400440532013000"
SAVINGS = "DE02120300000000202051"


@pytest.fixture
def accounts(client, db):
    for name, iban in (("Giro", GIRO), ("Savings", SAVINGS)):
        r = client.post("/api/accounts", json={"name": name, "iban": iban})
        assert r.status_code == 201, r.text
    return [db.scalar(select(Account).where(Account.name == n)) for n in ("Giro", "Savings")]


def _import(db, account, day, amount, *, iban=None, name=None, text="", source="csv"):
    e = Entry(
        booking_date=date(2026, 12, day),
        amount=Decimal(amount),
        counterparty_iban=iban,
        counterparty_name=name,
        purpose=text,
    )
    batch, stats = import_entries(db, account.user_id, account, [e], source=source, notify=False)
    db.commit()
    return batch, stats


def _both(db, giro, savings):
    _import(db, giro, 3, "-50", iban=SAVINGS, name="Me", text="to savings")
    return _import(db, savings, 4, "50", iban=GIRO, name="Me", text="from giro")


def _balances(db, *accounts):
    b = ledger.balances(db, accounts[0].user_id)
    return [b[a.id] for a in accounts]


def _all(db):
    return list(db.scalars(select(Transaction).order_by(Transaction.date, Transaction.id)))


def _linked(db):
    out, into = _all(db)
    assert (out.type, into.type) == (TransactionType.TRANSFER,) * 2
    assert (out.side, into.side) == ("source", "destination")
    assert (out.linked_id, into.linked_id) == (into.id, out.id)
    return out, into


def test_each_account_keeps_its_own_booking(client, db, accounts):
    giro, savings = accounts
    _, stats = _both(db, giro, savings)
    assert (stats.created, stats.transfers_matched) == (1, 1)
    out, into = _linked(db)
    assert (out.date.day, out.description) == (3, "to savings")
    assert (into.date.day, into.description) == (4, "from giro")
    assert _balances(db, giro, savings) == [-50, 50]
    for t, acct in ((out, giro), (into, savings)):
        page = client.get("/api/transactions", params={"account_id": acct.id}).json()
        assert [x["id"] for x in page["items"]] == [t.id]
        assert page["items"][0]["linked"]["id"] == t.linked_id
        found = client.get("/api/transactions", params={"q": f"account:{acct.name}"}).json()
        assert [x["id"] for x in found["items"]] == [t.id]
    # On the way: gone from one account, not in the other yet.
    history = client.get(f"/api/accounts/{savings.id}/history?start=2026-12-03&end=2026-12-04")
    assert [Decimal(p["balance"]) for p in history.json()] == [0, 50]
    # Neither income nor spending, and a second import changes nothing.
    _both(db, giro, savings)
    _linked(db)


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
@pytest.mark.parametrize("named", [0, 1])
def test_one_side_naming_the_account_is_enough(db, accounts, order, named):
    giro, savings = accounts
    sides = [
        (giro, 3, "-50", SAVINGS if named == 0 else None),
        (savings, 4, "50", GIRO if named == 1 else None),
    ]
    for i in order:
        account, day, amount, iban = sides[i]
        _import(db, account, day, amount, iban=iban, name="Me")
    _linked(db)
    assert _balances(db, giro, savings) == [-50, 50]


def test_one_record_counts_for_both_accounts(db, accounts):
    giro, savings = accounts
    _import(db, giro, 3, "-50", iban=SAVINGS)
    # Another amount is another booking; so is money from someone else.
    _import(db, savings, 4, "51", name="Aunt")
    _import(db, savings, 4, "50", iban="DE75512108001245126199", name="Uncle")
    transfer = next(t for t in _all(db) if t.type == TransactionType.TRANSFER)
    assert transfer.side is None and transfer.linked_id is None
    assert _balances(db, giro, savings) == [-50, 151]


def test_unlink_and_link_by_hand(client, db, accounts):
    giro, savings = accounts
    _both(db, giro, savings)
    out, into = _linked(db)
    r = client.delete(f"/api/transactions/{into.id}/link")
    assert r.status_code == 200, r.text
    db.expire_all()
    assert (out.type, into.type) == (TransactionType.WITHDRAWAL, TransactionType.DEPOSIT)
    assert out.linked_id is into.linked_id is out.side is into.side is None
    assert _balances(db, giro, savings) == [-50, 50]
    _both(db, giro, savings)  # stays undone
    assert len(_all(db)) == 2 and out.type == TransactionType.WITHDRAWAL

    found = client.get(f"/api/transactions/{out.id}/link-candidates").json()
    assert [c["id"] for c in found] == [into.id]
    r = client.put(f"/api/transactions/{into.id}/link", json={"other_id": out.id})
    assert r.status_code == 200, r.text
    assert r.json()["splits"][0]["linked"]["account"] == "Giro"
    db.expire_all()
    _linked(db)
    assert _balances(db, giro, savings) == [-50, 50]
    assert client.get(f"/api/transactions/{out.id}/link-candidates").json() == []
    again = client.put(f"/api/transactions/{into.id}/link", json={"other_id": out.id})
    assert again.status_code == 422


def test_link_by_hand_corrects_a_transfer_counted_twice(client, db, accounts):
    """The bank's text named the account, but the other side arrived with a fee taken off."""
    giro, savings = accounts
    _import(db, giro, 3, "-50", iban=SAVINGS)
    _import(db, savings, 4, "49", name="Somebody")
    assert _balances(db, giro, savings) == [-50, 99]
    out, into = _all(db)
    r = client.put(f"/api/transactions/{out.id}/link", json={"other_id": into.id})
    assert r.status_code == 200, r.text
    db.expire_all()
    _linked(db)
    assert _balances(db, giro, savings) == [-50, 49]


def test_what_cannot_be_linked(client, db, accounts):
    giro, _ = accounts
    for account, day, amount in ((giro, 1, "-5"), (giro, 2, "-5"), (giro, 3, "5")):
        _import(db, account, day, amount, name="Shop")
    a, b, c = _all(db)
    for one, two in ((a, a), (a, b), (a, c)):
        r = client.put(f"/api/transactions/{one.id}/link", json={"other_id": two.id})
        assert r.status_code == 422, r.text
    assert client.delete(f"/api/transactions/{a.id}/link").status_code == 422
    assert client.get(f"/api/transactions/{a.id}/link-candidates").json() == []


def test_undoing_an_import_leaves_the_other_record(client, db, accounts):
    giro, savings = accounts
    batch, _ = _both(db, giro, savings)
    assert client.delete(f"/api/imports/{batch.id}").json()["deleted"] == 1
    db.expire_all()
    (left,) = _all(db)
    assert left.side is None and left.linked_id is None
    assert _balances(db, giro, savings) == [-50, 50]
    _import(db, savings, 4, "50", iban=GIRO, text="from giro")
    _linked(db)


def test_reset_keeps_the_other_accounts_booking(client, db, accounts):
    giro, savings = accounts
    _both(db, giro, savings)
    assert client.post(f"/api/accounts/{savings.id}/reset").json()["deleted"] == 1
    db.expire_all()
    assert _balances(db, giro, savings) == [-50, 0]
    _import(db, savings, 4, "50", iban=GIRO, text="from giro")
    _linked(db)
    # Without the account, the money left for somewhere Tallied doesn't know.
    client.post(f"/api/accounts/{savings.id}/reset")
    assert client.delete(f"/api/accounts/{savings.id}").status_code == 204
    db.expire_all()
    (left,) = _all(db)
    assert left.type == TransactionType.WITHDRAWAL and left.side is None


def test_moving_one_side_to_another_account_ends_the_link(client, db, accounts):
    giro, savings = accounts
    _both(db, giro, savings)
    out, into = _linked(db)
    wallet = client.post("/api/accounts", json={"name": "Wallet", "role": "cash_wallet"}).json()
    r = client.patch(f"/api/transactions/{out.id}", json={"destination_id": wallet["id"]})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert out.linked_id is into.linked_id is out.side is None and into.side == "destination"
    b = ledger.balances(db, giro.user_id)
    assert (b[giro.id], b[savings.id], b[wallet["id"]]) == (-50, 50, 50)


def test_duplicates_from_a_second_source_join_the_right_side(db, accounts):
    giro, savings = accounts
    _both(db, giro, savings)
    _import(db, giro, 3, "-50", iban=SAVINGS, name="Me", text="Order 1", source="fints-camt")
    _import(db, savings, 4, "50", iban=GIRO, name="Me", text="Order 1", source="fints-camt")
    out, into = _linked(db)
    for t in (out, into):
        assert {r.source for r in t.raw_records} == {"csv", "fints-camt"}
    assert _balances(db, giro, savings) == [-50, 50]


def test_migration_separates_joined_transfers():
    """Before 0011 the second statement's record only pointed at the first one's booking."""
    url = make_url(str(get_engine().url.render_as_string(hide_password=False)))
    name = f"{url.database}_linked"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    target = url.set(database=name)
    engine = create_engine(target)
    cfg = _alembic_config()
    cfg.set_main_option(
        "sqlalchemy.url", target.render_as_string(hide_password=False).replace("%", "%%")
    )
    try:
        command.upgrade(cfg, "head")
        with Session(engine, expire_on_commit=False) as db:
            user = User(username="u", name="U", password_hash="x")
            db.add(user)
            db.flush()
            giro, savings = (
                Account(user_id=user.id, type="asset", name=n, iban=i)
                for n, i in (("Giro", GIRO), ("Savings", SAVINGS))
            )
            db.add_all([giro, savings])
            db.flush()
            _both(db, giro, savings)
            _import(db, giro, 20, "-7", iban=SAVINGS)  # only one record of this one
            out, into = _all(db)[:2]
            want = (into.date, into.description, into.amount)
            balances = _balances(db, giro, savings)
        command.downgrade(cfg, "0010")
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM transactions")) == 2
            joined = "SELECT count(*) FROM raw_records WHERE transaction_id = :id"
            assert conn.scalar(text(joined), {"id": out.id}) == 2
        command.upgrade(cfg, "head")
        with Session(engine) as db:
            giro, savings = db.get_one(Account, giro.id), db.get_one(Account, savings.id)
            out, into, alone = _all(db)
            assert (out.side, into.side, alone.side) == ("source", "destination", None)
            assert (out.linked_id, into.linked_id) == (into.id, out.id)
            assert (into.date, into.description, into.amount) == want
            assert into.group.created_by == "import:csv"
            for t, acct in ((out, giro), (into, savings)):
                records = db.scalars(select(RawRecord).where(RawRecord.transaction_id == t.id))
                assert [r.account_id for r in records] == [acct.id]
            assert _balances(db, giro, savings) == balances == [-57, 57]
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
