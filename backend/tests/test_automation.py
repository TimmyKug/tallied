"""Rules, category memory, subscriptions, budgets, insights and the job queue."""

from datetime import date, timedelta
from decimal import Decimal

from tallied.automation.classifier import MIN_EXAMPLES


def _tx(client, **split):
    r = client.post("/api/transactions", json={"splits": [split]})
    assert r.status_code == 201, r.text
    return r.json()["splits"][0]


def _months_ago(n: int, day: int = 3) -> str:
    today = date.today()
    y, m = today.year, today.month - n
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, min(day, 28)).isoformat()


def test_rule_applies_to_new_transactions(client, checking):
    r = client.post(
        "/api/rules",
        json={
            "name": "Streaming",
            "triggers": [{"field": "payee", "op": "contains", "value": "streamflix"}],
            "actions": [
                {"type": "set_category", "value": "Leisure / Streaming"},
                {"type": "add_tag", "value": "subscription"},
            ],
        },
    )
    assert r.status_code == 201, r.text
    s = _tx(
        client,
        date="2026-03-03",
        amount="12.99",
        source_id=checking["id"],
        destination_name="Streamflix Europe",
    )
    # Created by the owner via API → rules still run for unset fields.
    full = client.get(f"/api/transactions/{s['id']}").json()["splits"][0]
    assert full["category"]["name"] == "Streaming"
    assert [t["name"] for t in full["tags"]] == ["subscription"]


def test_rule_apply_dry_run_and_locks(client, checking):
    s = _tx(
        client, date="2026-03-03", amount="9.00", source_id=checking["id"], destination_name="Kiosk"
    )
    client.patch(f"/api/transactions/{s['id']}", json={"category_name": "Food / Snacks"})
    rule = client.post(
        "/api/rules",
        json={
            "name": "Kiosk",
            "triggers": [{"field": "payee", "op": "equals", "value": "kiosk"}],
            "actions": [{"type": "set_category", "value": "Shopping"}],
        },
    ).json()
    preview = client.post(f"/api/rules/{rule['id']}/apply", json={"dry_run": True}).json()
    # The user's category is locked: no change proposed.
    assert all(c.get("field") != "category_id" for c in preview)


def test_rule_from_transaction_names_the_category(client, checking):
    def suggest(**extra):
        s = _tx(
            client,
            date="2026-03-03",
            amount="9.00",
            source_id=checking["id"],
            destination_name="Kiosk",
            **extra,
        )
        return client.post(f"/api/rules/from-transaction/{s['id']}").json()

    # As the rule editors list them: "Parent / Child", not an ID.
    r = suggest(category_name="Food / Snacks")
    assert r["actions"] == [{"type": "set_category", "value": "Food / Snacks"}]
    assert r["name"] == "Kiosk → Snacks"
    assert client.post("/api/rules", json=r).status_code == 201
    assert suggest(category_name="Food")["actions"][0]["value"] == "Food"


def test_invalid_rule_rejected(client):
    r = client.post(
        "/api/rules",
        json={
            "name": "bad",
            "triggers": [{"field": "nope", "op": "contains", "value": "x"}],
            "actions": [{"type": "set_category", "value": "X"}],
        },
    )
    assert r.status_code == 422


def test_category_memory(client, checking):
    a = _tx(
        client,
        date="2026-03-03",
        amount="30",
        source_id=checking["id"],
        destination_name="Pharmacy Plus",
    )
    client.patch(f"/api/transactions/{a['id']}", json={"category_name": "Health / Pharmacy"})
    b = _tx(
        client,
        date="2026-03-10",
        amount="12",
        source_id=checking["id"],
        destination_name="Pharmacy Plus",
    )
    full = client.get(f"/api/transactions/{b['id']}").json()["splits"][0]
    assert full["category"]["name"] == "Pharmacy"
    assert full["provenance"]["category_id"]["locked"] is False


def test_classifier_threshold_constant():
    assert MIN_EXAMPLES >= 10


def test_subscription_detection(client, checking):
    for n in range(5, -1, -1):
        _tx(
            client,
            date=_months_ago(n),
            amount="12.99",
            source_id=checking["id"],
            destination_name="Streamflix",
        )
    for n in range(10):  # irregular shop visits: not a subscription
        _tx(
            client,
            date=(date.today() - timedelta(days=n * 3 + 1)).isoformat(),
            amount=str(20 + n),
            source_id=checking["id"],
            destination_name="Corner Grocer",
        )
    subs = client.post("/api/subscriptions/detect").json()
    names = [s["name"] for s in subs]
    assert "Streamflix" in names and "Corner Grocer" not in names
    sub = next(s for s in subs if s["name"] == "Streamflix")
    assert sub["interval"] == "month"
    assert Decimal(sub["monthly_cost"]) == Decimal("12.99")
    events = client.get("/api/events").json()
    assert any(e["type"] == "subscription.detected" for e in events)
    # Confirm it.
    r = client.patch(f"/api/subscriptions/{sub['id']}", json={"status": "active"})
    assert r.json()["status"] == "active"


def test_budget_status(client, checking):
    cats = {c["name"]: c["id"] for c in client.get("/api/categories").json()}
    b = client.post(
        "/api/budgets", json={"name": "Food", "amount": "300", "category_ids": [cats["Groceries"]]}
    )
    assert b.status_code == 201, b.text
    _tx(
        client,
        date=date.today().isoformat(),
        amount="120",
        source_id=checking["id"],
        destination_name="Corner Grocer",
        category_id=cats["Groceries"],
    )
    [status] = client.get("/api/budgets").json()
    assert Decimal(status["spent"]) == Decimal("120")
    assert Decimal(status["remaining"]) == Decimal("180")


def test_insights_endpoints(client, checking):
    _tx(
        client,
        date=_months_ago(1),
        amount="2500",
        destination_id=checking["id"],
        source_name="Employer",
    )
    _tx(
        client,
        date=_months_ago(1, 10),
        amount="800",
        source_id=checking["id"],
        destination_name="Landlord",
        category_name="Housing / Rent",
    )
    for path in (
        "dashboard",
        "cash-flow",
        "categories",
        "sankey",
        "payees",
        "net-worth",
        "forecast",
        "upcoming",
    ):
        r = client.get(f"/api/insights/{path}")
        assert r.status_code == 200, (path, r.text)
    flow = client.get("/api/insights/cash-flow", params={"start": _months_ago(3, 1)}).json()
    assert any(Decimal(m["income"]) == Decimal("2500") for m in flow)


def test_job_queue_runs_and_retries(db):
    from tallied.worker import queue

    calls = []

    @queue.handler("test_ok")
    def ok(session, payload):
        calls.append(payload["n"])

    @queue.handler("test_fail")
    def fail(session, payload):
        raise RuntimeError("boom")

    queue.enqueue(db, "test_ok", {"n": 1})
    queue.enqueue(db, "test_ok", {"n": 2}, unique_key="k")
    queue.enqueue(db, "test_ok", {"n": 3}, unique_key="k")  # deduplicated
    queue.enqueue(db, "test_fail", {})
    db.commit()
    while queue.run_one():
        pass
    assert sorted(calls) == [1, 2]
    from tallied.db.models import Job

    failed = db.query(Job).filter(Job.kind == "test_fail").one()
    db.refresh(failed)
    assert failed.attempts == 1 and failed.status == "pending" and "boom" in failed.last_error


def test_month_recap(client, checking, db):
    from tallied.automation.checks import run_daily_checks
    from tallied.db.models import Event

    for d, amt, payee in [
        ("2026-10-05", "100", "Lidl"),
        ("2026-11-04", "80", "Lidl"),
        ("2026-11-20", "40", "Kiosk"),
    ]:
        _tx(client, date=d, amount=amt, source_id=checking["id"], destination_name=payee)
    from tallied.db.models import User

    user_id = db.query(User).one().id
    run_daily_checks(db, user_id, date(2026, 12, 1))
    run_daily_checks(db, user_id, date(2026, 12, 2))  # no repeat
    db.commit()
    evs = db.query(Event).filter(Event.type == "month.recap").all()
    assert len(evs) == 1
    assert evs[0].title.startswith("November: spent")
    assert "+20% vs October" in evs[0].title
    assert "Groceries" in evs[0].body
    # Mid-month: nothing.
    run_daily_checks(db, user_id, date(2026, 12, 15))
    assert db.query(Event).filter(Event.type == "month.recap").count() == 1


def test_cancellation_deadline_after_minimum_term():
    from tallied.automation.subscriptions import cancellation_deadline
    from tallied.db.models import Subscription

    sub = Subscription(
        notice_period_days=30,
        contract_end=date(2026, 6, 30),
        next_date=date(2026, 12, 20),
        interval="month",
    )
    assert cancellation_deadline(sub, date(2026, 3, 1)) == date(2026, 5, 31)
    # Minimum term over: it can end at a payment date. 20 Dec is too close for 30 days'
    # notice, so the first reachable one is 20 Jan.
    assert cancellation_deadline(sub, date(2026, 11, 1)) == date(2026, 11, 20)
    assert cancellation_deadline(sub, date(2026, 12, 1)) == date(2026, 12, 21)


def test_double_charge_events(client, checking, db):
    from tallied.db.models import Event, Transaction, User
    from tallied.notify.events import double_charges

    today = date.today()
    ids = [
        _tx(client, date=d.isoformat(), amount=amt, source_id=checking["id"],
            destination_name=payee)["id"]
        for d, amt, payee in [
            (today - timedelta(days=1), "49.99", "Gadget Shop"),
            (today, "49.99", "Gadget Shop"),       # charged twice
            (today, "3.20", "Corner Cafe"),        # too small to flag
            (today, "3.20", "Corner Cafe"),
            (today, "25.00", "Bookshop"),          # different amount
            (today, "26.00", "Bookshop"),
            (today - timedelta(days=40), "80.00", "Old Shop"),  # too old
            (today - timedelta(days=40), "80.00", "Old Shop"),
        ]
    ]  # fmt: skip
    user_id = db.query(User).one().id
    txs = db.query(Transaction).filter(Transaction.id.in_(ids)).all()
    double_charges(db, user_id, txs)
    db.commit()
    evs = db.query(Event).filter(Event.type == "transaction.double").all()
    assert len(evs) == 1
    assert "Gadget Shop" in evs[0].title and evs[0].data["transaction_id"] in ids[:2]
