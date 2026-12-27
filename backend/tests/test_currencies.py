"""Totals across currencies: converted at the day's rate, or named as left out."""

from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from tallied import rates
from tallied.config import get_settings
from tallied.db.models import ExchangeRate, Subscription, Transaction, User
from tallied.domain import insights
from tallied.worker import schedule

TODAY = date.today()


def _rates(db, *days):
    db.add_all(ExchangeRate(day=d, rates=r) for d, r in days)
    db.commit()


def _account(client, name, currency, opening="0", **more):
    r = client.post(
        "/api/accounts",
        json={"name": name, "currency": currency, "opening_balance": opening, **more},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _book(client, account, amount, day=TODAY, payee="Shop", income=False, **more):
    own, other = ("destination", "source") if income else ("source", "destination")
    split = {
        "date": day.isoformat(),
        "amount": amount,
        f"{own}_id": account["id"],
        f"{other}_name": payee,
        **more,
    }
    r = client.post("/api/transactions", json={"splits": [split]})
    assert r.status_code == 201, r.text
    return r.json()["splits"][0]


@pytest.fixture
def dong(client):
    _account(client, "Euros", "EUR", "1000")
    return _account(client, "Dong", "vnd", "5000000")


def test_net_worth_is_in_the_main_currency(client, db, dong):
    _rates(db, (TODAY - timedelta(days=70), {"VND": "20000"}), (TODAY, {"VND": "25000"}))
    assert dong["currency"] == "VND"
    d = client.get("/api/insights/dashboard").json()
    assert (d["currency"], Decimal(d["net_worth"]), d["unconverted"]) == ("EUR", 1200, [])
    assert Decimal(d["forecast"]["points"][0]["balance"]) == 1200
    # Each point of the history at the rate of its day; before the first rate, that one.
    points = client.get("/api/insights/net-worth?months=4").json()
    assert Decimal(points[0]["net_worth"]) == 1250
    assert Decimal(points[-1]["net_worth"]) == 1200


def test_a_missing_rate_is_named_and_never_added(client, db, dong):
    _book(client, dong, "300000")
    d = client.get("/api/insights/dashboard").json()
    assert (Decimal(d["net_worth"]), d["unconverted"]) == (1000, ["VND"])
    assert (Decimal(d["month"]["expense"]), d["month"]["unconverted"]) == (0, ["VND"])
    assert d["top_categories"][0]["unconverted"] == ["VND"]
    for path in ("cash-flow", "payees", "net-worth"):
        assert client.get(f"/api/insights/{path}").json()[-1]["unconverted"] == ["VND"]
    for path in ("sankey", "forecast"):
        assert client.get(f"/api/insights/{path}").json()["unconverted"] == ["VND"]
    c = client.get("/api/insights/currencies").json()
    assert (c["unconverted"], c["rates"], c["as_of"]) == (["VND"], {}, None)


def test_other_main_currency(client, db, dong):
    _rates(db, (TODAY, {"VND": "25000", "USD": "1.25"}))
    assert client.patch("/api/auth/me", json={"currency": "usd"}).status_code == 200
    d = client.get("/api/insights/dashboard").json()
    assert (d["currency"], Decimal(d["net_worth"])) == ("USD", 1500)
    c = client.get("/api/insights/currencies").json()
    assert (Decimal(c["rates"]["EUR"]), c["as_of"]) == (Decimal("1.25"), TODAY.isoformat())
    assert _account(client, "New", None)["currency"] == "USD"


def test_reports_budgets_and_search(client, db, dong):
    earlier = TODAY.replace(day=1) - timedelta(days=1)
    _rates(db, (earlier, {"VND": "20000"}), (TODAY, {"VND": "25000"}))
    euros = next(a for a in client.get("/api/accounts").json() if a["name"] == "Euros")
    cat = client.post("/api/categories", json={"name": "Trips"}).json()
    b = client.post(
        "/api/budgets", json={"name": "Trips", "amount": "100", "category_ids": [cat["id"]]}
    )
    assert b.status_code == 201, b.text
    _book(client, dong, "1000000", payee="Hotel", category_id=cat["id"])
    _book(client, euros, "10", payee="Train", category_id=cat["id"])
    _book(client, dong, "1000000", earlier, payee="Hotel")
    _book(client, dong, "250000", payee="Friend", income=True)

    flow = client.get("/api/insights/cash-flow").json()
    assert [(Decimal(p["income"]), Decimal(p["expense"])) for p in flow] == [(0, 50), (10, 50)]
    params = {"start": TODAY.replace(day=1).isoformat()}
    trips = client.get("/api/insights/categories", params=params).json()[0]
    assert (trips["name"], Decimal(trips["total"]), trips["count"]) == ("Trips", 50, 2)
    payees = client.get("/api/insights/payees").json()
    assert [(p["name"], Decimal(p["total"])) for p in payees] == [("Hotel", 90), ("Train", 10)]
    [status] = client.get("/api/budgets").json()
    assert (Decimal(status["spent"]), status["unconverted"]) == (50, [])

    both = client.get("/api/transactions").json()
    assert (both["currency"], Decimal(both["sum_out"]), Decimal(both["sum_in"])) == ("EUR", 100, 10)
    # All in one currency: shown in that one.
    one = client.get("/api/transactions", params={"account_id": dong["id"]}).json()
    assert (one["currency"], Decimal(one["sum_out"])) == ("VND", 2000000)


def test_wrong_account_currency_is_shown_and_can_be_changed(client, db, checking):
    _rates(db, (TODAY, {"VND": "25000"}))
    booked = _book(client, checking, "500000")
    other = _book(client, checking, "100000")
    db.get(Transaction, other["id"]).currency = "VND"  # as a file with a currency column does
    db.commit()
    assert client.get("/api/insights/currencies").json()["mismatched_accounts"] == []
    db.get(Transaction, booked["id"]).currency = "VND"
    db.commit()
    [m] = client.get("/api/insights/currencies").json()["mismatched_accounts"]
    assert (m["name"], m["currency"], m["bookings"]) == ("Checking", "EUR", ["VND"])
    db.get(Transaction, booked["id"]).currency = "EUR"
    db.commit()

    r = client.patch(f"/api/accounts/{checking['id']}", json={"currency": "VND"})
    assert (r.json()["currency"], Decimal(r.json()["balance"])) == ("VND", -599000)
    db.expire_all()
    tx = db.get(Transaction, booked["id"])
    assert (tx.currency, tx.amount) == ("VND", 500000)
    c = client.get("/api/insights/currencies").json()
    assert (c["mismatched_accounts"], list(c["rates"])) == ([], ["VND"])


def test_only_real_currencies(client, checking):
    known = {c["code"]: c["name"] for c in client.get("/api/currencies").json()}
    assert known["VND"] == "Vietnamese Đồng" and not {"XXX", "XAU", "BGN"} & known.keys()
    for code in ("dongs", "XXX", "EUX", ""):
        body = {"currency": code}
        assert client.patch(f"/api/accounts/{checking['id']}", json=body).status_code == 422
        assert client.post("/api/accounts", json={"name": "New", **body}).status_code == 422
        assert client.patch("/api/auth/me", json=body).status_code == 422


def _foreign(client, db, account, amount, currency, day=TODAY, **more):
    """A booking in another currency than the account's, as an import makes it."""
    tx = _book(client, account, amount, day, **more)
    db.get(Transaction, tx["id"]).currency = currency
    db.commit()
    return tx["id"]


def test_foreign_bookings_count_converted_in_the_balance(client, db, checking):
    before = TODAY - timedelta(days=10)
    _rates(db, (before, {"USD": "1.25"}), (TODAY, {"USD": "1.60"}))
    old = _foreign(client, db, checking, "20", "USD", before)
    new = _foreign(client, db, checking, "10", "USD", income=True)
    _book(client, checking, "4", before)

    def balance():
        return Decimal(client.get(f"/api/accounts/{checking['id']}").json()["balance"])

    assert balance() == Decimal("986.25")  # 1000 - 16 - 4 + 6.25
    points = client.get(f"/api/accounts/{checking['id']}/history").json()
    assert [Decimal(p["balance"]) for p in (points[0], points[1], points[-1])] == [
        1000,
        980,
        Decimal("986.25"),
    ]
    assert Decimal(client.get("/api/insights/dashboard").json()["net_worth"]) == Decimal("986.25")

    [s] = client.get(f"/api/transactions/{old}").json()["splits"]
    assert (Decimal(s["amount"]), s["currency"]) == (20, "USD")
    [a] = s["in_accounts"]
    assert (a["account_id"], a["currency"]) == (checking["id"], "EUR")
    assert (Decimal(a["amount"]), Decimal(a["group_total"])) == (16, 16)
    items = {s["id"]: s for s in client.get("/api/transactions").json()["items"]}
    assert Decimal(items[new]["in_accounts"][0]["amount"]) == Decimal("6.25")
    assert [s["in_accounts"] for s in items.values() if s["currency"] == "EUR"] == [[]]

    # A split adds up to the cent: the parts are what the balance counts.
    parts = [{"id": old, "amount": "6.67"}, {"amount": "6.67"}, {"amount": "6.66"}]
    r = client.put(f"/api/transactions/{old}/split", json={"parts": parts})
    assert r.status_code == 200, r.text
    counted = [Decimal(p["in_accounts"][0]["amount"]) for p in r.json()["splits"]]
    assert sum(counted) == Decimal(r.json()["splits"][0]["in_accounts"][0]["group_total"])
    assert balance() == Decimal("1002.25") - sum(counted)


def test_a_transfer_between_currencies_counts_in_both(client, db, checking):
    _rates(db, (TODAY, {"USD": "1.25"}))
    dollars = _account(client, "Dollars", "USD")
    body = {
        "date": TODAY.isoformat(),
        "amount": "100",
        "source_id": checking["id"],
        "destination_id": dollars["id"],
    }
    r = client.post("/api/transactions", json={"splits": [body]})
    [a] = r.json()["splits"][0]["in_accounts"]
    assert (a["account"], Decimal(a["amount"]), a["currency"]) == ("Dollars", 125, "USD")
    got = {a["name"]: Decimal(a["balance"]) for a in client.get("/api/accounts").json()}
    assert (got["Checking"], got["Dollars"]) == (900, 125)


def test_a_foreign_booking_without_a_rate_is_left_out_and_named(client, db, checking):
    tx = _foreign(client, db, checking, "20", "USD")
    d = client.get("/api/insights/dashboard").json()
    assert (Decimal(d["net_worth"]), d["unconverted"]) == (1000, ["USD"])
    assert client.get("/api/insights/net-worth").json()[-1]["unconverted"] == ["USD"]
    assert client.get("/api/insights/forecast").json()["unconverted"] == ["USD"]
    [s] = client.get(f"/api/transactions/{tx}").json()["splits"]
    assert s["in_accounts"][0]["amount"] is None


def test_csv_without_a_currency_is_in_the_accounts(client, dong):
    csv = "Date;Payee;Description;Amount\n2026-01-05;Quan;Dinner;-120000,00\n"
    r = client.post("/api/imports", data={"account_id": dong["id"]}, files={"file": ("x.csv", csv)})
    assert r.status_code in (200, 201), r.text
    [tx] = client.get("/api/transactions").json()["items"]
    assert tx["currency"] == "VND"


def test_subscriptions_keep_their_currency(client, db, dong):
    _rates(db, (TODAY, {"VND": "25000"}))
    for i in (62, 31, 1):
        _book(client, dong, "250000", TODAY - timedelta(days=i), payee="Phone")
    [s] = client.post("/api/subscriptions/detect").json()
    assert s["currency"] == "VND"
    assert client.post("/api/subscriptions/detect").json() == []
    sub = db.scalar(select(Subscription))
    sub.next_date = TODAY + timedelta(days=5)
    db.commit()
    [u] = client.get("/api/insights/upcoming?days=14").json()
    assert (u["currency"], Decimal(u["amount"])) == ("VND", 250000)
    user = db.scalar(select(User))
    points = insights.forecast(db, user.id, 7, TODAY)["points"]
    assert Decimal(points[4]["balance"]) - Decimal(points[5]["balance"]) == 10


# --- fetching -------------------------------------------------------------------------------


@pytest.fixture
def server(monkeypatch):
    """A rate server; `requests` lists what it was asked."""
    requests, broken = [], []

    def answer(request):
        params = dict(request.url.params)
        requests.append(params)
        if broken and "from" in params:
            return httpx.Response(503)
        day = params.get("from", TODAY.isoformat())
        rows = [
            {"date": day, "base": "EUR", "quote": "EUR", "rate": 1.0},
            {"date": day, "base": "EUR", "quote": "VND", "rate": 26123.456789012345678},
        ]
        return httpx.Response(200, json=rows)

    real = httpx.Client
    monkeypatch.setattr(
        rates.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(answer), **kw)
    )
    return requests, broken


def test_fetches_only_when_needed_and_never_says_for_what(client, db, server):
    requests, _ = server
    _account(client, "Euros", "EUR", "10")
    rates.update(db, TODAY)
    assert requests == []

    _account(client, "Dong", "VND", "10")
    rates.update(db, TODAY)
    assert requests[0] == {"base": "EUR"}
    assert len(requests) == 1 + rates.HISTORY_YEARS + 1
    assert requests[-1]["from"] == f"{TODAY.year - rates.HISTORY_YEARS}-01-01"
    assert not any("VND" in str(r) for r in requests)
    assert not rates.due(db, TODAY)
    # The next day only that day; after a longer break also the weeks between.
    assert rates.due(db, TODAY + timedelta(days=1))
    requests.clear()
    rates.update(db, TODAY + timedelta(days=1))
    assert requests == [{"base": "EUR"}]
    requests.clear()
    rates.update(db, TODAY + timedelta(days=30))
    assert [r.get("from") for r in requests] == [(TODAY + timedelta(days=2)).isoformat(), None]


def test_history_is_tried_again(client, db, server):
    _, broken = server
    _account(client, "Dong", "VND", "10")
    broken.append(True)
    with pytest.raises(httpx.HTTPStatusError):
        rates.update(db, TODAY)
    db.rollback()
    assert client.get("/api/insights/dashboard").json()["unconverted"] == []  # today's is here
    broken.clear()
    assert rates.due(db, TODAY)
    rates.update(db, TODAY)
    assert not rates.due(db, TODAY)


def test_can_be_turned_off(client, db, monkeypatch):
    _account(client, "Dong", "VND", "10")
    assert rates.due(db, TODAY)
    schedule.tick()
    monkeypatch.setattr(get_settings(), "exchange_rates_url", "")
    assert not rates.due(db, TODAY)
