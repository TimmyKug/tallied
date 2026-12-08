"""Depot holdings: ISIN check, manual snapshots, and market value in balances and net worth."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from tallied.domain.holdings import valid_isin


@pytest.mark.parametrize(
    "isin,ok",
    [
        ("IE00B4L5Y983", True),
        ("US0378331005", True),
        ("DE0001102580", True),
        ("US0378331006", False),
        ("XX", False),
        ("1E00B4L5Y983", False),
    ],
)
def test_valid_isin(isin, ok):
    assert valid_isin(isin) is ok


def _depot(client):
    r = client.post(
        "/api/accounts",
        json={"name": "Depot", "type": "asset", "role": "depot", "opening_balance": "1000"},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_manual_holdings_value_the_depot(client):
    depot = _depot(client)
    before = Decimal(client.get("/api/insights/dashboard").json()["net_worth"])
    assert Decimal(client.get(f"/api/accounts/{depot['id']}").json()["balance"]) == 1000
    old = (date.today() - timedelta(days=40)).isoformat()
    r = client.put(
        f"/api/accounts/{depot['id']}/holdings",
        json={
            "valuation_date": old,
            "positions": [{"name": "World ETF", "isin": "IE00B4L5Y983", "quantity": "10",
                           "market_value": "900"}],
        },
    )  # fmt: skip
    assert r.status_code == 200, r.text
    r = client.put(
        f"/api/accounts/{depot['id']}/holdings",
        json={
            "positions": [
                {"name": "World ETF", "isin": "ie00b4l5y983", "quantity": "10",
                 "market_value": "1100.50"},
                {"name": "Gold", "quantity": "2", "market_value": "150"},
            ]
        },
    )  # fmt: skip
    body = r.json()
    assert Decimal(body["total"]) == Decimal("1250.50")
    assert body["positions"][0]["isin"] == "IE00B4L5Y983"
    assert [p["value"] for p in body["history"]] == ["900.0000", "1250.5000"]
    acct = client.get(f"/api/accounts/{depot['id']}").json()
    assert Decimal(acct["balance"]) == Decimal("1250.50")
    assert acct["valued_at"] == date.today().isoformat()
    after = Decimal(client.get("/api/insights/dashboard").json()["net_worth"])
    assert after - before == Decimal("250.50")
    # Net worth history uses the snapshot valid at each month end.
    points = client.get("/api/insights/net-worth?months=3").json()
    assert Decimal(points[-1]["net_worth"]) == after


def test_holdings_validation(client, token_client):
    depot = _depot(client)
    url = f"/api/accounts/{depot['id']}/holdings"
    bad_isin = {"positions": [{"isin": "US0378331006", "quantity": 1, "market_value": 1}]}
    assert client.put(url, json=bad_isin).status_code == 422
    twice = {"positions": [{"name": "A", "quantity": 1, "market_value": 1}] * 2}
    assert client.put(url, json=twice).status_code == 422
    future = (date.today() + timedelta(days=1)).isoformat()
    assert client.put(url, json={"valuation_date": future, "positions": []}).status_code == 422
    assert token_client("read").put(url, json={"positions": []}).status_code == 403
    assert token_client("read").get(url).json()["positions"] == []
