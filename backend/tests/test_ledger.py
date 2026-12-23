from decimal import Decimal


def _tx(client, **split):
    r = client.post("/api/transactions", json={"splits": [split]})
    assert r.status_code == 201, r.text
    return r.json()


def test_withdrawal_creates_counterparty_and_updates_balance(client, checking):
    g = _tx(
        client,
        date="2026-03-02",
        amount="42.10",
        source_id=checking["id"],
        destination_name="Corner Grocer",
        description="Weekly shop",
    )
    s = g["splits"][0]
    assert s["type"] == "withdrawal"
    assert s["destination"]["type"] == "expense"
    acct = client.get(f"/api/accounts/{checking['id']}").json()
    assert Decimal(acct["balance"]) == Decimal("957.90")
    # Same payee name again reuses the expense account.
    g2 = _tx(
        client,
        date="2026-03-09",
        amount="10",
        source_id=checking["id"],
        destination_name="corner grocer",
    )
    assert g2["splits"][0]["destination"]["id"] == s["destination"]["id"]


def test_transfer_between_own_accounts(client, checking, savings):
    g = _tx(
        client,
        date="2026-03-05",
        amount="200",
        source_id=checking["id"],
        destination_id=savings["id"],
    )
    assert g["splits"][0]["type"] == "transfer"
    accts = {a["id"]: a for a in client.get("/api/accounts").json()}
    assert Decimal(accts[savings["id"]]["balance"]) == Decimal("200")


def test_deposit(client, checking):
    g = _tx(
        client,
        date="2026-03-01",
        amount="2500",
        destination_id=checking["id"],
        source_name="Example Employer GmbH",
    )
    assert g["splits"][0]["type"] == "deposit"


def test_search_language(client, checking):
    _tx(
        client,
        date="2026-03-02",
        amount="42.10",
        source_id=checking["id"],
        destination_name="Corner Grocer",
        category_name="Food / Groceries",
        tags=["weekly"],
    )
    _tx(
        client,
        date="2026-04-02",
        amount="9.99",
        source_id=checking["id"],
        destination_name="Streamflix",
    )
    page = client.get("/api/transactions", params={"q": "amount>20"}).json()
    assert page["total"] == 1
    assert client.get("/api/transactions", params={"q": "tag:weekly"}).json()["total"] == 1
    assert client.get("/api/transactions", params={"q": "after:2026-04-01"}).json()["total"] == 1
    assert client.get("/api/transactions", params={"q": "streamflix"}).json()["total"] == 1
    assert client.get("/api/transactions", params={"q": "-payee:streamflix"}).json()["total"] == 1
    assert client.get("/api/transactions", params={"q": "amount>>"}).status_code == 422


def test_search_exclude_keeps_empty_fields(client, checking):
    # Neither has a counterparty name of its own (NULL), and one has no category.
    for day, payee, extra in (
        ("2026-03-02", "Corner Grocer", {"category_name": "Food / Groceries"}),
        ("2026-03-03", "Kiosk", {}),
    ):
        _tx(
            client,
            date=day,
            amount="5",
            source_id=checking["id"],
            destination_name=payee,
            **extra,
        )

    def payees(q: str) -> list[str]:
        page = client.get("/api/transactions", params={"q": q}).json()
        return [s["destination"]["name"] for s in page["items"]]

    assert payees("-kiosk") == ["Corner Grocer"]
    assert payees("-category:groceries") == ["Kiosk"]
    assert payees("-category:none") == ["Corner Grocer"]
    assert payees("-subscription:1") == ["Kiosk", "Corner Grocer"]


def test_user_edit_locks_field(client, checking):
    g = _tx(
        client, date="2026-03-02", amount="5", source_id=checking["id"], destination_name="Bakery"
    )
    sid = g["splits"][0]["id"]
    r = client.patch(f"/api/transactions/{sid}", json={"category_name": "Food / Bakery"})
    assert r.status_code == 200, r.text
    s = r.json()["splits"][0]
    assert s["category"]["name"] == "Bakery"
    assert s["provenance"]["category_id"]["locked"] is True


def test_delete_transaction(client, checking):
    g = _tx(
        client, date="2026-03-02", amount="5", source_id=checking["id"], destination_name="Bakery"
    )
    sid = g["splits"][0]["id"]
    assert client.delete(f"/api/transactions/{sid}").status_code == 204
    assert client.get(f"/api/transactions/{sid}").status_code == 404


def test_account_history(client, checking):
    _tx(client, date="2026-03-02", amount="100", source_id=checking["id"], destination_name="A")
    hist = client.get(
        f"/api/accounts/{checking['id']}/history",
        params={"start": "2026-03-01", "end": "2026-03-03"},
    ).json()
    assert len(hist) >= 2


def test_audit_log_records_changes(client, checking):
    g = _tx(
        client, date="2026-03-02", amount="5", source_id=checking["id"], destination_name="Bakery"
    )
    sid = g["splits"][0]["id"]
    client.patch(f"/api/transactions/{sid}", json={"notes": "hello"})
    entries = client.get("/api/audit").json()
    assert any(e["action"] in ("update", "create") for e in entries)


def test_counterparties_sharing_an_iban(db):
    from tallied.db.models import AccountType, User
    from tallied.domain.ledger import get_or_create_counterparty, names_compatible

    user = User(username="iban@example.org", name="I")
    db.add(user)
    db.flush()
    exp = AccountType.EXPENSE
    provider = "NL02ABNA0123456789"
    a = get_or_create_counterparty(db, user.id, exp, "Tunewave Music AB", provider)
    b = get_or_create_counterparty(db, user.id, exp, "Ridely BV", provider)
    assert a.id != b.id  # one collection IBAN, two payees
    c = get_or_create_counterparty(db, user.id, exp, "TUNEWAVE MUSIC", provider)
    assert c.id == a.id  # another spelling of the same payee
    assert get_or_create_counterparty(db, user.id, exp, None, provider).id == a.id
    assert names_compatible("Stadtwerke Musterstadt GmbH", "STADTWERKE MUSTERSTADT")
    assert not names_compatible("Tunewave Music AB", "Ridely BV")
    db.rollback()
