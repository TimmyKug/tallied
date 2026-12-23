"""Splitting a real transaction into parts, refunds, and splits that come with an import."""

import json
from datetime import date
from decimal import Decimal

import pytest

from tests.test_finanzguru import GIRO, HEADER, row

D = Decimal


def pay(client, account, amount="10.00", to="Hot Dog Stand", on="2026-12-01", **more):
    split = {"date": on, "amount": amount, "source_id": account["id"], "destination_name": to}
    r = client.post("/api/transactions", json={"splits": [{**split, **more}]})
    assert r.status_code == 201, r.text
    return r.json()["splits"][0]


def receive(client, account, amount="5.00", who="Friend", on="2026-12-03"):
    split = {"date": on, "amount": amount, "destination_id": account["id"], "source_name": who}
    r = client.post("/api/transactions", json={"splits": [split]})
    assert r.status_code == 201, r.text
    return r.json()["splits"][0]


def split(client, tx, *parts, status=200):
    r = client.put(f"/api/transactions/{tx['id']}/split", json={"parts": list(parts)})
    assert r.status_code == status, r.text
    return r.json()


def balance(client, account):
    return D(client.get(f"/api/accounts/{account['id']}").json()["balance"])


def categories(client, kind="expense"):
    rng = {"start": "2026-12-01", "end": "2026-12-31", "kind": kind}
    rows = client.get("/api/insights/categories", params=rng).json()
    return {r["name"]: D(r["total"]) for r in rows}


# --- splitting ------------------------------------------------------------------------------


def test_split_keeps_the_real_transaction_on_top(client, checking):
    tx = pay(client, checking, description="CARD 123")
    before = balance(client, checking)
    g = split(
        client,
        tx,
        {"id": tx["id"], "amount": "7.00", "category_name": "Food"},
        {"amount": "3.00", "category_name": "Fun", "tags": ["fair"], "description": "Ride"},
    )
    a, b = g["splits"]
    assert a["id"] == tx["id"] and g["title"] == "CARD 123"
    assert {(D(s["group_total"]), s["group_parts"]) for s in (a, b)} == {(D(10), 2)}
    assert [t["name"] for t in b["tags"]] == ["fair"] and a["tags"] == []
    assert (b["description"], b["destination"]["id"]) == ("Ride", a["destination"]["id"])
    assert balance(client, checking) == before
    assert categories(client) == {"Food": D(7), "Fun": D(3)}

    page = client.get("/api/transactions").json()
    assert (page["total"], page["transactions"]) == (2, 1)
    assert [s["id"] for s in page["items"]] == [a["id"], b["id"]]
    # The booked amount finds it although no part has that amount.
    assert client.get("/api/transactions", params={"q": "amount:10"}).json()["total"] == 2


def test_parts_always_add_up(client, checking):
    tx = pay(client, checking)
    split(client, tx, {"amount": "7.00"}, {"amount": "2.99"}, status=422)
    split(client, tx, {"amount": "11.00"}, status=422)
    split(client, tx, {"amount": "10.00"}, {"amount": "0"}, status=422)
    g = split(client, tx, {"amount": "7.00"}, {"amount": "3.00"})
    part = g["splits"][1]
    r = client.patch(f"/api/transactions/{part['id']}", json={"amount": "4.00"})
    assert r.status_code == 422
    # What the bank booked is the same for all parts.
    r = client.patch(f"/api/transactions/{part['id']}", json={"date": "2026-12-05"})
    assert {s["date"] for s in r.json()["splits"]} == {"2026-12-05"}


def test_resplit_and_undo(client, checking):
    tx = pay(client, checking, description="CARD 123")
    g = split(client, tx, {"amount": "7.00", "description": "Lunch"}, {"amount": "3.00"})
    a, b = g["splits"]
    g = split(client, tx, {"id": b["id"], "amount": "4.00"}, {"amount": "6.00"})
    assert [D(s["amount"]) for s in g["splits"]] == [D(4), D(6)]
    assert a["id"] not in [s["id"] for s in g["splits"]]
    g = split(client, b, {"id": b["id"], "amount": "10.00"})
    assert len(g["splits"]) == 1 and g["title"] is None
    assert g["splits"][0]["description"] == "CARD 123"


def test_foreign_ids_and_other_users_parts_are_refused(client, checking):
    a, b = pay(client, checking), pay(client, checking)
    split(client, a, {"id": b["id"], "amount": "10.00"}, status=422)
    split(client, a, {"id": a["id"], "amount": "5"}, {"id": a["id"], "amount": "5"}, status=422)
    assert (
        client.put("/api/transactions/999/split", json={"parts": [{"amount": "1"}]}).status_code
        == 404
    )


def test_split_needs_write_access(client, checking, token_client):
    tx = pay(client, checking)
    c = token_client("read", "write:annotations")
    r = c.put(f"/api/transactions/{tx['id']}/split", json={"parts": [{"amount": "10"}]})
    assert r.status_code == 403


def test_transfers_and_pending_cannot_be_split(client, checking, savings):
    r = client.post(
        "/api/transactions",
        json={
            "splits": [
                {
                    "date": "2026-12-01",
                    "amount": "10",
                    "source_id": checking["id"],
                    "destination_id": savings["id"],
                }
            ]
        },
    )
    split(client, r.json()["splits"][0], {"amount": "4"}, {"amount": "6"}, status=422)
    split(client, pay(client, checking, pending=True), {"amount": "4"}, {"amount": "6"}, status=422)


def test_foreign_amount_is_divided(client, checking):
    tx = pay(client, checking, foreign_amount="11.00", foreign_currency="USD")
    g = split(client, tx, {"amount": "3.33"}, {"amount": "3.33"}, {"amount": "3.34"})
    assert sum(D(s["foreign_amount"]) for s in g["splits"]) == D("11.00")


def test_part_category_does_not_become_the_payees(client, checking):
    tx = pay(client, checking)
    g = split(client, tx, {"amount": "7.00"}, {"amount": "3.00"})
    r = client.patch(f"/api/transactions/{g['splits'][1]['id']}", json={"category_name": "Fun"})
    assert r.status_code == 200
    assert pay(client, checking)["category"] is None


# --- refunds --------------------------------------------------------------------------------


def test_hot_dog_for_a_friend(client, checking):
    """10 for two hot dogs, 5 back: 5 spent, nothing earned, the real balance untouched."""
    tx = pay(client, checking)
    g = split(
        client,
        tx,
        {"amount": "5", "category_name": "Food"},
        {"amount": "5", "category_name": "Food"},
    )
    his = g["splits"][1]
    back = receive(client, checking)
    before = balance(client, checking)
    [c] = client.get(f"/api/transactions/{his['id']}/refund-candidates").json()
    assert c["id"] == back["id"]
    r = client.patch(f"/api/transactions/{back['id']}", json={"refund_of_id": his["id"]})
    assert r.status_code == 200, r.text
    linked = r.json()["splits"][0]
    assert linked["refund_of"]["payee"] == "Hot Dog Stand"

    his = client.get(f"/api/transactions/{his['id']}").json()["splits"][1]
    assert D(his["refunded"]) == 5 and his["refunds"][0]["payee"] == "Friend"
    assert balance(client, checking) == before
    assert categories(client) == {"Food": D(5)} and categories(client, "income") == {}
    [flow] = client.get(
        "/api/insights/cash-flow", params={"start": "2026-12-01", "end": "2026-12-31"}
    ).json()
    assert (D(flow["income"]), D(flow["expense"])) == (0, 5)
    for q, n in (("is:refund", 1), ("is:refunded", 1), ("is:uncategorized", 0)):
        assert client.get("/api/transactions", params={"q": q}).json()["total"] == n, q

    # Neither side can lose its link silently.
    split(client, tx, {"id": tx["id"], "amount": "10"}, status=422)
    split(client, tx, {"id": tx["id"], "amount": "6"}, {"id": his["id"], "amount": "4"}, status=422)

    r = client.patch(f"/api/transactions/{back['id']}", json={"refund_of_id": None})
    assert r.json()["splits"][0]["refund_of"] is None
    assert categories(client) == {"Food": D(10)}


def test_budget_counts_what_was_left_to_pay(client, checking):
    today = date.today().isoformat()
    cat = client.post("/api/categories", json={"name": "Snacks"}).json()
    client.post(
        "/api/budgets", json={"name": "Snacks", "amount": "50", "category_ids": [cat["id"]]}
    )
    tx = pay(client, checking, on=today, category_id=cat["id"])
    back = receive(client, checking, "4.00", on=today)
    client.patch(f"/api/transactions/{back['id']}", json={"refund_of_id": tx["id"]})
    assert D(client.get("/api/budgets").json()[0]["spent"]) == 6


def test_refund_limits(client, checking):
    tx = pay(client, checking, "5.00")
    other = pay(client, checking, "5.00")

    def link(a, b):
        return client.patch(f"/api/transactions/{a['id']}", json={"refund_of_id": b["id"]})

    big = receive(client, checking, "6.00")
    assert link(big, tx).status_code == 422  # more than was spent
    assert link(other, tx).status_code == 422  # not money that came in
    small = receive(client, checking, "3.00")
    assert link(small, tx).status_code == 200
    assert link(receive(client, checking, "3.00"), tx).status_code == 422  # only 2 left
    assert link(receive(client, checking, "2.00"), tx).status_code == 200
    r = client.patch(f"/api/transactions/{tx['id']}", json={"amount": "4.00"})
    assert r.status_code == 422
    # Too much came back: split the incoming payment and use a part.
    g = split(client, big, {"amount": "5.00"}, {"amount": "1.00"})
    assert link(g["splits"][0], other).status_code == 200
    # Deleting the expense leaves the money that came in, as ordinary income again.
    assert client.delete(f"/api/transactions/{other['id']}").status_code == 204
    assert client.get(f"/api/transactions/{big['id']}").json()["splits"][0]["refund_of"] is None


# --- imports --------------------------------------------------------------------------------


def fg_row(amount, bid, parent="", cat="Food;Groceries", tags="", note="", purpose="shop"):
    main, sub = cat.split(";")
    return row(
        "11/28/26", GIRO, "Giro", amount, "Supermarket", "", purpose, main, sub, "no",
        "Card payment", bid, parent, tags=tags, note=note,
    )  # fmt: skip


WHOLE = fg_row("-100.00", "b4", tags="big", note="weekly")
PARTS = [
    fg_row("-70.00", "b4a", "b4"),
    fg_row("-30.00", "b4b", "b4", "Health;Drugstore", tags="soap", note="for bath"),
]


def upload(client, account, *rows):
    r = client.post(
        "/api/imports",
        files={"file": ("export.csv", "\n".join([HEADER, *rows]).encode())},
        data={"format": "finanzguru", "accounts": json.dumps({GIRO: account["id"]})},
    )
    assert r.status_code == 200, r.text
    assert r.json()["errors"] == []
    return r.json()


def bank_csv(client, account, *lines):
    data = "\n".join(["Buchungstag;Betrag;Empfänger;Verwendungszweck", *lines]).encode()
    files = {"file": ("bank.csv", data)}
    config = client.post("/api/imports/detect", files=files).json()["config"]
    r = client.post(
        "/api/imports",
        files=files,
        data={
            "format": "csv",
            "account_id": str(account["id"]),
            "config": json.dumps(config),
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def items(client):
    return client.get("/api/transactions").json()["items"]


def test_import_brings_the_split_along(client, checking):
    # A rule for the payee must not flatten the split.
    rule = {
        "name": "Shop",
        "triggers": [{"field": "payee", "op": "contains", "value": "Supermarket"}],
        "actions": [{"type": "set_category", "value": "Other"}],
    }
    assert client.post("/api/rules", json=rule).status_code == 201
    r = upload(client, checking, WHOLE, *PARTS)
    assert (r["created"], r["split"]) == (1, 1)
    a, b = items(client)
    assert (D(a["amount"]), a["category"]["name"], a["notes"]) == (70, "Groceries", "weekly")
    assert (D(b["amount"]), b["category"]["name"], b["notes"]) == (30, "Drugstore", "for bath")
    assert [t["name"] for t in a["tags"]] == ["big"]
    assert sorted(t["name"] for t in b["tags"]) == ["big", "soap"]
    again = upload(client, checking, WHOLE, *PARTS)
    assert (again["created"], again["split"], again["duplicates"]) == (0, 0, 1)
    assert balance(client, checking) == 900


def test_reimport_splits_a_booking_imported_whole(client, checking):
    upload(client, checking, WHOLE)
    r = upload(client, checking, WHOLE, *PARTS)
    assert (r["created"], r["split"]) == (0, 1) and len(items(client)) == 2


@pytest.mark.parametrize("touch", ["category", "merge"])
def test_reimport_respects_the_users_own_choice(client, checking, touch):
    if touch == "category":
        upload(client, checking, WHOLE)
        tid = items(client)[0]["id"]
        client.patch(f"/api/transactions/{tid}", json={"category_name": "Mine"})
    else:
        upload(client, checking, WHOLE, *PARTS)
        split(client, items(client)[0], {"amount": "100.00"})
    r = upload(client, checking, WHOLE, *PARTS)
    assert (r["created"], r["split"]) == (0, 0) and len(items(client)) == 1


def test_removing_the_first_part_does_not_reimport_the_booking(client, checking):
    upload(client, checking, WHOLE, *PARTS)
    a, b = items(client)
    split(client, a, {"id": b["id"], "amount": "100.00"})
    r = upload(client, checking, WHOLE, *PARTS)
    assert r["created"] == 0 and balance(client, checking) == 900


def test_parts_that_do_not_add_up_are_left_out(client, checking):
    r = upload(client, checking, WHOLE, PARTS[0], fg_row("-20.00", "b4b", "b4"))
    assert (r["created"], r["split"]) == (1, 0)
    assert [D(s["amount"]) for s in items(client)] == [100]


def test_parts_without_their_original_are_one_booking(client, checking):
    r = upload(client, checking, *PARTS)
    assert (r["created"], r["split"]) == (1, 1)
    assert {D(s["group_total"]) for s in items(client)} == {D(100)}
    # The full export later finds the same booking.
    assert upload(client, checking, WHOLE, *PARTS)["created"] == 0


def test_split_booking_is_recognised_in_the_banks_own_export(client, checking):
    upload(client, checking, WHOLE, *PARTS)
    r = bank_csv(client, checking, "2026-11-28;-100.00;Supermarket;card")
    assert (r["created"], r["duplicates"]) == (0, 1)
    # A payment that only equals one part is another payment.
    assert bank_csv(client, checking, "2026-11-28;-70.00;Supermarket;other")["created"] == 1


def test_finanzguru_splits_a_booking_from_the_bank(client, checking):
    bank_csv(client, checking, "2026-11-28;-100.00;Supermarket;card")
    r = upload(client, checking, WHOLE, *PARTS)
    assert (r["created"], r["split"]) == (0, 1)
    assert [D(s["amount"]) for s in items(client)] == [70, 30]


# --- automation -----------------------------------------------------------------------------


def test_equal_parts_are_not_a_double_charge(client, checking, db):
    from tallied.automation.doubles import find_double_charges
    from tallied.db.models import Transaction

    tx = pay(client, checking, "50.00", on=date.today().isoformat())
    split(client, tx, {"amount": "25"}, {"amount": "25"})
    txs = db.query(Transaction).all()
    assert len(txs) >= 2 and find_double_charges(db, txs[0].user_id, txs) == []


def test_subscription_uses_the_whole_payment(client, checking, db):
    from tallied.automation.subscriptions import find_candidates
    from tallied.db.models import Transaction

    for m in ("09", "10", "11", "12"):
        tx = pay(client, checking, "30.00", "Phone Co", f"2026-{m}-02")
    split(client, tx, {"amount": "20"}, {"amount": "10"})
    uid = db.query(Transaction).first().user_id
    [c] = find_candidates(db, uid, date(2026, 12, 20))
    assert c.amounts == [D(30)] * 4 and len(c.transaction_ids) == 5
