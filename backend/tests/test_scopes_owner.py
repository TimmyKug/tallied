"""write:budgets, sync:banks and as:owner (a service applying changes the owner approved)."""

import pytest

from tests.test_fints import FakeBank, _connect, fsync


@pytest.fixture
def fints(db):
    fsync.set_product_id(db, "TESTPRODUCT1", user_id=None)
    db.commit()


def _tx(client, account_id):
    r = client.post(
        "/api/transactions",
        json={
            "splits": [
                {
                    "date": "2026-03-01",
                    "amount": "5.00",
                    "source_id": account_id,
                    "destination_name": "Bakery",
                }
            ]
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["splits"][0]


def _cat(client, name):
    return next(c for c in client.get("/api/categories").json() if c["name"] == name)


def test_write_budgets_scope(client, token_client):
    cat = _cat(client, "Groceries")
    budgets = token_client("read", "write:budgets")
    r = budgets.post(
        "/api/budgets", json={"name": "Food", "amount": "300.00", "category_ids": [cat["id"]]}
    )
    assert r.status_code == 201, r.text
    r = budgets.post("/api/piggy-banks", json={"name": "Bike", "target_amount": "500.00"})
    assert r.status_code == 201, r.text
    # Nothing else: no transactions, no accounts.
    assert budgets.post("/api/accounts", json={"name": "X"}).status_code == 403
    # write:annotations alone can't touch budgets any more than before.
    annot = token_client("read", "write:annotations")
    assert annot.post("/api/budgets", json={"name": "B", "amount": "1.00"}).status_code == 403


def test_assistant_cannot_override_owner_but_as_owner_can(client, token_client, checking):
    split = _tx(client, checking["id"])
    food, fun = _cat(client, "Groceries"), _cat(client, "Restaurants")
    # The owner sets the category: locked.
    assert (
        client.patch(f"/api/transactions/{split['id']}", json={"category_id": food["id"]})
    ).status_code == 200
    assistant = token_client("read", "write:annotations")
    r = assistant.patch(f"/api/transactions/{split['id']}", json={"category_id": fun["id"]})
    assert r.status_code == 409
    approved = token_client("read", "write:annotations", "as:owner")
    r = approved.patch(f"/api/transactions/{split['id']}", json={"category_id": fun["id"]})
    assert r.status_code == 200, r.text
    # ...and it counts as the owner's: still locked against the assistant.
    tx = client.get(f"/api/transactions/{split['id']}").json()
    prov = tx["splits"][0]["provenance"]["category_id"]
    assert prov == {"by": "user", "locked": True}
    r = assistant.patch(f"/api/transactions/{split['id']}", json={"category_id": food["id"]})
    assert r.status_code == 409
    # The audit log still names the token.
    log = client.get("/api/audit").json()
    assert any(e["actor"] == "token:t1" for e in log)


def test_as_owner_opens_no_owner_only_endpoint(client, token_client):
    t = token_client("read", "write:transactions", "as:owner")
    assert t.get("/api/auth/tokens").status_code == 403
    assert t.get("/api/users").status_code == 403
    assert t.post("/api/auth/me/reset", json={"confirm": "x"}).status_code == 403
    assert t.put("/api/fints/product-id", json={"product_id": "X"}).status_code == 403
    assert t.post("/api/bank-connections", json={}).status_code in (403, 422)
    # as:owner alone grants no writes.
    alone = token_client("read", "as:owner")
    assert alone.post("/api/budgets", json={"name": "B", "amount": "1.00"}).status_code == 403


def test_sync_banks_scope_syncs_without_tan_dialog(client, token_client, fints, monkeypatch):
    bank = FakeBank()
    monkeypatch.setattr(fsync, "make_client", lambda conn: bank)
    conn = _connect(client)
    t = token_client("read", "sync:banks")
    r = t.post(f"/api/bank-connections/{conn['id']}/sync")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok"
    # It still can't see logins or change the connection.
    assert "login" not in t.get("/api/export/tallied.json").json()["bank_connections"][0]
    assert t.patch(f"/api/bank-connections/{conn['id']}", json={"name": "x"}).status_code == 403
    assert t.delete(f"/api/bank-connections/{conn['id']}").status_code == 403


def test_sync_banks_tan_needed_notifies_owner(client, token_client, fints, monkeypatch):
    bank = FakeBank(init_tan=True, approve_after=2)
    monkeypatch.setattr(fsync, "make_client", lambda conn: bank)
    conn = _connect(client)
    t = token_client("read", "sync:banks")
    r = t.post(f"/api/bank-connections/{conn['id']}/sync")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "tan_required"
    assert "token" not in r.json()
