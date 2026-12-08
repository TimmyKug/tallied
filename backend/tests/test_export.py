"""CSV and JSON exports."""

import csv
import io
import json


def _tx(client, **split):
    r = client.post("/api/transactions", json={"splits": [split]})
    assert r.status_code == 201, r.text
    return r.json()["splits"][0]


def test_csv_export_signed_and_filtered(client, checking):
    _tx(
        client,
        date="2026-03-03",
        amount="12.50",
        source_id=checking["id"],
        destination_name="Corner Bakery",
        category_name="Eating out / Coffee",
        tags=["work"],
    )
    _tx(
        client,
        date="2026-03-04",
        amount="1000",
        source_name="Employer",
        destination_id=checking["id"],
    )
    r = client.get("/api/export/transactions.csv")
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text), delimiter=";"))
    by_cp = {row["counterparty"]: row for row in rows}
    assert by_cp["Corner Bakery"]["amount"] == "-12,50"
    assert by_cp["Corner Bakery"]["category"] == "Eating out / Coffee"
    assert by_cp["Corner Bakery"]["tags"] == "work"
    assert by_cp["Employer"]["amount"] == "1000,00"

    r = client.get("/api/export/transactions.csv", params={"q": "bakery", "sep": "."})
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert [row["amount"] for row in rows] == ["-12.50"]
    assert client.get("/api/export/transactions.csv", params={"sep": "x"}).status_code == 422


def test_json_export_has_data_but_no_secrets(client, checking, db, token_client):
    from tallied.db.models import BankConnection, NotificationChannel, User

    _tx(client, date="2026-03-03", amount="5", source_id=checking["id"], destination_name="Kiosk")
    user = db.query(User).one()
    db.add(
        BankConnection(
            user_id=user.id,
            name="Bank",
            blz="12345678",
            server_url="https://bank.example/fints",
            login="me",
            pin_encrypted=b"secret-pin",
            client_state=b"secret-state",
        )
    )
    db.add(
        NotificationChannel(
            user_id=user.id,
            kind="ntfy",
            name="Phone",
            config={"url": "https://ntfy.example/t", "token": "tk_secret"},
        )
    )
    db.commit()
    r = client.get("/api/export/tallied.json")
    assert r.status_code == 200
    data = r.json()
    assert data["format"] == "tallied-export"
    assert any(t["counterparty_name"] in (None, "Kiosk") for t in data["transactions"])
    assert len(data["transactions"]) == 1
    assert data["categories"]
    raw = json.dumps(data)
    for secret in ("secret-pin", "secret-state", "tk_secret", "pin_encrypted", "password_hash"):
        assert secret not in raw
    assert data["notification_channels"][0]["config"] == {"url": "https://ntfy.example/t"}
    assert data["bank_connections"][0]["login"] == "me"
    # An API token (an assistant) gets the export without the bank login name.
    via_token = token_client("read").get("/api/export/tallied.json").json()
    assert "login" not in via_token["bank_connections"][0]
