"""Writes a browser makes for another site are refused, whatever signs the request in."""

from fastapi.testclient import TestClient

CSV = b"Buchungstag;Betrag;Verwendungszweck\n01.03.2026;-5,00;fake\n"


def _strip(client: TestClient) -> TestClient:
    client.headers.pop("X-Tallied-Client", None)
    return client


def test_cookie_session_needs_our_header(client, checking):
    form = {"files": {"file": ("x.csv", CSV)}, "data": {"account_id": str(checking["id"])}}
    # A plain multipart post (what a form on another page can send) is refused...
    r = _strip(client).post("/api/imports", **form)
    assert r.status_code == 403
    # ...as is our header when the browser says the request came from elsewhere.
    for site in ("cross-site", "same-site"):
        r = client.post(
            "/api/imports", headers={"X-Tallied-Client": "web", "Sec-Fetch-Site": site}, **form
        )
        assert r.status_code == 403, site
    r = client.post(
        "/api/imports", headers={"X-Tallied-Client": "web", "Sec-Fetch-Site": "same-origin"}, **form
    )
    assert r.status_code == 200, r.text
    # Reads stay possible (no state change; CORS keeps their responses from other sites).
    assert client.get("/api/accounts").status_code == 200


def test_proxy_identity_headers_sign_nobody_in(client):
    """Tallied has no header-based sign-in: a proxy's identity header is just a header."""
    client.cookies.clear()
    for header in ("Tailscale-User-Login", "Remote-User", "X-Forwarded-User", "X-Forwarded-Email"):
        assert client.get("/api/auth/me", headers={header: "owner@example.org"}).status_code == 401


def test_api_tokens_are_exempt(token_client):
    c = _strip(token_client("read", "write:transactions", "admin"))
    assert c.post("/api/accounts", json={"name": "Via token", "type": "asset"}).status_code == 201
