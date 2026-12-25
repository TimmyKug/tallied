"""Shared expenses (Splitwise, Tricount): a group's entries against the bank's bookings."""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest

from tallied.importers.base import Entry, ImportErrorMessage
from tallied.importers.pipeline import import_entries
from tallied.importers.shared.splitwise import is_splitwise, parse_splitwise
from tallied.importers.shared.tricount import _request, fetch_registry, link_key, parse_registry

HEAD = "Date,Description,Category,Cost,Currency,Alex Example,Ben,Cleo\n\n"
DINNER = "2026-05-02,Dinner Trattoria,Dining out,90.00,EUR,60.00,-30.00,-30.00\n"
TAXI = "2026-05-03,Taxi,Taxi,30.00,EUR,-10.00,20.00,-10.00\n"
NOT_ME = "2026-05-03,Ice cream,Dining out,8.00,EUR,0.00,4.00,-4.00\n"
PAID_BACK = "2026-05-10,Ben paid Alex E.,Payment,25.00,EUR,-25.00,25.00,0.00\n"
TOTAL = "\n2026-05-11,Total balance, , ,EUR,25.00,19.00,-44.00\n"
FILE = HEAD + DINNER + TAXI + NOT_ME + PAID_BACK + TOTAL
NAME = "rome-trip_2026-05-11_export.csv"


def bank(db, account_id, *rows):
    from tallied.db.models import Account

    acct = db.get(Account, account_id)
    entries = [Entry(date.fromisoformat(d), Decimal(a), counterparty_name=n) for d, a, n in rows]
    import_entries(db, acct.user_id, acct, entries, source="camt", notify=False)
    db.commit()


def detect(client, text=FILE, **data):
    r = client.post("/api/imports/detect", files={"file": (NAME, text)}, data=data)
    assert r.status_code == 200, r.text
    return r.json()


def run(client, text=FILE, target="new", me="Alex Example", ok=True, **data):
    key = detect(client, text)["accounts"][0]["key"]
    r = client.post(
        "/api/imports",
        files={"file": (NAME, text)},
        data={"format": "splitwise", "me": me, "accounts": json.dumps({key: target}), **data},
    )
    if ok:
        assert r.status_code == 200, r.text
    return r.json() if ok else r


def accounts(client):
    return {
        a["name"]: float(a["balance"]) for a in client.get("/api/accounts").json() if a["balance"]
    }


def spending(db):
    """What counts as spent and as income, the way every report adds it up."""
    from sqlalchemy import func, select

    from tallied.db.models import Transaction, TransactionType
    from tallied.domain import ledger

    db.expire_all()
    spent = db.scalar(
        select(func.sum(ledger.net_amount())).where(Transaction.type == TransactionType.WITHDRAWAL)
    )
    income = db.scalar(
        select(func.sum(Transaction.amount)).where(
            Transaction.type == TransactionType.DEPOSIT, ledger.not_a_refund()
        )
    )
    return float(spent or 0), float(income or 0)


BOOKINGS = (
    ("2026-05-04", "-90.00", "Trattoria Roma"),
    ("2026-05-12", "25.00", "Ben Beispiel"),
    ("2026-05-04", "-12.00", "Bakery"),
)


def test_parse_splitwise():
    assert is_splitwise(FILE.encode())
    assert not is_splitwise(b"Date,Description,Amount\n")
    f = parse_splitwise(FILE.encode(), NAME)
    assert f.title == "rome trip" and not f.errors
    assert [e.kind for e in f.groups[0].entries] == ["expense"] * 3 + ["settlement"]
    assert f.groups[0].entries[1].payer == "Ben"
    assert f.groups[0].balance("Alex Example") == 25


def test_detect_suggests_me(client):
    d = detect(client)
    assert (d["format"], d["source"], d["me"]) == ("splitwise", "Splitwise", None)
    assert d["people"] == ["Alex Example", "Ben", "Cleo"]
    d = detect(client, me="Alex Example")
    assert d["count"] == 3 and d["accounts"][0]["balance"] == "25.00"


def test_only_my_share_counts(client, db, checking):
    bank(db, checking["id"], *BOOKINGS)
    r = run(client)
    assert r["not_found"] == [] and r["errors"] == []
    assert (r["linked"], r["transfers_matched"]) == (1, 1)
    # Dinner 30 of 90, taxi 10, bakery 12. Ben's 25 is no income.
    assert spending(db) == (52.0, 0.0)
    assert accounts(client) == {"Checking": 923.0, "rome trip": 25.0}
    assert r["group_balances"][0]["app"] == "25.00"
    assert float(r["group_balances"][0]["tallied"]) == 25


def test_again_changes_nothing_and_remembers(client, db, checking):
    bank(db, checking["id"], *BOOKINGS)
    run(client)
    d = detect(client)
    assert d["me"] == "Alex Example" and d["accounts"][0]["account_id"]
    r = run(client)
    assert (r["created"], r["duplicates"], r["removed"]) == (0, 3, 0)
    assert spending(db) == (52.0, 0.0)


def test_not_found_is_left_out_until_the_bank_has_it(client, db, checking):
    r = run(client)
    assert [m["description"] for m in r["not_found"]] == ["Dinner Trattoria", "Ben paid Alex E."]
    assert spending(db) == (10.0, 0.0)
    bank(db, checking["id"], *BOOKINGS)
    assert run(client)["not_found"] == []
    assert spending(db) == (52.0, 0.0)


def test_cash(client, db, checking):
    wallet = client.post("/api/accounts", json={"name": "Wallet", "type": "cash"}).json()
    r = run(client, paid_from=wallet["id"])
    assert r["not_found"] == []
    assert spending(db) == (40.0, 0.0)
    assert accounts(client) == {"Checking": 1000.0, "Wallet": -65.0, "rome trip": 25.0}
    for b in client.get("/api/imports").json():
        client.delete(f"/api/imports/{b['id']}")
    assert spending(db) == (0.0, 0.0)
    assert accounts(client)["Wallet"] == 0


def test_undo_restores_the_bank_bookings(client, db, checking):
    bank(db, checking["id"], *BOOKINGS)
    r = run(client)
    assert client.delete(f"/api/imports/{r['batch_id']}").status_code == 200
    assert spending(db) == (102.0, 25.0)
    assert accounts(client) == {"Checking": 923.0, "rome trip": 0.0}
    run(client)
    assert spending(db) == (52.0, 0.0)


def test_changed_and_deleted_in_the_app(client, db, checking):
    bank(db, checking["id"], *BOOKINGS)
    run(client)
    edited = HEAD + DINNER.replace("60.00,-30.00,-30.00", "45.00,-45.00,0.00") + NOT_ME
    r = run(client, edited)
    assert r["removed"] == 3
    assert spending(db) == (57.0, 25.0)  # dinner 45, bakery 12; Ben's money is unexplained again
    assert accounts(client)["rome trip"] == 45


def test_dry_run_tells_and_changes_nothing(client, db, checking):
    bank(db, checking["id"], *BOOKINGS)
    before = accounts(client)
    r = run(client, dry_run="true")
    assert accounts(client) == before and spending(db) == (102.0, 25.0)
    assert [b["importer"] for b in client.get("/api/imports").json()] == ["camt"]
    plan = {p["title"]: p for p in r["plan"]}
    dinner = plan["Dinner Trattoria"]
    assert (dinner["action"], dinner["mine"]) == ("linked", "30.00")
    assert (dinner["bank"]["payee"], dinner["bank"]["account"]) == ("Trattoria Roma", "Checking")
    assert (plan["Taxi"]["action"], plan["Taxi"]["mine"]) == ("share", "10.00")
    assert plan["Ben paid Alex E."]["action"] == "transfer"
    # Doing it gives what the preview said.
    assert float(r["group_balances"][0]["tallied"]) == 25
    run(client)
    assert accounts(client)["rome trip"] == 25
    assert run(client, HEAD + DINNER, dry_run="true")["plan"][0]["action"] == "removed"
    assert accounts(client)["rome trip"] == 25


def test_reject_a_match(client, db, checking):
    bank(db, checking["id"], *BOOKINGS, ("2026-05-07", "-90.00", "Hardware store"))
    plan = {p["title"]: p for p in run(client, dry_run="true")["plan"]}
    dinner = plan["Dinner Trattoria"]
    no = [[dinner["id"], dinner["bank"]["id"]]]
    again = {p["title"]: p for p in run(client, dry_run="true", rejected=json.dumps(no))["plan"]}
    dinner = again["Dinner Trattoria"]
    assert dinner["bank"]["payee"] == "Hardware store"
    no.append([dinner["id"], dinner["bank"]["id"]])
    r = run(client, rejected=json.dumps(no))
    assert r["linked"] == 0 and [m["description"] for m in r["not_found"]] == ["Dinner Trattoria"]


def test_same_amount_at_two_payees_is_not_guessed(client, db, checking):
    bank(db, checking["id"], ("2026-05-02", "-90.00", "Shop A"), ("2026-05-02", "-90.00", "Shop B"))
    assert run(client)["linked"] == 0


def test_refuses_wrong_accounts(client, db, checking):
    bank(db, checking["id"], *BOOKINGS)
    assert run(client, target=checking["id"], ok=False).status_code == 422
    assert run(client, me="Nobody", ok=False).status_code == 422


def test_another_group_needs_its_own_account(client, db, checking):
    acct = run(client)["batches"][0]["account_id"]
    other = FILE.replace("Ben", "Dana").replace("rome", "oslo").replace("2026-05-0", "2026-04-0")
    assert run(client, other, target=acct, ok=False).status_code == 422


def test_who_paid_is_unclear(client, db, checking):
    """Two people paid: my part of the payment isn't in the file."""
    r = run(client, HEAD + "2026-05-02,Hotel,Hotel,300.00,EUR,50.00,50.00,-100.00\n")
    assert r["created"] == 0 and len(r["not_found"]) == 1


def test_a_group_in_another_currency(client, db, checking):
    """Booked in its own currency, found in a statement that names none, and converted in totals:
    only the user's share counts there too."""
    from tallied.db.models import Account, ExchangeRate

    day = date.today() - timedelta(days=9)
    db.add(ExchangeRate(day=day, rates={"VND": "25000"}))
    db.commit()
    acct = {"name": "Dong", "currency": "VND", "opening_balance": "5000000"}
    dong = client.post("/api/accounts", json=acct).json()
    entry = Entry(
        day + timedelta(days=1), Decimal(-900000), currency="", counterparty_name="Trattoria Roma"
    )
    own = db.get(Account, dong["id"])
    import_entries(db, own.user_id, own, [entry], source="csv", notify=False)
    db.commit()
    text = (
        "Date,Description,Category,Cost,Currency,Alex Example,Ben\n\n"
        f"{day},Dinner Trattoria,Dining out,900000,VND,600000,-600000\n"
        f"{day},Taxi,Taxi,100000,VND,-50000,50000\n"
    )
    r = run(client, text)
    assert (r["linked"], r["not_found"]) == (1, [])
    group = next(a for a in client.get("/api/accounts").json() if a["name"] == "rome trip")
    assert (group["currency"], Decimal(group["balance"])) == ("VND", 550000)
    flow = client.get("/api/insights/cash-flow?months=3").json()
    assert sum(Decimal(m["expense"]) for m in flow) == 14  # 300,000 + 50,000 dong
    assert sum(Decimal(m["income"]) for m in flow) == 0
    assert all(m["unconverted"] == [] for m in flow)


# --- Tricount ------------------------------------------------------------------------------------


def member(n, name):
    return {"RegistryMembershipNonUser": {"uuid": n, "alias": {"display_name": name}}}


ALEX, BEN = member("a", "Alex"), member("b", "Ben")


def entry(i, kind, owner, value, shares, **kw):
    return {
        "RegistryEntry": {
            "id": i,
            "status": "ACTIVE",
            "date": "2026-05-02 00:00:00.000000",
            "description": f"Entry {i}",
            "type_transaction": kind,
            "amount": {"currency": "EUR", "value": value},
            "membership_owned": owner,
            "allocations": [
                {"membership": m, "amount": {"currency": "EUR", "value": v}} for m, v in shares
            ],
            "category": "FOOD_AND_DRINK",
            **kw,
        }
    }


REGISTRY = {
    "id": 7,
    "uuid": "group",
    "title": "Rome",
    "memberships": [ALEX, BEN],
    "all_registry_entry": [
        entry(1, "NORMAL", ALEX, "-90.00", [(ALEX, "-30.00"), (BEN, "-60.00")]),
        entry(2, "BALANCE", BEN, "-25.00", [(ALEX, "-25.00")]),
        entry(3, "INCOME", BEN, "40.00", [(ALEX, "20.00"), (BEN, "20.00")]),
        entry(4, "NORMAL", BEN, "-10.00", [(ALEX, "-10.00")], status="DELETED"),
    ],
}


def service(registry, seen=None):
    def answer(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append((request.method, request.url.path))
        if request.method == "POST":
            items = [{"Id": {"id": 1}}, {"Token": {"token": "t"}}, {"UserPerson": {"id": 5}}]
            return httpx.Response(200, json={"Response": items})
        assert request.headers["X-Bunq-Client-Authentication"] == "t"
        assert request.url.params["public_identifier_token"] == "tAbCdEf123"
        return httpx.Response(200, json={"Response": [{"Registry": registry}]})

    return httpx.MockTransport(answer)


def test_tricount():
    seen: list = []
    reg = fetch_registry("https://tricount.com/tAbCdEf123", service(REGISTRY, seen))
    assert seen == [
        ("POST", "/v1/session-registry-installation"),
        ("GET", "/v1/user/5/registry"),
    ]
    f = parse_registry(reg)
    assert f.errors == [] and f.people == ["Alex", "Ben"]
    assert [e.net.get("Alex") for e in f.groups[0].entries] == [60, -25, 20]
    assert f.groups[0].entries[0].category == "Food and drink"


def test_tricount_paid_in_another_currency():
    """As the service really answers: the payer is listed with a share of zero, and an amount
    paid in another currency comes converted to the group's."""
    e = entry(1, "BALANCE", ALEX, "-11.71", [(BEN, "-11.71"), (ALEX, "0.00")])
    e["RegistryEntry"] |= {
        "amount_local": {"currency": "USD", "value": "-15.00"},
        "exchange_rate": "0.780666666666667",
        "category": "UNCATEGORIZED",
    }
    f = parse_registry({**REGISTRY, "all_registry_entry": [e]})
    [got] = f.groups[0].entries
    assert f.errors == [] and got.kind == "settlement" and got.category == ""
    assert {p: str(v) for p, v in got.net.items()} == {"Alex": "11.71", "Ben": "-11.71"}


def test_tricount_import(client, db, checking, monkeypatch):
    from tallied.api import routes_imports

    monkeypatch.setattr(routes_imports, "fetch_registry", lambda link: REGISTRY)
    bank(db, checking["id"], *BOOKINGS)
    link = {"link": "tricount.com/tAbCdEf123"}
    d = client.post("/api/imports/detect", data=link).json()
    accounts_map = json.dumps({d["accounts"][0]["key"]: "new"})
    r = client.post("/api/imports", data={**link, "me": "Alex", "accounts": accounts_map})
    assert r.status_code == 200, r.text
    # 25 is dated ten days before the bank's booking: too far apart to be sure.
    assert [m["amount"] for m in r.json()["not_found"]] == ["25.00"]
    assert spending(db) == (42.0, 45.0)


def test_settling_needs_an_incomplete_file(client, monkeypatch):
    from tallied.api import routes_imports

    monkeypatch.setattr(routes_imports, "fetch_registry", lambda link: REGISTRY)
    data = {"link": "tricount.com/tAbCdEf123", "me": "Alex", "settled": '["x"]'}
    assert client.post("/api/imports", data=data).status_code == 422


def test_tricount_links_and_answers():
    assert link_key("tAbCdEf123") == link_key("https://tricount.com/en/tAbCdEf123/")
    for bad in ("https://example.org/tAbCdEf123", "https://tricount.com/", "a b"):
        with pytest.raises(ImportErrorMessage):
            link_key(bad)
    with pytest.raises(ImportErrorMessage):
        fetch_registry("tAbCdEf123", service("nonsense"))
    with pytest.raises(ImportErrorMessage):
        parse_registry({"title": "x"})
    old = httpx.MockTransport(lambda _: httpx.Response(422, text="Please update your app"))
    with pytest.raises(ImportErrorMessage, match="newer version"):
        fetch_registry("tAbCdEf123", old)
    with httpx.Client() as c, pytest.raises(RuntimeError):
        _request(c, "PUT", "/v1/user/5/registry")


# --- Finanzguru Split ----------------------------------------------------------------------------


def fg_tx(i, group, payer, amount, shares, day="2026-05-02", **kw):
    money = {"amount": amount, "currency": "EUR"}
    return {
        "id": f"t{i}",
        "groupId": group,
        "doneByMemberId": payer,
        "splits": [{"memberId": m, "amount": v} for m, v in shares],
        "amountInGroupCurrency": money,
        "amountOriginalInput": money,
        "date": day,
        **kw,
    }


FG_SPLIT = {
    "text": "",
    "devices": [],
    "memberships": [{"id": "m1", "groupId": "g1", "name": "Alex"}, {"id": "n1", "groupId": "g2"}],
    "groups": [{"id": "g1", "name": "Rome"}, {"id": "g2", "name": "Flat"}],
    "transactions": [
        # Three thirds of 90.01, each rounded: the others owe 60.00.
        fg_tx(1, "g1", "m1", -90.01, [("m1", 30.0), ("m2", 30.0), ("m3", 30.0)], description="A"),
        fg_tx(2, "g1", "m2", 25, [("m1", 25)], "2026-05-10", settlementId="t2"),
        fg_tx(3, "g1", "m1", 9, [("m1", -3), ("m2", -6)], description="Returned"),
        fg_tx(4, "g1", "m2", -5, [("m3", 5)], description="Not me"),
        fg_tx(5, "g2", "n2", -8.4, [("n1", 4.2), ("n2", 4.2)], description="Milk"),
        fg_tx(6, "g2", "n2", -8, [("n1", 1), ("n2", 1)], description="Broken"),
    ],
}


def test_finanzguru_split(client, db, checking):
    bank(
        db,
        checking["id"],
        ("2026-05-02", "-90.01", "Trattoria Roma"),
        ("2026-05-12", "25.00", "Ben Beispiel"),
    )
    file = {"file": ("daten.json", json.dumps(FG_SPLIT))}
    d = client.post("/api/imports/detect", files=file).json()
    assert d["complete"] is False
    assert (d["source"], d["people"], d["me"]) == ("Finanzguru Split", ["me"], "me")
    assert {a["name"]: a["balance"] for a in d["accounts"]} == {"Rome": "29.00", "Flat": "-4.20"}
    assert len(d["errors"]) == 1 and "Broken" in d["errors"][0]
    assert {p["counterparty"] for p in d["preview"]} == {"Rome", "Flat"}
    data = {
        "format": d["format"],
        "me": d["me"],
        "accounts": json.dumps({a["key"]: "new" for a in d["accounts"]}),
    }
    r = client.post("/api/imports", files=file, data=data).json()
    assert r["not_found"] == [] and (r["linked"], r["transfers_matched"]) == (1, 1)
    assert accounts(client) == {"Checking": 934.99, "Rome": 29.0, "Flat": -4.2}
    assert spending(db) == (40.21, 0.0)  # 30.01 of the meal, 6 passed on, 4.20 for milk
    again = client.post("/api/imports", files=file, data=data).json()
    assert (again["created"], again["duplicates"], again["removed"]) == (0, 4, 0)

    # Nobody owes anything in Rome any more: the rest is the share of what others entered.
    rome = next(a["key"] for a in d["accounts"] if a["name"] == "Rome")
    both = {**data, "settled": json.dumps([a["key"] for a in d["accounts"]])}
    r = client.post("/api/imports", files=file, data=both).json()
    assert (r["created"], r["removed"]) == (1, 0)
    assert accounts(client) == {"Checking": 934.99, "Rome": 0.0, "Flat": -4.2}
    assert spending(db) == (69.21, 0.0)
    d = client.post("/api/imports/detect", files=file).json()
    assert next(a for a in d["accounts"] if a["key"] == rome)["settled"] is True
    # Taken back by importing without it.
    r = client.post("/api/imports", files=file, data=data).json()
    assert (r["created"], r["removed"]) == (0, 1)
    assert accounts(client)["Rome"] == 29.0 and spending(db) == (40.21, 0.0)
