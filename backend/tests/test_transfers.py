"""Payments to an own account that the bank names only by the service (PayPal, Revolut): the
rule action that makes them transfers, and the suggestion to add the rule. Synthetic data."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from tallied.db.models import Account, AccountType, Transaction, TransactionType, User
from tallied.domain import ledger
from tallied.importers.base import Entry
from tallied.importers.pipeline import import_entries

PP = "PayPal Europe S.a.r.l. et Cie S.C.A"
TODAY = date.today()


def _day(n: int) -> date:
    return TODAY - timedelta(days=n)


def _import(db, name, rows, source="csv"):
    """Import (days ago, amount, counterparty) rows into the account with this name."""
    user_id = db.scalar(select(User.id))
    acct = db.scalar(select(Account).where(Account.name == name, Account.type == AccountType.ASSET))
    if acct is None:
        acct = Account(user_id=user_id, type=AccountType.ASSET, name=name, currency="EUR")
        db.add(acct)
        db.flush()
    entries = [
        Entry(_day(n), Decimal(a), counterparty_name=cp, purpose=f"{cp} {n} {a}")
        for n, a, cp in rows
    ]
    _, stats = import_entries(db, user_id, acct, entries, source=source, notify=False)
    assert not stats.errors
    db.commit()
    return acct


def _paypal(db, rows):
    """A PayPal account as its first sync leaves it: the opening balance makes it 0."""
    acct = _import(db, "PayPal", rows, source="enablebanking")
    acct.opening_balance = -_balance(db, acct)
    acct.opening_date = min(_day(n) for n, _, _ in rows) - timedelta(days=1)
    db.commit()
    return acct


def _balance(db, acct):
    db.expire_all()
    return ledger.balances(db, acct.user_id, [acct.id])[acct.id]


def _types(db, acct):
    db.expire_all()
    return [
        (t.date, t.amount, t.type.value)
        for t in db.scalars(
            select(Transaction).where(ledger.touching(acct.id)).order_by(Transaction.date)
        )
    ]


def _add_suggested(client):
    [s] = client.get("/api/rules/suggestions").json()
    r = client.post("/api/rules", json=s["rule"])
    assert r.status_code == 201, r.text
    changed = client.post(f"/api/rules/{r.json()['id']}/apply", json={"dry_run": False})
    assert changed.status_code == 200, changed.text
    return s, changed.json()


def test_paypal_debits_are_noticed_and_the_rule_makes_them_transfers(client, db):
    giro = _import(
        db,
        "Giro",
        [
            (90, "-9.00", PP),  # before PayPal's history: the only record of that purchase
            (38, "-20.00", PP),
            (28, "-15.00", PP),
            (18, "-30.00", PP),
            (17, "-20.00", "Corner Bakery"),
        ],
    )
    paypal = _paypal(
        db, [(40, "-20.00", "Shop A"), (30, "-15.00", "Shop B"), (20, "-30.00", "Shop A")]
    )
    s, changed = _add_suggested(client)
    assert (s["account_id"], s["payee"], s["count"]) == (paypal.id, "PayPal", 3)
    assert Decimal(s["total"]) == 65
    assert len(changed) == 3 and changed[0]["changes"] == {"transfer_with": "PayPal"}
    assert [(a, t) for _, a, t in _types(db, giro)] == [
        (9, "withdrawal"),
        (20, "transfer"),
        (15, "transfer"),
        (30, "transfer"),
        (20, "withdrawal"),
    ]
    # Each purchase counts once, and PayPal's balance still matches.
    assert _balance(db, paypal) == 0
    assert client.get("/api/rules/suggestions").json() == []

    # From now on: PayPal is owed the money until the bank's debit arrives.
    _import(db, "PayPal", [(5, "-12.00", "Shop C")], source="enablebanking")
    assert _balance(db, paypal) == -12
    _import(db, "Giro", [(3, "-12.00", PP)])
    assert _balance(db, paypal) == 0
    assert _types(db, giro)[-1][2] == "transfer"


@pytest.mark.parametrize("split", [False, True])
def test_debit_after_the_first_sync_for_a_purchase_it_knew(client, db, split):
    paypal = _paypal(db, [(1, "-20.00", "Shop A")])
    # The first sync was a while ago; the bank collects the money only now.
    from tallied.db.models import ImportBatch

    batch = db.scalar(select(ImportBatch))
    batch.started_at -= timedelta(days=1)
    db.commit()
    if split:
        tx = db.scalar(select(Transaction).where(Transaction.source_id == paypal.id))
        parts = [{"id": tx.id, "amount": "15.00"}, {"amount": "5.00"}]
        r = client.put(f"/api/transactions/{tx.id}/split", json={"parts": parts})
        assert r.status_code == 200, r.text
    rule = {
        "name": "PayPal",
        "triggers": [{"field": "payee", "op": "contains", "value": "paypal"}],
        "actions": [{"type": "transfer_to_account", "value": str(paypal.id)}],
    }
    assert client.post("/api/rules", json=rule).status_code == 201
    _import(db, "Giro", [(0, "-20.00", PP)])
    assert _balance(db, paypal) == 0


@pytest.mark.parametrize("bank_first", [True, False])
@pytest.mark.parametrize("same_source", [True, False])
def test_an_account_that_reports_top_ups_gets_one_transfer(client, db, bank_first, same_source):
    """Revolut's statement has the money coming in: both sides become one booking."""
    card = Account(
        user_id=db.scalar(select(User.id)), type=AccountType.ASSET, name="Revolut", currency="EUR"
    )
    db.add(card)
    db.commit()
    rule = {
        "name": "Top-ups",
        "triggers": [{"field": "payee", "op": "contains", "value": "revolut"}],
        "actions": [{"type": "transfer_to_account", "value": str(card.id)}],
    }
    assert client.post("/api/rules", json=rule).status_code == 201
    bank = [(10, "-50.00", "Revolut**1234*"), (3, "-50.00", "Revolut**1234*")]
    # The shop gives the same amount back on the day of a top-up: a refund, no top-up.
    own = [
        (10, "50.00", "Example Owner"),
        (3, "50.00", "Shop A"),
        (3, "50.00", "Example Owner"),
        (5, "-50.00", "Shop A"),
    ]
    source = "enablebanking" if same_source else "csv"
    steps = [("Giro", bank, "enablebanking"), ("Revolut", own, source)]
    for name, rows, src in steps if bank_first else reversed(steps):
        _import(db, name, rows, source=src)
    assert sorted(t for _, _, t in _types(db, card)) == [
        "deposit",
        "transfer",
        "transfer",
        "withdrawal",
    ]
    assert _balance(db, card) == 100
    # Importing either again adds nothing.
    for name, rows, src in steps:
        _import(db, name, rows, source=src)
    assert _balance(db, card) == 100


def test_cash_withdrawals_to_an_account_kept_by_hand(client, db):
    giro = _import(db, "Giro", [(400, "-100.00", "ATM Main Street")])
    cash = client.post("/api/accounts", json={"name": "Wallet", "type": "asset"}).json()
    r = client.post(
        "/api/rules",
        json={
            "name": "Cash",
            "triggers": [{"field": "payee", "op": "starts", "value": "atm"}],
            "actions": [{"type": "transfer_to_account", "value": str(cash["id"])}],
        },
    )
    url = f"/api/rules/{r.json()['id']}/apply"
    # The preview changes nothing.
    assert len(client.post(url, json={"dry_run": True}).json()) == 1
    assert _types(db, giro)[0][2] == "withdrawal"
    assert len(client.post(url, json={"dry_run": False}).json()) == 1
    assert _balance(db, db.get(Account, cash["id"])) == 100


def test_accounts_the_user_chose_stay(client, db):
    _import(db, "Giro", [(9, "-1.00", PP), (8, "-2.00", PP), (7, "-3.00", PP)])
    _paypal(db, [(10, "-1.00", "Shop A")])
    _add_suggested(client)
    db.expire_all()
    tx = db.scalar(select(Transaction).where(Transaction.amount == 3))
    assert tx.type == TransactionType.TRANSFER
    r = client.patch(f"/api/transactions/{tx.id}", json={"destination_name": "PayPal gift"})
    assert r.status_code == 200, r.text
    rule = client.get("/api/rules").json()[0]
    changed = client.post(f"/api/rules/{rule['id']}/apply", json={"dry_run": False}).json()
    assert changed == []
    db.expire_all()
    assert db.get(Transaction, tx.id).type == TransactionType.WITHDRAWAL


def test_suggestions_can_be_declined_and_need_a_pattern(client, db):
    _import(db, "Giro", [(9, "-1.00", PP), (8, "-2.00", PP), (7, "-4.00", "Giro fees")])
    paypal = _paypal(db, [(10, "-1.00", "Shop A")])
    assert client.get("/api/rules/suggestions").json() == []  # two may be chance
    _import(db, "Giro", [(6, "-3.00", "PAYPAL *SHOP A")])
    assert len(client.get("/api/rules/suggestions").json()) == 1
    assert client.post(f"/api/rules/suggestions/{paypal.id}/dismiss").status_code == 204
    assert client.get("/api/rules/suggestions").json() == []


def test_a_rules_only_token_cannot_change_accounts(client, token_client, db):
    giro = _import(db, "Giro", [(9, "-1.00", PP)])
    shop = db.scalar(select(Account).where(Account.type == AccountType.EXPENSE))
    rule = {
        "name": "x",
        "triggers": [{"field": "payee", "op": "contains", "value": "paypal"}],
        "actions": [{"type": "transfer_to_account", "value": str(giro.id)}],
    }
    assert client.post("/api/rules", json=rule).status_code == 201
    rid = client.get("/api/rules").json()[0]["id"]
    # Only the user's own accounts qualify.
    for bad in ("", "999999", str(shop.id)):
        body = {**rule, "actions": [{"type": "transfer_to_account", "value": bad}]}
        assert client.post("/api/rules", json=body).status_code == 422
    token = token_client("read", "write:rules")
    assert token.post("/api/rules", json=rule).status_code == 403
    assert token.put(f"/api/rules/{rid}", json=rule).status_code == 403
    assert token.post(f"/api/rules/{rid}/apply", json={"dry_run": False}).status_code == 403
    assert token.post(f"/api/rules/{rid}/apply", json={"dry_run": True}).status_code == 200


def test_an_expense_with_a_refund_linked_to_it_stays(client, db):
    giro = _import(
        db,
        "Giro",
        [(9, "-20.00", PP), (8, "-15.00", PP), (7, "-30.00", PP), (6, "-10.00", PP)],
    )
    _import(db, "Giro", [(2, "5.00", "Friend")])
    _paypal(db, [(10, "-20.00", "Shop A"), (10, "-30.00", "Shop B")])
    ids = {t.amount: t.id for t in db.scalars(select(Transaction).where(ledger.touching(giro.id)))}
    r = client.patch(f"/api/transactions/{ids[5]}", json={"refund_of_id": ids[10]})
    assert r.status_code == 200, r.text
    s, changed = _add_suggested(client)
    assert s["count"] == len(changed) == 3
    assert _types(db, giro)[-2:] == [
        (_day(6), 10, "withdrawal"),
        (_day(2), 5, "deposit"),
    ]
