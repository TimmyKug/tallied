"""The MCP tools, wired to the real API through the test client."""

import asyncio

import pytest

pytest.importorskip("mcp")

from tallied.mcp import server as mcp_server


class _TestApi(mcp_server.Api):
    def __init__(self, client):
        self.client = client


def _call(server, name, /, **args):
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


def _data(result):
    """A tool's structured answer, whatever the SDK version wraps it in."""
    if isinstance(result, tuple):  # mcp 1.x
        return result[1]
    return result.structured_content


def test_preview_new_rule_saves_nothing(client, token_client, checking):
    def spend(day, payee, **extra):
        r = client.post(
            "/api/transactions",
            json={
                "splits": [
                    {
                        "date": f"2026-03-0{day}",
                        "amount": "9.00",
                        "source_id": checking["id"],
                        "destination_name": payee,
                    }
                ]
            },
        )
        tid = r.json()["splits"][0]["id"]
        if extra:
            assert client.patch(f"/api/transactions/{tid}", json=extra).status_code == 200
        return tid

    new = spend(1, "Kiosk North")
    spend(2, "Kiosk South", category_name="Food / Snacks")  # by hand: locked
    spend(3, "Bakery")
    before = client.get("/api/categories").json()

    server = mcp_server.build(_TestApi(token_client("read", "write:rules")))
    rule = {
        "triggers": [{"field": "payee", "op": "contains", "value": "kiosk"}],
        "actions": [{"type": "set_category", "value": "Shopping / Kiosks"}],
    }
    out = _data(_call(server, "preview_new_rule", **rule))
    assert out["would_change"] == 1
    assert out["newest"][0]["transaction_id"] == new
    assert out["newest"][0]["category"] is None
    assert out["newest"][0]["changes"] == {"category": "Shopping / Kiosks"}
    assert client.get("/api/rules").json() == []
    assert client.get("/api/categories").json() == before
    assert client.get(f"/api/transactions/{new}").json()["splits"][0]["category"] is None

    # The preview says what creating and applying it then does; after that nothing is left.
    done = _data(_call(server, "create_rule", name="Kiosks", apply_to_existing=True, **rule))
    assert done["changed_transactions"] == 1
    assert _data(_call(server, "preview_new_rule", **rule))["would_change"] == 0


def test_preview_has_the_same_limits_as_creating(client, token_client, checking):
    rule = {
        "name": "x",
        "triggers": [{"field": "payee", "op": "contains", "value": "a"}],
        "actions": [{"type": "transfer_to_account", "value": str(checking["id"])}],
    }
    r = token_client("read").post("/api/rules/preview", json={"rule": rule})
    assert r.status_code == 403
    r = token_client("read", "write:rules").post("/api/rules/preview", json={"rule": rule})
    assert r.status_code == 403
    rule["actions"] = [{"type": "nope", "value": "x"}]
    assert client.post("/api/rules/preview", json={"rule": rule}).status_code == 422
