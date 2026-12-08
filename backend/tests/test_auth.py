from tests.conftest import PASSWORD


def test_status_and_signup_once(anon):
    assert anon.get("/api/auth/status").json()["signup_open"] is True
    r = anon.post("/api/auth/signup", json={"username": "a@example.org", "password": PASSWORD})
    assert r.status_code == 201
    assert anon.get("/api/auth/me").json()["username"] == "a@example.org"
    r = anon.post("/api/auth/signup", json={"username": "b@example.org", "password": PASSWORD})
    assert r.status_code == 403


def test_signup_seeds_categories(client):
    cats = client.get("/api/categories").json()
    assert len(cats) > 20
    assert any(c["name"] == "Groceries" for c in cats)


def test_login_logout(client):
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401
    bad = client.post("/api/auth/login", json={"username": "owner@example.org", "password": "nope"})
    assert bad.status_code == 401
    ok = client.post(
        "/api/auth/login", json={"username": "owner@example.org", "password": PASSWORD}
    )
    assert ok.status_code == 200
    assert client.get("/api/auth/me").status_code == 200


def test_token_scopes(client, token_client, checking):
    reader = token_client("read")
    assert reader.get("/api/accounts").status_code == 200
    assert reader.post("/api/accounts", json={"name": "X"}).status_code == 403
    assert reader.get("/api/auth/tokens").status_code == 403  # tokens can't manage tokens

    annotator = token_client("read", "write:annotations")
    r = client.post(
        "/api/transactions",
        json={
            "splits": [
                {
                    "date": "2026-03-01",
                    "amount": "5.00",
                    "source_id": checking["id"],
                    "destination_name": "Bakery",
                }
            ]
        },
    )
    split = r.json()["splits"][0]
    # Annotations are allowed, ledger fields are not.
    cat = next(c for c in client.get("/api/categories").json() if c["name"] == "Groceries")
    assert (
        annotator.patch(
            f"/api/transactions/{split['id']}", json={"category_id": cat["id"]}
        ).status_code
        == 200
    )
    assert (
        annotator.patch(f"/api/transactions/{split['id']}", json={"amount": "6.00"}).status_code
        == 403
    )


def test_unknown_scope_rejected(client):
    r = client.post("/api/auth/tokens", json={"name": "x", "scopes": ["root"]})
    assert r.status_code == 422


def test_meta_is_public(anon):
    m = anon.get("/api/meta").json()
    assert m["fints_enabled"] is False
    assert "read" in m["scopes"]


def test_login_attempts_are_limited(client):
    from tallied.api import routes_auth

    routes_auth._limiter._fails.clear()
    client.post("/api/auth/logout")
    bad = {"username": "owner@example.org", "password": "not the password"}
    codes = [client.post("/api/auth/login", json=bad).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429
    # Blocked even with the right password until the window passes.
    good = {"username": "owner@example.org", "password": PASSWORD}
    assert client.post("/api/auth/login", json=good).status_code == 429
    routes_auth._limiter._fails.clear()
    assert client.post("/api/auth/login", json=good).status_code == 200


def test_numeric_settings_validated_and_clearable(client):
    r = client.patch("/api/auth/me", json={"settings": {"forecast_min_balance": "250,50"}})
    assert r.status_code == 200, r.text
    assert r.json()["settings"]["forecast_min_balance"] == "250.50"
    for bad in ("lots", "NaN", "Infinity"):
        r = client.patch("/api/auth/me", json={"settings": {"notify_min_amount": bad}})
        assert r.status_code == 422, bad
    r = client.patch("/api/auth/me", json={"settings": {"forecast_min_balance": None}})
    assert r.json()["settings"]["forecast_min_balance"] is None
