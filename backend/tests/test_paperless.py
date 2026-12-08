"""Paperless link: search terms, date ranking, and who may search."""

from __future__ import annotations

import pytest

from tallied.config import get_settings
from tallied.integrations import paperless


@pytest.mark.parametrize(
    "payee,query",
    [
        ("REWE Markt GmbH", "REWE Markt"),
        ("Stadtwerke Musterstadt AG", "Stadtwerke Musterstadt"),
        ("DB Vertrieb GmbH", "Vertrieb"),
        ("PayPal (Europe) S.a r.l. et Cie", "PayPal Europe"),
        ("12345", ""),
    ],
)
def test_query_for(payee, query):
    assert paperless.query_for(payee) == query


@pytest.fixture
def paperless_on(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "paperless_url", "http://paperless.internal:8000")
    monkeypatch.setattr(s, "paperless_public_url", "https://docs.example.org")
    monkeypatch.setattr(s, "paperless_token", "secret")
    calls = []

    def fake_get(path, params):
        calls.append((path, params))
        return {
            "results": [
                {"id": 7, "title": "Rechnung November", "created_date": "2026-11-02"},
                {"id": 9, "title": "Kontoauszug", "created_date": "2026-11-29"},
            ]
        }

    monkeypatch.setattr(paperless, "_get", fake_get)
    return calls


def test_documents_for_a_transaction(client, checking, paperless_on, token_client):
    assert client.get("/api/meta").json()["paperless_enabled"] is True
    r = client.post(
        "/api/transactions",
        json={"splits": [{"date": "2026-11-27", "amount": "62.00", "source_id": checking["id"],
                          "destination_name": "Stadtwerke Musterstadt GmbH"}]},
    )  # fmt: skip
    tid = r.json()["splits"][0]["id"]
    body = client.get(f"/api/transactions/{tid}/documents").json()
    assert body["query"] == "Stadtwerke Musterstadt"
    # Nearest to the booking date first; links use the public address.
    assert [d["id"] for d in body["documents"]] == [9, 7]
    assert body["documents"][0]["url"] == "https://docs.example.org/documents/9/details"
    path, params = paperless_on[-1]
    assert path == "/api/documents/"
    assert params["created__date__gte"] == "2026-09-28"
    assert params["created__date__lte"] == "2026-12-07"
    assert client.get(f"/api/transactions/{tid}/documents?q=Strom").json()["query"] == "Strom"
    # Assistants with scoped tokens can't search Paperless through Tallied.
    assert token_client("read").get(f"/api/transactions/{tid}/documents").status_code == 403


def test_documents_off_without_config(client, checking):
    assert client.get("/api/meta").json()["paperless_enabled"] is False
    assert client.get("/api/transactions/1/documents").status_code == 404
