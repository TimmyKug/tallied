"""Settings → Users (admins)."""

from tests.conftest import PASSWORD


def test_admin_manages_users(client):
    from fastapi.testclient import TestClient

    from tallied.api.app import create_app

    anon = TestClient(create_app(), headers={"X-Tallied-Client": "test"})
    me = client.get("/api/auth/me").json()
    assert me["is_admin"]
    r = client.post("/api/users", json={"username": "Sam", "password": PASSWORD, "name": "R"})
    assert r.status_code == 201, r.text
    sam = r.json()
    assert sam["username"] == "sam" and sam["has_password"] and not sam["is_admin"]
    assert (
        client.post("/api/users", json={"username": "sam", "password": PASSWORD}).status_code
        == 409
    )
    assert (
        client.post("/api/users", json={"username": "a b", "password": PASSWORD}).status_code == 422
    )
    assert len(client.get("/api/users").json()) == 2

    # Sam can sign in, but isn't an admin.
    assert (
        anon.post("/api/auth/login", json={"username": "sam", "password": PASSWORD}).status_code
        == 200
    )
    assert anon.get("/api/users").status_code == 403

    r = client.patch(f"/api/users/{sam['id']}", json={"username": "sam2", "is_admin": True})
    assert r.status_code == 200 and r.json()["is_admin"], r.text
    # A new password signs her out.
    r = client.patch(f"/api/users/{sam['id']}", json={"password": "another-password-1"})
    assert r.status_code == 200
    assert anon.get("/api/auth/me").status_code == 401

    assert client.delete(f"/api/users/{me['id']}").status_code == 409  # not yourself
    assert client.delete(f"/api/users/{sam['id']}").status_code == 204
    assert len(client.get("/api/users").json()) == 1


def test_last_admin_stays(client):
    me = client.get("/api/auth/me").json()
    r = client.patch(f"/api/users/{me['id']}", json={"is_admin": False})
    assert r.status_code == 409


def test_tokens_cannot_manage_users(token_client):
    assert token_client("read").get("/api/users").status_code == 403
