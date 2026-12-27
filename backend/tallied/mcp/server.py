"""MCP server: lets an AI assistant read your finances and tidy them up.

It talks to a running Tallied over its HTTP API with an API token, so the assistant can do
exactly what the token's scopes allow: give it ``read`` to answer questions, add
``write:annotations`` to let it categorise and tag, ``write:rules`` to let it create rules,
``write:subscriptions`` to confirm or dismiss detected subscriptions. It can never touch bank
credentials, and Tallied itself never initiates payments.

Run: ``tallied mcp --url http://127.0.0.1:8000 --token-file /run/secrets/tallied-token``
(stdio), or with ``--http`` for streamable HTTP on ``--host``/``--port``.
"""

from __future__ import annotations

import argparse
import functools
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import anyio
import anyio.to_thread
import httpx

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server  # type: ignore[no-redef]

from mcp.types import ToolAnnotations

INSTRUCTIONS = """\
Tallied is the user's personal finance ledger (bank accounts, transactions, budgets,
subscriptions). Amounts are decimal strings; negative means money out of the user's accounts
only where stated. Use search_transactions with Tallied's query language, e.g.
`payee:rewe after:2026-01-01 amount>20`, `category:groceries -tag:reviewed`, `is:uncategorized`,
`is:pending`, `type:transfer`. Prefer summaries (overview, spending_by_category, cash_flow)
for questions about totals. When categorising, use existing category names from
list_categories ("Parent / Child"). Changes you make are recorded in the audit log under your
name and never override edits the user made by hand.

Totals are in the user's main currency (`currency` in overview), converted at each day's
exchange rate. `unconverted` lists currencies without a rate: their amounts are missing from that
total, so say so."""

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)


class Api:
    def __init__(self, url: str, token: str):
        self.client = httpx.Client(
            base_url=url.rstrip("/"), timeout=30, headers={"Authorization": f"Bearer {token}"}
        )

    def __call__(self, method: str, path: str, **kwargs: Any) -> Any:
        r = self.client.request(method, path, **kwargs)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail")
            except ValueError:
                detail = r.text
            raise RuntimeError(f"Tallied API {r.status_code}: {detail}")
        return r.json() if r.content else None


def _split_brief(s: dict[str, Any]) -> dict[str, Any]:
    """Compact view of a transaction for the model's context window."""
    own_out = s["source"]["type"] in ("asset", "liability", "cash")
    return {
        "id": s["id"],
        "date": s["date"],
        "amount": (
            "-" if s.get("side") == "source" or (own_out and s["type"] != "transfer") else ""
        )
        + s["amount"],
        "currency": s["currency"],
        # The value its account's balance counts, if that is in another currency.
        **(
            {"counts_as": [{k: a[k] for k in ("account", "amount", "currency")} for a in counts]}
            if (counts := s.get("in_accounts"))
            else {}
        ),
        "type": s["type"],
        "from": s["source"]["name"],
        "to": s["destination"]["name"],
        "description": s["description"][:160],
        "category": (s.get("category") or {}).get("name"),
        "tags": [t["name"] for t in s.get("tags", [])],
        **(
            {"part_of": {"transaction": s["group_id"], "total": s["group_total"]}}
            if s.get("group_parts", 1) > 1
            else {}
        ),
        **({"refund_of": s["refund_of"]["id"]} if s.get("refund_of") else {}),
        **({"linked_to": s["linked"]["id"]} if s.get("linked") else {}),
        **({"refunded": s["refunded"]} if s.get("refunds") else {}),
        **({"pending": True} if s.get("pending") else {}),
        **({"notes": s["notes"][:200]} if s.get("notes") else {}),
    }


class _Threads:
    """Own thread limit: in the web app, tool calls wait for API handlers, which need threads
    from the shared pool themselves; sharing it could leave both waiting for each other."""

    def __init__(self) -> None:
        self.limiter: anyio.CapacityLimiter | None = None

    async def run(self, call: Callable[[], Any]) -> Any:
        if self.limiter is None:  # needs a running event loop
            self.limiter = anyio.CapacityLimiter(10)
        return await anyio.to_thread.run_sync(call, limiter=self.limiter)


def http_app(server: Any) -> Any:
    """The server as an ASGI app at /mcp: no sessions, plain JSON answers. It checks neither
    login nor Host header; the caller does (tallied/mcp/remote.py)."""
    from mcp.server.transport_security import TransportSecuritySettings

    security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    try:
        return server.streamable_http_app(
            stateless_http=True, json_response=True, transport_security=security
        )
    except TypeError:  # mcp 1.x (FastMCP): these live in settings
        server.settings.stateless_http = True
        server.settings.json_response = True
        server.settings.transport_security = security
        return server.streamable_http_app()


def build(api: Api) -> Any:
    server = _Server(name="tallied", instructions=INSTRUCTIONS)
    threads = _Threads()

    def tool(annotations: ToolAnnotations) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Register a tool that runs in a worker thread, as it waits for the API."""

        def register(fn: Callable[..., Any]) -> Callable[..., Any]:
            @functools.wraps(fn)
            async def run(**kwargs: Any) -> Any:
                return await threads.run(functools.partial(fn, **kwargs))

            server.tool(annotations=annotations)(run)
            return fn

        return register

    # --- reading ------------------------------------------------------------------------------

    @tool(annotations=READ)
    def overview() -> dict[str, Any]:
        """Dashboard: balances, net worth, this month's income/spending, budgets, upcoming."""
        return api("GET", "/api/insights/dashboard")

    @tool(annotations=READ)
    def list_accounts() -> list[dict[str, Any]]:
        """The user's own accounts with current balances."""
        accts = api("GET", "/api/accounts", params={"type": ["asset", "liability", "cash"]})
        return [
            {k: a[k] for k in ("id", "name", "type", "role", "balance", "currency", "active")}
            for a in accts
        ]

    @tool(annotations=READ)
    def search_transactions(query: str = "", limit: int = 50, offset: int = 0) -> dict[str, Any]:
        """Search transactions with Tallied's query language (see server instructions).

        Returns the matching total, sums in/out and a page of transactions (newest first)."""
        page = api(
            "GET",
            "/api/transactions",
            params={"q": query, "limit": min(limit, 200), "offset": offset},
        )
        return {
            "total": page["total"],
            "sum_in": page["sum_in"],
            "sum_out": page["sum_out"],
            "currency": page["currency"],
            **({"unconverted": page["unconverted"]} if page["unconverted"] else {}),
            "transactions": [_split_brief(s) for s in page["items"]],
        }

    @tool(annotations=READ)
    def get_transaction(transaction_id: int) -> dict[str, Any]:
        """Full details of one transaction (all splits, references, provenance)."""
        return api("GET", f"/api/transactions/{transaction_id}")

    @tool(annotations=READ)
    def list_categories() -> list[str]:
        """All category names, as "Parent / Child"."""
        cats = api("GET", "/api/categories")
        by_id = {c["id"]: c for c in cats}
        return sorted(
            f"{by_id[c['parent_id']]['name']} / {c['name']}"
            if c["parent_id"] in by_id
            else c["name"]
            for c in cats
        )

    @tool(annotations=READ)
    def spending_by_category(start: str | None = None, end: str | None = None) -> Any:
        """Spending per category between two ISO dates (default: this month)."""
        return api(
            "GET",
            "/api/insights/categories",
            params={k: v for k, v in {"start": start, "end": end}.items() if v},
        )

    @tool(annotations=READ)
    def cash_flow(months: int = 12) -> Any:
        """Income and spending per month for the last `months` months."""
        from datetime import date

        today = date.today()
        y, m = divmod(today.year * 12 + today.month - 1 - (months - 1), 12)
        return api(
            "GET", "/api/insights/cash-flow", params={"start": date(y, m + 1, 1).isoformat()}
        )

    @tool(annotations=READ)
    def top_payees(start: str | None = None, end: str | None = None, limit: int = 15) -> Any:
        """Where the money goes: the biggest payees in a period."""
        return api(
            "GET",
            "/api/insights/payees",
            params={
                k: v for k, v in {"start": start, "end": end, "limit": min(limit, 100)}.items() if v
            },
        )

    @tool(annotations=READ)
    def forecast(days: int = 60) -> Any:
        """Projected balance for the next `days` days, from subscriptions and habits."""
        return api("GET", "/api/insights/forecast", params={"days": max(7, min(days, 365))})

    @tool(annotations=READ)
    def budgets() -> Any:
        """Budgets with how much is spent and left in the current period."""
        return api("GET", "/api/budgets")

    @tool(annotations=READ)
    def subscriptions(status: str | None = None) -> Any:
        """Recurring payments (detected, active, cancelled, dismissed) with monthly cost."""
        return api("GET", "/api/subscriptions", params={"status": status} if status else None)

    @tool(annotations=READ)
    def savings_goals() -> Any:
        """Savings goals: target, saved so far, target date and the monthly amount needed."""
        return api("GET", "/api/piggy-banks")

    @tool(annotations=READ)
    def holdings(account_id: int | None = None) -> Any:
        """Securities in the depot(s): latest snapshot (ISIN, quantity, market value) and
        the depot's value over time. Without account_id: every depot that has holdings."""
        if account_id is not None:
            return api("GET", f"/api/accounts/{account_id}/holdings")
        out = []
        for a in api("GET", "/api/accounts", params={"type": "asset"}):
            if a.get("role") == "depot" or a.get("valued_at"):
                out.append({"name": a["name"], **api("GET", f"/api/accounts/{a['id']}/holdings")})
        return out

    @tool(annotations=READ)
    def notifications(unread_only: bool = True) -> Any:
        """Recent events: budget warnings, new subscriptions, price changes, bank issues."""
        return api("GET", "/api/events", params={"unread": unread_only})

    # --- tidying up (needs write scopes) ------------------------------------------------------

    @tool(annotations=WRITE)
    def categorize(transaction_ids: list[int], category: str) -> dict[str, Any]:
        """Set the category ("Parent / Child", created if new) of one or more transactions.

        Transactions the user categorised by hand are left alone."""
        done, skipped = [], []
        for tid in transaction_ids:
            try:
                api("PATCH", f"/api/transactions/{tid}", json={"category_name": category})
                done.append(tid)
            except RuntimeError as e:
                skipped.append({"id": tid, "reason": str(e)})
        return {"updated": done, "skipped": skipped}

    @tool(annotations=WRITE)
    def tag(
        transaction_ids: list[int], add: list[str] | None = None, remove: list[str] | None = None
    ) -> dict[str, Any]:
        """Add and/or remove tags on transactions."""
        updated = []
        for tid in transaction_ids:
            g = api("GET", f"/api/transactions/{tid}")
            split = next(s for s in g["splits"] if s["id"] == tid)
            tags = {t["name"] for t in split["tags"]}
            tags |= set(add or [])
            tags -= set(remove or [])
            api("PATCH", f"/api/transactions/{tid}", json={"tags": sorted(tags)})
            updated.append(tid)
        return {"updated": updated}

    @tool(annotations=WRITE)
    def add_note(transaction_id: int, note: str) -> dict[str, Any]:
        """Append a note to a transaction."""
        g = api("GET", f"/api/transactions/{transaction_id}")
        split = next(s for s in g["splits"] if s["id"] == transaction_id)
        notes = (split["notes"] + "\n" if split["notes"] else "") + note
        api("PATCH", f"/api/transactions/{transaction_id}", json={"notes": notes})
        return {"ok": True}

    @tool(annotations=WRITE)
    def create_rule(
        name: str,
        triggers: list[dict[str, Any]],
        actions: list[dict[str, Any]],
        apply_to_existing: bool = False,
    ) -> dict[str, Any]:
        """Create an automation rule. First call preview_new_rule and show the user what the
        rule would change.

        triggers: [{"field": "payee"|"description"|"amount"|"counterparty_iban"|"creditor_id"|
        "any_text"|..., "op": "contains"|"equals"|"starts"|"regex"|"gt"|"lt"|..., "value": ...}]
        actions: [{"type": "set_category"|"add_tag"|"set_description"|"set_budget"|
        "transfer_to_account" (value: own account id; needs write:transactions)|...,
        "value": ...}]. All triggers must match."""
        rule = api(
            "POST", "/api/rules", json={"name": name, "triggers": triggers, "actions": actions}
        )
        result: dict[str, Any] = {"rule_id": rule["id"]}
        if apply_to_existing:
            changes = api("POST", f"/api/rules/{rule['id']}/apply", json={"dry_run": False})
            result["changed_transactions"] = len(changes)
        return result

    @tool(annotations=READ)
    def preview_new_rule(
        triggers: list[dict[str, Any]], actions: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """What a rule would change in existing transactions, before creating it. Saves nothing.

        Takes the same triggers and actions as create_rule. Returns how many transactions would
        change and the newest 50 of them, each with its current category and the changes.
        Fields the user edited by hand are left alone and not counted."""
        rule = {"name": "Preview", "triggers": triggers, "actions": actions}
        changes = api("POST", "/api/rules/preview", json={"rule": rule})
        return {"would_change": len(changes), "newest": changes[:50]}

    @tool(annotations=READ)
    def preview_rule(rule_id: int) -> Any:
        """What an existing rule would change if applied to all transactions now."""
        return api("POST", f"/api/rules/{rule_id}/apply", json={"dry_run": True})

    @tool(annotations=WRITE)
    def set_subscription_status(subscription_id: int, status: str) -> Any:
        """Confirm ("active"), dismiss ("dismissed") or mark cancelled a subscription."""
        return api("PATCH", f"/api/subscriptions/{subscription_id}", json={"status": status})

    return server


def _token(args: argparse.Namespace) -> str:
    token = os.environ.get("TALLIED_TOKEN")
    if args.token_file:
        token = Path(args.token_file).read_text().strip()
    if not token:
        raise SystemExit(
            "set TALLIED_TOKEN or --token-file (create one with `tallied create-token`)"
        )
    return token


def main(args: argparse.Namespace) -> None:
    server = build(Api(args.url, _token(args)))
    if args.http:
        try:
            server.run("streamable-http", host=args.host, port=args.port)
        except TypeError:  # mcp 1.x (FastMCP): host and port live in settings
            server.settings.host = args.host  # type: ignore[attr-defined]
            server.settings.port = args.port  # type: ignore[attr-defined]
            server.run("streamable-http")
    else:
        server.run("stdio")
