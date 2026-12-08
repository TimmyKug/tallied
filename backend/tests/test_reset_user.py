"""Settings → Reset all data."""

from sqlalchemy import func, select

from tallied.db.models import Account, ApiToken, Category, Transaction
from tallied.demo import create_demo
from tests.conftest import PASSWORD


def test_reset_deletes_finance_data_and_keeps_the_login(client, db):
    token = client.post("/api/auth/tokens", json={"name": "t", "scopes": ["read"]})
    assert token.status_code == 201, token.text
    acct = client.post("/api/accounts", json={"name": "Giro"}).json()
    r = client.post(
        "/api/transactions",
        json={
            "splits": [
                {
                    "date": "2026-12-01",
                    "amount": "5",
                    "source_id": acct["id"],
                    "destination_name": "Shop",
                }
            ],
        },
    )
    assert r.status_code == 201, r.text
    me = client.get("/api/auth/me").json()

    assert client.post("/api/auth/me/reset", json={"confirm": "nope"}).status_code == 400
    r = client.post("/api/auth/me/reset", json={"confirm": me["username"].upper()})
    assert r.status_code == 200, r.text

    assert db.scalar(select(func.count()).select_from(Transaction)) == 0
    assert db.scalar(select(func.count()).select_from(Account)) == 0
    assert db.scalar(select(func.count()).select_from(Category)) > 0  # defaults are back
    assert db.scalar(select(func.count()).select_from(ApiToken)) == 1
    assert client.get("/api/auth/me").status_code == 200


def test_reset_works_on_a_full_demo_dataset(client, db):
    from sqlalchemy import update

    from tallied.db.models import User

    demo = create_demo(db, months=3)
    me_id = client.get("/api/auth/me").json()["id"]
    # Move the demo data onto the signed-in user.
    for table in Account.metadata.sorted_tables:
        if "user_id" in table.c and table.name not in ("sessions", "users"):
            db.execute(update(table).where(table.c.user_id == demo.id).values(user_id=me_id))
    db.execute(update(User).where(User.id == demo.id).values(username="gone@example.org"))
    db.commit()
    email = client.get("/api/auth/me").json()["username"]
    r = client.post("/api/auth/me/reset", json={"confirm": email})
    assert r.status_code == 200, r.text
    assert db.scalar(select(func.count()).select_from(Transaction)) == 0


def test_delete_my_account(client, db):
    from tallied.db.models import User

    me = client.get("/api/auth/me").json()
    client.post("/api/accounts", json={"name": "Giro"})
    assert client.post("/api/auth/me/delete", json={"confirm": "x"}).status_code == 400
    r = client.post("/api/auth/me/delete", json={"confirm": me["username"], "password": "wrong-pw"})
    assert r.status_code == 400
    r = client.post("/api/auth/me/delete", json={"confirm": me["username"], "password": PASSWORD})
    assert r.status_code == 204, r.text
    assert db.scalar(select(func.count()).select_from(User)) == 0
    assert client.get("/api/auth/me").status_code == 401


def test_only_admin_cannot_leave_others_without_one(client, db):
    from tallied.cli import main

    main(["create-user", "other@example.org", "--no-password"])
    me = client.get("/api/auth/me").json()
    r = client.post("/api/auth/me/delete", json={"confirm": me["username"], "password": PASSWORD})
    assert r.status_code == 409


def test_cli_delete_user(db):
    from tallied.cli import main
    from tallied.db.models import User

    main(["create-user", "gone@example.org", "--no-password"])
    main(["delete-user", "gone@example.org", "--yes"])
    assert not db.scalar(select(User).where(User.username == "gone@example.org"))
