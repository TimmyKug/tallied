"""The MCP tools, wired to the real API through the test client."""

import asyncio

import pytest

pytest.importorskip("mcp")

from tallied.mcp import server as mcp_server


class _TestApi(mcp_server.Api):
    def __init__(self, client):
        self.client = client


def _call(server, name, **args):
    result = asyncio.run(server.call_tool(name, args))
    return result


def test_tools_listed_and_callable(client, token_client, checking):
    client.post(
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
    )
    api = _TestApi(token_client("read", "write:annotations"))
    server = mcp_server.build(api)
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert {
        "overview",
        "search_transactions",
        "categorize",
        "create_rule",
        "savings_goals",
        "holdings",
    } <= names
    _call(server, "holdings")

    found = api("GET", "/api/transactions", params={"q": "payee:grocer"})
    tid = found["items"][0]["id"]
    _call(server, "categorize", transaction_ids=[tid], category="Food / Groceries")
    _call(server, "tag", transaction_ids=[tid], add=["weekly"])
    s = client.get(f"/api/transactions/{tid}").json()["splits"][0]
    assert s["category"]["name"] == "Groceries"
    assert [t["name"] for t in s["tags"]] == ["weekly"]
    # A token can't override the user's own edit.
    client.patch(f"/api/transactions/{tid}", json={"category_name": "Shopping"})
    _call(server, "categorize", transaction_ids=[tid], category="Food / Groceries")
    assert (
        client.get(f"/api/transactions/{tid}").json()["splits"][0]["category"]["name"] == "Shopping"
    )


def test_read_only_token_cannot_create_rules(token_client):
    api = _TestApi(token_client("read"))
    with pytest.raises(RuntimeError, match="403"):
        api(
            "POST",
            "/api/rules",
            json={
                "name": "x",
                "triggers": [{"field": "payee", "op": "contains", "value": "a"}],
                "actions": [{"type": "add_tag", "value": "b"}],
            },
        )
