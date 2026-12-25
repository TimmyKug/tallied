"""Where transactions came from: connections, files, both or neither. Synthetic data only."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from tallied import importers
from tallied.db.models import Account
from tallied.domain.origins import CONNECTIONS
from tallied.importers.base import Entry
from tallied.importers.pipeline import import_entries


def entry(day: int, amount: str, name: str, **kw) -> Entry:
    return Entry(
        booking_date=date(2026, 3, day), amount=Decimal(amount), counterparty_name=name, **kw
    )


def search(client, q: str) -> set[str]:
    r = client.get("/api/transactions", params={"q": q})
    assert r.status_code == 200, r.text
    return {s["destination"]["name"] for s in r.json()["items"]}


def test_every_connector_counts_as_a_connection():
    root = Path(importers.__path__[0])
    assert {p.parent.name for p in root.glob("*/sync.py")} == set(CONNECTIONS)


def test_origins_and_search(client, db):
    uid = client.get("/api/auth/me").json()["id"]
    acct = Account(user_id=uid, type="asset", name="Giro")
    db.add(acct)
    db.flush()
    both = entry(2, "-10.50", "Example Shop", purpose="from the file")
    import_entries(
        db, uid, acct, [both, entry(3, "-7.00", "Bakery")], source="csv", filename="march_1.csv"
    )
    import_entries(
        db,
        uid,
        acct,
        [
            entry(2, "-10.50", "EXAMPLE SHOP", purpose="CARD 1"),
            entry(9, "-3.00", "Cinema", purpose="CARD 2"),
        ],
        source="fints-camt",
        filename="My Bank 2026-03-01–2026-03-31",
    )
    db.commit()
    r = client.post(
        "/api/transactions",
        json={
            "splits": [
                {
                    "date": "2026-03-10",
                    "amount": "4",
                    "source_id": acct.id,
                    "destination_name": "Kiosk",
                }
            ]
        },
    )
    assert r.status_code == 201 and r.json()["splits"][0]["origins"] == []

    items = {s["destination"]["name"]: s for s in client.get("/api/transactions").json()["items"]}
    names = {
        k: [(o["kind"], o["source"], o["name"]) for o in s["origins"]] for k, s in items.items()
    }
    file = ("file", "csv", "march_1.csv")
    bank = ("connection", "fints", "My Bank")
    assert names == {
        "Example Shop": [file, bank],
        "Bakery": [file],
        "Cinema": [bank],
        "Kiosk": [],
    }

    assert search(client, "origin:file") == {"Example Shop", "Bakery"}
    assert search(client, "origin:connection") == {"Example Shop", "Cinema"}
    assert search(client, "origin:file -origin:connection") == {"Bakery"}
    assert search(client, "origin:manual") == {"Kiosk"}
    assert search(client, "-origin:manual") == {"Example Shop", "Bakery", "Cinema"}
    assert search(client, "origin:fints") == search(client, 'origin:"my bank"')
    assert search(client, "origin:march_1") == {"Example Shop", "Bakery"}
    assert search(client, "origin:marchx1") == set()
    assert client.get("/api/transactions", params={"q": "origin:"}).status_code == 422

    # Every part of a split transaction keeps the origin of the whole.
    shop = items["Example Shop"]["id"]
    r = client.put(
        f"/api/transactions/{shop}/split", json={"parts": [{"amount": "4"}, {"amount": "6.50"}]}
    )
    assert [len(s["origins"]) for s in r.json()["splits"]] == [2, 2]
    r = client.get("/api/transactions", params={"q": "origin:file origin:connection"})
    assert r.json()["total"] == 2


def test_an_import_without_records_still_tells(client, db):
    from sqlalchemy import delete

    from tallied.db.models import RawRecord

    uid = client.get("/api/auth/me").json()["id"]
    acct = Account(user_id=uid, type="asset", name="Giro")
    db.add(acct)
    db.flush()
    import_entries(db, uid, acct, [entry(3, "-7.00", "Bakery")], source="fints-mt940")
    db.execute(delete(RawRecord))
    db.commit()
    (s,) = client.get("/api/transactions").json()["items"]
    assert [(o["kind"], o["name"]) for o in s["origins"]] == [("connection", None)]
    assert search(client, "origin:connection") == {"Bakery"}
    assert search(client, "origin:file") == search(client, "origin:manual") == set()
