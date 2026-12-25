"""Daily checks that turn state into events: budgets, deadlines, missed payments, forecast."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from tallied.automation.subscriptions import cancellation_deadline
from tallied.db.models import (
    BankConnection,
    Budget,
    Event,
    OpenBankingConnection,
    Subscription,
    SubscriptionStatus,
    User,
)
from tallied.domain.insights import cash_flow, category_breakdown, forecast
from tallied.domain.planning import budget_status
from tallied.notify.events import emit, fmt_money


def _already(db: Session, user_id: int, type: str, key: str) -> bool:
    """Don't repeat the same alert: dedupe on (type, data.key)."""
    return (
        db.scalar(
            select(Event.id).where(
                Event.user_id == user_id, Event.type == type, Event.data["key"].as_string() == key
            )
        )
        is not None
    )


def _month_recap(db: Session, user: User, today: date) -> None:
    """On the first days of a month: last month in one notification."""
    if today.day > 3:
        return
    end = today.replace(day=1) - timedelta(days=1)
    start = end.replace(day=1)
    key = f"recap:{start:%Y-%m}"
    if _already(db, user.id, "month.recap", key):
        return
    flow = cash_flow(db, user.id, start, end)
    if not flow:
        return
    before_end = start - timedelta(days=1)
    before = cash_flow(db, user.id, before_end.replace(day=1), before_end)
    loc, cur = user.locale, user.currency
    spent, income = Decimal(flow[0]["expense"]), Decimal(flow[0]["income"])
    title = f"{start:%B}: spent {fmt_money(spent, cur, loc)}"
    prev = Decimal(before[0]["expense"]) if before else Decimal(0)
    if prev > 0:
        change = (spent - prev) / prev * 100
        title += f" ({change:+.0f}% vs {before_end:%B})"
    net = income - spent
    parts = [
        f"In {fmt_money(income, cur, loc)}, "
        + (
            f"saved {fmt_money(net, cur, loc)}"
            if net >= 0
            else f"{fmt_money(-net, cur, loc)} more out than in"
        )
    ]
    top = [c for c in category_breakdown(db, user.id, start, end) if c["category_id"]][:3]
    if top:
        parts.append(
            "Most on "
            + ", ".join(f"{c['name']} {fmt_money(Decimal(c['total']), cur, loc)}" for c in top)
        )
    if flow[0]["unconverted"]:
        parts.append(f"Without {', '.join(flow[0]['unconverted'])}: no exchange rate")
    emit(
        db,
        user.id,
        "month.recap",
        title,
        ". ".join(parts) + ".",
        link="/reports",
        data={"key": key, "month": f"{start:%Y-%m}"},
    )


def run_daily_checks(db: Session, user_id: int, today: date | None = None) -> None:
    today = today or date.today()
    user = db.get(User, user_id)
    if user is None:
        return
    loc, cur = user.locale, user.currency
    _month_recap(db, user, today)

    for b in db.scalars(select(Budget).where(Budget.user_id == user_id, Budget.active.is_(True))):
        st = budget_status(db, b, today)
        period = st["period_start"].isoformat()
        if st["percent"] >= 100:
            key = f"budget:{b.id}:{period}:100"
            if not _already(db, user_id, "budget.exceeded", key):
                emit(
                    db,
                    user_id,
                    "budget.exceeded",
                    f"Budget {b.name} exceeded",
                    f"{fmt_money(st['spent'], cur, loc)} of {fmt_money(st['available'], cur, loc)}",
                    link="/budgets",
                    data={"key": key, "budget_id": b.id},
                )
        elif st["percent"] >= 80:
            key = f"budget:{b.id}:{period}:80"
            if not _already(db, user_id, "budget.warning", key):
                emit(
                    db,
                    user_id,
                    "budget.warning",
                    f"Budget {b.name}: {st['percent']:.0f}% used",
                    f"{fmt_money(st['remaining'], cur, loc)} left until {st['period_end']:%d %b}",
                    link="/budgets",
                    data={"key": key, "budget_id": b.id},
                )

    for s in db.scalars(
        select(Subscription).where(
            Subscription.user_id == user_id, Subscription.status == SubscriptionStatus.ACTIVE
        )
    ):
        deadline = cancellation_deadline(s, today)
        if deadline and today <= deadline <= today + timedelta(days=14):
            key = f"deadline:{s.id}:{deadline.isoformat()}"
            if not _already(db, user_id, "subscription.deadline", key):
                emit(
                    db,
                    user_id,
                    "subscription.deadline",
                    f"Cancel {s.name} by {deadline:%d %b}?",
                    "After that it renews automatically.",
                    link=f"/subscriptions/{s.id}",
                    data={"key": key, "subscription_id": s.id},
                )
        if s.next_date and s.next_date < today - timedelta(days=7):
            key = f"missed:{s.id}:{s.next_date.isoformat()}"
            if not _already(db, user_id, "subscription.missed", key):
                emit(
                    db,
                    user_id,
                    "subscription.missed",
                    f"No payment to {s.name}",
                    f"Expected around {s.next_date:%d %b}. Cancelled, or did the bank miss it?",
                    link=f"/subscriptions/{s.id}",
                    data={"key": key, "subscription_id": s.id},
                )

    minimum = (user.settings or {}).get("forecast_min_balance")
    if minimum is not None:
        fc = forecast(db, user_id, 30, today)
        low = Decimal(fc["lowest"]["balance"])
        if low < Decimal(str(minimum)):
            key = f"forecast:{fc['lowest']['date']}"
            if not _already(db, user_id, "forecast.low_balance", key):
                emit(
                    db,
                    user_id,
                    "forecast.low_balance",
                    f"Balance may drop to {fmt_money(low, cur, loc)}",
                    f"Around {date.fromisoformat(fc['lowest']['date']):%d %b}, below your "
                    f"minimum of {fmt_money(Decimal(str(minimum)), cur, loc)}.",
                    link="/",
                    data={"key": key},
                )

    for conn in db.scalars(
        select(BankConnection).where(
            BankConnection.user_id == user_id, BankConnection.enabled.is_(True)
        )
    ):
        if conn.sca_valid_until and conn.sca_valid_until <= today + timedelta(days=7):
            key = f"sca:{conn.id}:{conn.sca_valid_until.isoformat()}"
            if not _already(db, user_id, "bank.sca_due", key):
                emit(
                    db,
                    user_id,
                    "bank.sca_due",
                    f"{conn.name}: approval needed soon",
                    f"Renew access by {conn.sca_valid_until:%d %b} to keep syncing.",
                    link="/settings/banks",
                    data={"key": key, "connection_id": conn.id},
                )

    now = datetime.now(UTC)
    for ob in db.scalars(
        select(OpenBankingConnection).where(
            OpenBankingConnection.user_id == user_id,
            OpenBankingConnection.enabled.is_(True),
            OpenBankingConnection.status.in_(("ok", "error")),
        )
    ):
        if ob.valid_until and ob.valid_until <= now + timedelta(days=7):
            key = f"eb-consent:{ob.id}:{ob.valid_until.date().isoformat()}"
            if not _already(db, user_id, "bank.sca_due", key):
                emit(
                    db,
                    user_id,
                    "bank.sca_due",
                    f"{ob.name}: approval needed soon",
                    f"Renew access by {ob.valid_until:%d %b} to keep syncing "
                    "(Settings → Banks → Renew).",
                    link="/settings/banks",
                    data={"key": key, "open_banking_connection_id": ob.id},
                )
