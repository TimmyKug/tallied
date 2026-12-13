"""Trade Republic: the read-only guard, the login and sync flow against a fake client, and how
timeline events become bookings. All data is synthetic."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import requests
from sqlalchemy import select

from tallied.importers.traderepublic import guard
from tallied.importers.traderepublic import sync as trsync

DATA = Path(__file__).parent / "data"
EVENTS = json.loads((DATA / "traderepublic_events.json").read_text())
PHONE = "+4915100000000"


# --- guard ----------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", guard.FORBIDDEN_EXAMPLES)
def test_guard_refuses_trading_and_payouts(kind):
    with pytest.raises(guard.ForbiddenRequestError):
        guard.check_subscription({"type": kind})


def test_guard_allows_the_reads():
    for kind in guard.ALLOWED_SUBSCRIPTIONS:
        guard.check_subscription({"type": kind})
    guard.check_http("POST", "https://api.traderepublic.com/api/v2/auth/web/login")
    guard.check_http("GET", "https://api.traderepublic.com/api/v1/auth/web/session")
    for method, url in [
        ("POST", "https://api.traderepublic.com/api/v1/payout"),
        ("GET", "https://api.traderepublic.com/api/v2/auth/account?x=1"),
        ("POST", "https://api.traderepublic.com/api/v2/auth/account"),
        ("GET", "https://evil.example.org/api/v1/auth/web/session"),
        ("GET", "http://api.traderepublic.com/api/v1/auth/web/session"),
    ]:
        with pytest.raises(guard.ForbiddenRequestError):
            guard.check_http(method, url)


def test_the_real_client_cannot_trade_or_pay_out():
    api = guard.make_api(PHONE, "1234")
    # Orders and savings plans are websocket subscriptions: refused before connecting.
    with pytest.raises(guard.ForbiddenRequestError):
        asyncio.run(api.market_order("IE00B4L5Y983", "LSX", "buy", 1, "gfd", False))
    with pytest.raises(guard.ForbiddenRequestError):
        asyncio.run(api.cancel_savings_plan("plan-1"))
    # pytr sends these around the session; Tallied's client has them switched off.
    with pytest.raises(guard.ForbiddenRequestError):
        api.payout(100)
    with pytest.raises(guard.ForbiddenRequestError):
        api.confirm_payout("p", "1234")
    # Any other HTTP request on the session is refused too.
    with pytest.raises(guard.ForbiddenRequestError):
        api._websession.post("https://api.traderepublic.com/api/v1/payout", data={"amount": 1})
    assert api.subscriptions == {} and api._ws is None


def test_clients_do_not_share_state():
    a, b = guard.make_api(PHONE, "1234"), guard.make_api(PHONE, "1234")
    a.subscriptions["1"] = {"type": "cash"}
    assert b.subscriptions == {}


# --- events → bookings ----------------------------------------------------------------------


def test_events_become_bookings_and_trades_become_transfers():
    entries = trsync.entries_from_events(EVENTS, depot_id=99)
    rows = [(e.amount, e.transfer_account_id, e.category_hint) for e in entries]
    assert rows == [
        (Decimal("1000.00"), None, None),  # money sent in
        (Decimal("-500.00"), 99, None),  # buy: to the depot
        (Decimal("-1.00"), None, trsync.CATEGORY_FEES),  # its fee
        (Decimal("-23.45"), None, None),  # card payment
        (Decimal("-100.00"), 99, None),  # savings plan
        (Decimal("1000.00"), 99, None),  # sell: from the depot, before fee and tax
        (Decimal("-1.00"), None, trsync.CATEGORY_FEES),
        (Decimal("-50.00"), None, trsync.CATEGORY_TAXES),
        (Decimal("12.34"), None, trsync.CATEGORY_INTEREST),  # dividend
        (Decimal("5.67"), None, trsync.CATEGORY_INTEREST),  # interest
        (Decimal("15.00"), None, trsync.CATEGORY_BONUS),  # saveback: Trade Republic pays…
        (Decimal("-15.00"), 99, None),  # …and it goes into the depot
        (Decimal("-4.20"), None, None),  # pending card payment
    ]
    # The canceled order and the account notice are not bookings.
    assert all("000010" not in (e.end_to_end_id or "") for e in entries)
    buy = entries[1]
    assert buy.purpose.startswith("Buy 4.2 × iShares Core MSCI World") and "IE00B4L5Y983" in (
        buy.purpose
    )
    # A card payment at 23:30 UTC is booked on the German date.
    assert entries[3].booking_date == date(2026, 11, 4)
    assert entries[-1].pending is True
    # References are unique, so re-reading the timeline never duplicates a booking.
    refs = [e.end_to_end_id for e in entries]
    assert len(set(refs)) == len(refs)


def test_without_a_depot_trades_are_left_out():
    entries = trsync.entries_from_events(EVENTS, depot_id=None)
    assert all(e.transfer_account_id is None for e in entries)
    assert not any("Buy" in e.purpose or "Sell" in e.purpose for e in entries)


def test_portfolio_positions():
    positions = trsync.positions_from_portfolio(
        [
            {
                "instrumentId": "IE00B4L5Y983",
                "name": "Core MSCI World",
                "netSize": "12.5",
                "averageBuyIn": "80.1",
                "price": "98.5",
            },
            {"instrumentId": "IE00BK5BQT80", "name": "FTSE All-World", "netSize": "0"},
        ]
    )
    [p] = positions
    assert p.market_value == Decimal("1231.25") and p.acquisition_price == Decimal("80.1")
    assert trsync.cash_from_response([{"currencyId": "EUR", "amount": 2.5}]) == Decimal("2.5")


# --- login and sync -------------------------------------------------------------------------


class FakeApi:
    """Stands in for pytr's client: a login confirmed in the app, then a session."""

    def __init__(self, world: dict):
        self.world = world
        self.log = logging.getLogger("tallied-test-fake-tr")
        self._websession = requests.Session()
        self.weblogin_needs_authenticator = world.get("needs_code", False)
        self.polls = 0

    def initiate_weblogin(self):
        self.world["logins"] = self.world.get("logins", 0) + 1
        return 120

    def _get_weblogin_process(self):
        self.polls += 1
        if self.polls < self.world.get("confirm_after", 2):
            return {"status": "PENDING"}
        self._websession.cookies.set("tr_session", "s3ss10n", domain=".traderepublic.com")
        return {"status": "CONFIRMED"}

    def complete_weblogin(self, code):
        if code != "123456":
            raise ValueError("That authenticator code is not correct.")
        self._websession.cookies.set("tr_session", "s3ss10n", domain=".traderepublic.com")

    def settings(self):
        if self.world.get("expired") or "tr_session" not in self._websession.cookies:
            response = requests.Response()
            response.status_code = 401
            raise requests.HTTPError("401", response=response)
        return {}


@pytest.fixture
def world(monkeypatch):
    state: dict = {"events": EVENTS, "cash": Decimal("1328.36")}
    monkeypatch.setattr(guard, "make_api", lambda phone, pin, locale="de": FakeApi(state))
    monkeypatch.setattr(trsync, "fetch_events", lambda api, since: state["events"])
    positions = trsync.positions_from_portfolio(
        [
            {
                "instrumentId": "IE00B4L5Y983",
                "name": "Core MSCI World",
                "netSize": "5",
                "price": "100",
            }
        ]
    )
    monkeypatch.setattr(trsync, "fetch_portfolio", lambda api: (positions, state["cash"]))
    return state


def _connect(client):
    r = client.post("/api/broker-connections", json={"phone": PHONE, "pin": "1234"})
    assert r.status_code == 201, r.text
    return r.json()


def _login(client, cid):
    r = client.post(f"/api/broker-connections/{cid}/sync").json()
    assert r["status"] == "login_required" and r["needs_code"] is False, r
    # First poll: not confirmed in the app yet.
    r2 = client.post(f"/api/broker-connections/{cid}/login", json={"token": r["token"]}).json()
    assert r2["status"] == "login_required"
    # Second poll: confirmed, the sync runs.
    r3 = client.post(f"/api/broker-connections/{cid}/login", json={"token": r["token"]})
    assert r3.status_code == 200, r3.text
    return r3.json()


def test_pin_and_session_are_encrypted_and_never_returned(client, world, db):
    conn = _connect(client)
    assert "pin" not in conn and conn["has_pin"] is True
    assert PHONE not in json.dumps(conn) and conn["phone_hint"] == "+49…000"
    _login(client, conn["id"])
    from tallied.db.models import BrokerConnection

    row = db.get(BrokerConnection, conn["id"])
    assert b"1234" not in row.pin_encrypted and b"s3ss10n" not in row.session_state
    export = client.get("/api/export/tallied.json").json()
    [exported] = export["broker_connections"]
    assert "session_state" not in exported and "pin_encrypted" not in exported


def test_first_sync_logs_in_and_imports(client, world, db):
    from tallied.db.models import Transaction, TransactionType
    from tallied.domain.insights import cash_flow

    conn = _connect(client)
    body = _login(client, conn["id"])
    assert body["status"] == "ok"
    cash, depot = body["accounts"]
    assert cash["created"] and cash["imported"] == 13
    # The opening balance makes Tallied's balance match Trade Republic's (pending excluded).
    assert cash["in_sync"] is True and Decimal(cash["balance"]) == Decimal("1328.36")
    assert depot["holdings"] == 1 and Decimal(depot["balance"]) == Decimal("500.00")
    acct = client.get(f"/api/accounts/{depot['account_id']}").json()
    assert acct["role"] == "depot"

    types = [t.type for t in db.scalars(select(Transaction))]
    assert types.count(TransactionType.TRANSFER) == 4  # buy, savings plan, sell, saveback
    # Investing is neither income nor spending: only real money in and out counts.
    user_id = db.scalar(select(Transaction.user_id))
    totals = cash_flow(db, user_id, date(2026, 11, 1), date(2026, 12, 31))
    income = sum(Decimal(p["income"]) for p in totals)
    expense = sum(Decimal(p["expense"]) for p in totals)
    assert income == Decimal("1000.00") + Decimal("12.34") + Decimal("5.67") + Decimal("15.00")
    assert expense == Decimal("1.00") * 2 + Decimal("50.00") + Decimal("23.45") + Decimal("4.20")

    # The next sync uses the saved session: no new login, nothing imported twice.
    again = client.post(f"/api/broker-connections/{conn['id']}/sync").json()
    assert again["status"] == "ok" and again["stats"]["created"] == 0
    assert world["logins"] == 1


def test_login_with_an_authenticator_code(client, world):
    world["needs_code"] = True
    conn = _connect(client)
    r = client.post(f"/api/broker-connections/{conn['id']}/sync").json()
    assert r["needs_code"] is True
    wrong = client.post(
        f"/api/broker-connections/{conn['id']}/login", json={"token": r["token"], "code": "1"}
    )
    assert wrong.status_code == 502 and "not correct" in wrong.json()["detail"]
    r = client.post(f"/api/broker-connections/{conn['id']}/sync").json()
    ok = client.post(
        f"/api/broker-connections/{conn['id']}/login",
        json={"token": r["token"], "code": "123456"},
    ).json()
    assert ok["status"] == "ok"


def test_expired_session_unattended_asks_for_a_login(client, world, db):
    from tallied.db.models import BrokerConnection, Event

    conn = _connect(client)
    _login(client, conn["id"])
    world["expired"] = True
    assert trsync.sync_connection(db, conn["id"], interactive=False) is None
    db.commit()
    row = db.get(BrokerConnection, conn["id"])
    assert row.status == "login_required" and row.session_state is None
    [event] = db.scalars(select(Event).where(Event.type == "bank.tan_required")).all()
    assert "login" in event.title
    # The worker leaves it alone until the user logs in again.
    assert trsync.sync_connection(db, conn["id"], interactive=False) is None
    assert world["logins"] == 1
    # Interactively, a sync starts the login.
    world["expired"] = False
    assert _login(client, conn["id"])["status"] == "ok"


def test_tokens_cannot_log_in_but_may_sync(client, token_client, world):
    conn = _connect(client)
    _login(client, conn["id"])
    t = token_client("read", "write:transactions")
    assert t.post(f"/api/broker-connections/{conn['id']}/sync").status_code == 403
    assert t.post("/api/broker-connections", json={"phone": PHONE, "pin": "1"}).status_code == 403
    assert t.get("/api/broker-connections").status_code == 200
    s = token_client("read", "sync:banks")
    r = s.post(f"/api/broker-connections/{conn['id']}/sync")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_stale_login_tokens_are_refused(client, world):
    conn = _connect(client)
    r = client.post(f"/api/broker-connections/{conn['id']}/sync").json()
    bad = client.post(f"/api/broker-connections/{conn['id']}/login", json={"token": "nope"})
    assert bad.status_code == 502
    assert client.delete(f"/api/broker-connections/{conn['id']}/login").status_code == 204
    gone = client.post(f"/api/broker-connections/{conn['id']}/login", json={"token": r["token"]})
    assert gone.status_code == 502


def test_ignoring_the_depot_and_removing_the_connection(client, world, db):
    from tallied.db.models import Account

    conn = _connect(client)
    r = client.patch(f"/api/broker-connections/{conn['id']}", json={"account_map": {"depot": None}})
    assert r.status_code == 200, r.text
    body = _login(client, conn["id"])
    assert len(body["accounts"]) == 1
    assert client.delete(f"/api/broker-connections/{conn['id']}").status_code == 204
    assert client.get("/api/broker-connections").json() == []
    # The accounts and their bookings stay.
    assert db.scalars(select(Account).where(Account.name == "Trade Republic")).first()


def test_adding_the_same_login_again_reuses_the_connection(client, world):
    a = _connect(client)
    b = _connect(client)
    assert a["id"] == b["id"] and len(client.get("/api/broker-connections").json()) == 1


def test_unavailable_without_pytr(client, monkeypatch):
    monkeypatch.setattr(trsync, "available", lambda: False)
    r = client.post("/api/broker-connections", json={"phone": PHONE, "pin": "1234"})
    assert r.status_code == 503
    assert client.get("/api/broker-connections/available").json() == {"traderepublic": False}
