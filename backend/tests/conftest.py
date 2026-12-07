"""Test fixtures. Tests run against a real PostgreSQL database (TALLIED_TEST_DATABASE_URL).

All data in these tests is synthetic; IBANs use the official example/test ranges.
"""

from __future__ import annotations

import os

import pytest

TEST_DB = os.environ.get(
    "TALLIED_TEST_DATABASE_URL",
    "postgresql+psycopg://postgres@/tallied_test?host=/var/tmp/tallied-pg&port=5433",
)
os.environ["TALLIED_DATABASE_URL"] = TEST_DB
os.environ["TALLIED_COOKIE_SECURE"] = "false"
os.environ.setdefault("TALLIED_SECRET_KEY", "dGVzdC1rZXktdGVzdC1rZXktdGVzdC1rZXktdGVzdCE=")
os.environ.pop("TALLIED_FINTS_PRODUCT_ID", None)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from tallied.config import get_settings  # noqa: E402
from tallied.db import (  # noqa: E402
    Base,
    get_engine,
    get_sessionmaker,
    models,  # noqa: F401
)

PASSWORD = "correct horse battery"


@pytest.fixture(scope="session", autouse=True)
def _schema():
    get_settings.cache_clear()
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def _clean():
    from tallied.api import routes_auth

    routes_auth._limiter._fails.clear()
    yield
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
def db():
    with get_sessionmaker()() as session:
        yield session


@pytest.fixture
def anon():
    from tallied.api.app import create_app

    with TestClient(create_app(), headers={"X-Tallied-Client": "test"}) as c:
        yield c


@pytest.fixture
def client(anon):
    r = anon.post(
        "/api/auth/signup",
        json={"email": "owner@example.org", "password": PASSWORD, "name": "Test Owner"},
    )
    assert r.status_code == 201, r.text
    return anon


@pytest.fixture
def token_client(client):
    """Factory: a client authenticated with a fresh API token with the given scopes."""
    from tallied.api.app import create_app

    clients = []

    def make(*scopes: str) -> TestClient:
        r = client.post(
            "/api/auth/tokens", json={"name": f"t{len(clients)}", "scopes": list(scopes)}
        )
        assert r.status_code == 201, r.text
        c = TestClient(create_app(), headers={"Authorization": f"Bearer {r.json()['token']}"})
        clients.append(c)
        return c

    yield make
    for c in clients:
        c.close()


@pytest.fixture
def checking(client):
    r = client.post(
        "/api/accounts",
        json={
            "name": "Checking",
            "role": "checking",
            "iban": "DE89 3704 0044 0532 0130 00",
            "opening_balance": "1000.00",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def savings(client):
    r = client.post(
        "/api/accounts",
        json={"name": "Savings", "role": "savings", "iban": "DE02120300000000202051"},
    )
    assert r.status_code == 201, r.text
    return r.json()
