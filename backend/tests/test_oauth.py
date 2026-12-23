"""Login for the MCP server: approval, codes, tokens, and what must be refused."""

import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select, update

pytest.importorskip("mcp")

from tallied.config import Settings, get_settings
from tallied.db.models import AuditLog, OAuthCode, OAuthGrant, OAuthToken
from tallied.oauth import clients

PUBLIC = "https://mcp.example.org"
CLIENT = "https://assistant.example/client.json"
BACK = "https://assistant.example/callback"
VERIFIER = "v" * 50
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().strip("=")
DOC = {
    "client_id": CLIENT,
    "client_name": "Test Assistant",
    "redirect_uris": [BACK, "http://localhost/callback"],
    "token_endpoint_auth_method": "none",
}
OTHER_PASSWORD = "another long password"


@pytest.fixture(autouse=True)
def _public(monkeypatch):
    monkeypatch.setenv("TALLIED_MCP_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TALLIED_BASE_URL", "https://money.example.org")
    get_settings.cache_clear()
    clients._cache.clear()
    monkeypatch.setattr(clients, "_resolve", lambda host: "192.0.2.1")
    monkeypatch.setattr(clients, "_download", lambda *a: json.dumps(DOC).encode())
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


def params(**over):
    return {
        "client_id": CLIENT,
        "redirect_uri": BACK,
        "response_type": "code",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "state": "s1",
        "resource": f"{PUBLIC}/mcp",
        **over,
    }


def approve(client, scopes=("read",), **over) -> str:
    body = {**params(**over), "decision": "allow", "scopes": list(scopes)}
    r = client.post("/api/oauth/authorize", json=body)
    assert r.status_code == 200, r.text
    answer = parse_qs(urlsplit(r.json()["redirect"]).query)
    assert answer["state"] == ["s1"] and answer["iss"] == [PUBLIC]
    return answer["code"][0]


def token(client, **form):
    return client.post("/api/oauth/token", data={"client_id": CLIENT, **form})


def exchange(client, value, **over):
    form = {
        "grant_type": "authorization_code",
        "code": value,
        "redirect_uri": BACK,
        "code_verifier": VERIFIER,
        **over,
    }
    return token(client, **form)


def refresh(client, value, **over):
    return token(client, grant_type="refresh_token", refresh_token=value, **over)


def connect(client, *scopes) -> dict:
    r = exchange(client, approve(client, scopes or ("read",)))
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    return r.json()


def rpc(client, access, method="tools/list", **prm):
    return client.post(
        "/mcp",
        headers={
            "Accept": "application/json, text/event-stream",
            **({"Authorization": f"Bearer {access}"} if access else {}),
        },
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": prm},
    )


def tool(client, access, name, **args) -> dict:
    r = rpc(client, access, "tools/call", name=name, arguments=args)
    assert r.status_code == 200, r.text
    return r.json()["result"]


# --- discovery ------------------------------------------------------------------------------


def test_discovery(client):
    r = rpc(client, None)
    assert r.status_code == 401
    where = r.headers["www-authenticate"].split('resource_metadata="')[1].split('"')[0]
    assert where == f"{PUBLIC}/.well-known/oauth-protected-resource/mcp"
    resource = client.get(urlsplit(where).path).json()
    assert resource["resource"] == f"{PUBLIC}/mcp"
    assert resource["authorization_servers"] == [PUBLIC]
    server = client.get("/.well-known/oauth-authorization-server").json()
    assert server["issuer"] == PUBLIC
    assert server["authorization_endpoint"] == "https://money.example.org/oauth/authorize"
    assert server["token_endpoint"] == f"{PUBLIC}/api/oauth/token"
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert not {"admin", "as:owner", "write:transactions"} & set(server["scopes_supported"])
    assert client.get("/.well-known/openid-configuration").status_code == 404


def test_off_by_default(monkeypatch):
    from tallied.api.app import create_app

    monkeypatch.setenv("TALLIED_MCP_PUBLIC_URL", "")
    get_settings.cache_clear()
    with TestClient(create_app()) as c:
        assert c.get("/.well-known/oauth-authorization-server").status_code == 404
        assert c.get("/.well-known/oauth-protected-resource/mcp").status_code == 404
        assert c.post("/api/oauth/token", data={}).status_code == 404
        assert c.post("/mcp", json={}).status_code in (404, 405)


@pytest.mark.parametrize(
    "public,base",
    [
        ("http://mcp.example.org", "https://money.example.org"),
        ("https://mcp.example.org/tallied", "https://money.example.org"),
        ("mcp.example.org", "https://money.example.org"),
        ("https://mcp.example.org", "http://money.example.org"),
    ],
)
def test_bad_addresses_stop_the_start(public, base):
    with pytest.raises(ValidationError):
        Settings(mcp_public_url=public, base_url=base)


def test_public_host_serves_only_what_assistants_need(client):
    for headers in ({"Host": "mcp.example.org"}, {"X-Forwarded-Host": "MCP.example.org"}):
        for path in ("/", "/oauth/authorize", "/api/auth/me", "/api/health", "/api/docs"):
            assert client.get(path, headers=headers).status_code == 404, path
        assert client.post("/api/auth/login", headers=headers, json={}).status_code == 404
        assert (
            client.get("/.well-known/oauth-authorization-server", headers=headers).status_code
            == 200
        )
    assert client.get("/api/auth/me").status_code == 200


# --- approval -------------------------------------------------------------------------------


def test_approval_page_info(client):
    info = client.get("/api/oauth/authorize", params=params()).json()
    assert info["client_name"] == "Test Assistant"
    assert info["client_host"] == info["redirect_host"] == "assistant.example"
    assert info["local"] is False
    assert next(iter(info["scopes"])) == "read"
    # Only what was asked for (and can be given) is offered.
    asked = params(scope="write:rules admin offline_access")
    info = client.get("/api/oauth/authorize", params=asked).json()
    assert list(info["scopes"]) == ["read", "write:rules"]
    # Any port on the user's own computer, with a warning.
    local = params(redirect_uri="http://localhost:41234/callback")
    assert client.get("/api/oauth/authorize", params=local).json()["local"] is True


@pytest.mark.parametrize(
    "over",
    [
        {"redirect_uri": "https://evil.example/callback"},
        {"redirect_uri": BACK + "/"},
        {"redirect_uri": BACK + "?x=1"},
        {"redirect_uri": "https://assistant.example:8443/callback"},
        {"redirect_uri": "http://localhost:41234/other"},
        {"redirect_uri": "http://localhost.evil.example/callback"},
        {"redirect_uri": "javascript:alert(1)"},
        {"response_type": "token"},
        {"code_challenge": ""},
        {"code_challenge_method": "plain"},
        {"resource": "https://other.example/mcp"},
        {"scope": "admin"},
        {"client_id": "https://assistant.example/other.json"},
    ],
)
def test_bad_requests_are_not_approved(client, over):
    assert client.get("/api/oauth/authorize", params=params(**over)).status_code == 400
    body = {**params(**over), "decision": "allow", "scopes": ["read"]}
    assert client.post("/api/oauth/authorize", json=body).status_code == 400


def test_only_the_person_at_the_browser_approves(client, token_client):
    body = {**params(), "decision": "allow", "scopes": ["read"]}
    admin = token_client("admin")
    assert admin.get("/api/oauth/authorize", params=params()).status_code == 403
    assert admin.post("/api/oauth/authorize", json=body).status_code == 403
    # Another site can't make the browser do it.
    header = {"X-Tallied-Client": ""}
    assert client.post("/api/oauth/authorize", json=body, headers=header).status_code == 403
    client.cookies.clear()
    assert client.post("/api/oauth/authorize", json=body).status_code == 401


def test_strangers_cannot_make_the_server_fetch(anon, monkeypatch):
    monkeypatch.setattr(clients, "_download", lambda *a: pytest.fail("fetched"))
    assert anon.get("/api/oauth/authorize", params=params()).status_code == 401


def test_too_powerful_permissions_are_refused(client):
    for scope in ("admin", "as:owner", "write:transactions", "nonsense"):
        body = {**params(), "decision": "allow", "scopes": ["read", scope]}
        assert client.post("/api/oauth/authorize", json=body).status_code == 400, scope


def test_deny(client, db):
    r = client.post("/api/oauth/authorize", json={**params(), "decision": "deny"})
    answer = parse_qs(urlsplit(r.json()["redirect"]).query)
    assert answer == {"error": ["access_denied"], "state": ["s1"], "iss": [PUBLIC]}
    assert db.scalar(select(OAuthCode)) is None


# --- codes and tokens -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "over",
    [
        {"code_verifier": "w" * 50},
        {"code_verifier": ""},
        {"redirect_uri": "http://localhost/callback"},
        {"client_id": "https://evil.example/client.json"},
        {"code": "toc_wrong"},
    ],
)
def test_code_needs_the_right_owner(client, over):
    r = exchange(client, approve(client), **over)
    assert (r.status_code, r.json()["error"]) == (400, "invalid_grant")


def test_code_expires(client, db):
    code = approve(client)
    db.execute(update(OAuthCode).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    db.commit()
    assert exchange(client, code).status_code == 400


def test_code_used_twice_ends_the_connection(client):
    code = approve(client)
    access = exchange(client, code).json()["access_token"]
    assert rpc(client, access).status_code == 200
    assert exchange(client, code).json()["error"] == "invalid_grant"
    assert rpc(client, access).status_code == 401


def test_refresh_replaces_the_token(client):
    first = connect(client)
    second = refresh(client, first["refresh_token"]).json()
    assert rpc(client, second["access_token"]).status_code == 200
    assert second["refresh_token"] != first["refresh_token"]
    # Repeating it at once (a lost response) is fine.
    assert refresh(client, first["refresh_token"]).status_code == 200
    wrong = refresh(client, second["refresh_token"], client_id="https://evil.example/c.json")
    assert wrong.status_code == 400


def test_old_refresh_token_ends_the_connection(client, db):
    first = connect(client)
    second = refresh(client, first["refresh_token"]).json()
    db.execute(
        update(OAuthToken)
        .where(OAuthToken.replaced_at.is_not(None))
        .values(replaced_at=datetime.now(UTC) - timedelta(minutes=5))
    )
    db.commit()
    assert refresh(client, first["refresh_token"]).json()["error"] == "invalid_grant"
    assert refresh(client, second["refresh_token"]).status_code == 400
    assert rpc(client, second["access_token"]).status_code == 401
    assert client.get("/api/oauth/assistants").json()["connected"] == []


def test_tokens_expire(client, db):
    t = connect(client)
    db.execute(update(OAuthToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    db.commit()
    assert rpc(client, t["access_token"]).status_code == 401
    assert refresh(client, t["refresh_token"]).status_code == 400


def test_token_endpoint_takes_only_small_forms(client):
    def post(**kw):
        return client.post("/api/oauth/token", **kw)

    assert post(json={"grant_type": "refresh_token"}).json()["error"] == "invalid_request"
    assert post(data={"x": "y" * 20_000}).json()["error"] == "invalid_request"
    twice = post(
        content="grant_type=refresh_token&grant_type=x",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert twice.json()["error"] == "invalid_request"
    assert token(client, grant_type="password").json()["error"] == "unsupported_grant_type"
    bad = refresh(client, "x", resource="https://other.example/mcp")
    assert bad.json()["error"] == "invalid_target"


def test_tokens_work_in_one_place_only(client, token_client):
    t = connect(client)
    for value in (t["access_token"], t["refresh_token"]):
        r = client.get("/api/accounts", headers={"Authorization": f"Bearer {value}"})
        assert r.status_code == 401
    assert rpc(client, t["refresh_token"]).status_code == 401
    api_token = token_client("admin").headers["Authorization"].removeprefix("Bearer ")
    assert rpc(client, api_token).status_code == 401
    assert rpc(client, None).status_code == 401  # the session cookie doesn't count


def test_token_is_bound_to_the_address(client, db):
    t = connect(client)
    db.execute(update(OAuthGrant).values(resource="https://old.example.org/mcp"))
    db.commit()
    assert rpc(client, t["access_token"]).status_code == 401
    assert refresh(client, t["refresh_token"]).status_code == 400


# --- using it -------------------------------------------------------------------------------


def test_tools_act_as_the_user_within_the_permissions(client, checking, db):
    tx = client.post(
        "/api/transactions",
        json={
            "splits": [
                {
                    "date": "2026-03-02",
                    "amount": "42.10",
                    "source_id": checking["id"],
                    "destination_name": "Corner Grocer",
                }
            ]
        },
    ).json()
    reader = connect(client)["access_token"]
    assert len(rpc(client, reader).json()["result"]["tools"]) > 10
    found = tool(client, reader, "search_transactions", query="payee:grocer")
    assert "Corner Grocer" in json.dumps(found)
    note = {"transaction_id": tx["id"], "note": "weekly shop"}
    assert tool(client, reader, "add_note", **note)["isError"] is True

    writer = connect(client, "read", "write:annotations")["access_token"]
    assert not tool(client, writer, "add_note", **note).get("isError")
    assert client.get(f"/api/transactions/{tx['id']}").json()["splits"][0]["notes"] == "weekly shop"
    assert "token:Test Assistant" in set(db.scalars(select(AuditLog.actor)))
    assert client.get("/mcp", headers={"Authorization": f"Bearer {reader}"}).status_code == 405


def test_users_see_only_their_own(client, checking):
    mine = connect(client)["access_token"]
    r = client.post(
        "/api/users", json={"username": "other", "password": OTHER_PASSWORD, "is_admin": False}
    )
    assert r.status_code == 201, r.text
    client.cookies.clear()
    client.post("/api/auth/login", json={"username": "other", "password": OTHER_PASSWORD})
    theirs = connect(client)["access_token"]
    assert "Checking" in json.dumps(tool(client, mine, "list_accounts"))
    assert "Checking" not in json.dumps(tool(client, theirs, "list_accounts"))
    # Nor can they disconnect somebody else's assistant.
    assert client.delete("/api/oauth/assistants/1").status_code == 404


def test_list_and_disconnect(client, db):
    t = connect(client, "read", "write:rules")
    rpc(client, t["access_token"])
    out = client.get("/api/oauth/assistants").json()
    assert out["url"] == f"{PUBLIC}/mcp"
    [a] = out["connected"]
    assert (a["name"], a["host"]) == ("Test Assistant", "assistant.example")
    assert a["scopes"] == ["read", "write:rules"] and a["last_used_at"]
    assert client.delete(f"/api/oauth/assistants/{a['id']}").status_code == 204
    assert rpc(client, t["access_token"]).status_code == 401
    assert refresh(client, t["refresh_token"]).status_code == 400
    log = db.scalars(select(AuditLog.action).where(AuditLog.object_type == "assistant")).all()
    assert sorted(log) == ["create", "delete"]


def test_new_password_ends_other_sessions_and_assistants(client):
    from tests.conftest import PASSWORD

    t = connect(client)
    pending = approve(client)
    here = client.cookies.get("tallied_session")
    client.cookies.clear()
    client.post("/api/auth/login", json={"username": "owner@example.org", "password": PASSWORD})
    elsewhere = client.cookies.get("tallied_session")
    client.cookies.clear()
    client.cookies.set("tallied_session", here)
    r = client.post(
        "/api/auth/password", json={"current_password": PASSWORD, "new_password": OTHER_PASSWORD}
    )
    assert r.status_code == 204, r.text
    assert client.get("/api/auth/me").status_code == 200
    assert rpc(client, t["access_token"]).status_code == 401
    assert exchange(client, pending).status_code == 400
    client.cookies.clear()
    client.cookies.set("tallied_session", elsewhere)
    assert client.get("/api/auth/me").status_code == 401


# --- the assistant's description ------------------------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "fe80::1",
        "fd00::1",
        "::ffff:10.0.0.1",
        "64:ff9b::a00:1",
        "2002:a00:1::1",
    ],
)
def test_private_addresses_are_not_fetched(address):
    assert not clients.is_public(address)


def test_public_addresses():
    assert clients.is_public("93.184.215.14") and clients.is_public("2606:4700::1111")


@pytest.mark.parametrize(
    "client_id",
    [
        "http://assistant.example/c.json",
        "https://assistant.example",
        "https://assistant.example/",
        "https://assistant.example:8443/c.json",
        "https://user@assistant.example/c.json",
        "https://assistant.example/a/../c.json",
        "https://assistant.example/c.json#x",
        "https://[bad/c.json",
        "some-id",
        "",
    ],
)
def test_bad_client_ids(client_id):
    with pytest.raises(clients.ClientError):
        clients.fetch(client_id)


@pytest.mark.parametrize(
    "over",
    [
        {"client_id": "https://assistant.example/else.json"},
        {"redirect_uris": []},
        {"redirect_uris": ["http://assistant.example/callback"]},
        {"redirect_uris": ["javascript:alert(1)"]},
        {"redirect_uris": "https://assistant.example/callback"},
        {"token_endpoint_auth_method": "private_key_jwt"},
    ],
)
def test_bad_descriptions(over):
    with pytest.raises(clients.ClientError):
        clients.parse(CLIENT, json.dumps({**DOC, **over}).encode())


def test_names_are_cleaned():
    doc = {**DOC, "client_name": "Good\u202e\n  Bot" + "x" * 200}
    name = clients.parse(CLIENT, json.dumps(doc).encode()).name
    assert name.startswith("Good Bot") and len(name) == 60
    assert clients.parse(CLIENT, json.dumps({**DOC, "client_name": 5}).encode()).name == (
        "assistant.example"
    )


@pytest.mark.parametrize(
    "path,uris,back",
    [
        (
            "mcp-oauth-client-metadata",
            ["https://claude.ai/api/mcp/auth_callback"],
            "https://claude.ai/api/mcp/auth_callback",
        ),
        (
            "claude-code-client-metadata",
            ["http://localhost/callback", "http://127.0.0.1/callback"],
            "http://localhost:3118/callback",
        ),
    ],
)
def test_claude_is_accepted(path, uris, back):
    """As Claude's published descriptions looked in December 2026."""
    client_id = f"https://claude.ai/oauth/{path}"
    doc = {
        "client_id": client_id,
        "client_name": "Claude",
        "client_uri": "https://claude.ai",
        "redirect_uris": uris,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }
    client = clients.parse(client_id, json.dumps(doc).encode())
    assert clients.redirect_allowed(client, back)
