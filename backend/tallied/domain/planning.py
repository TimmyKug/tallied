"""Budgets, piggy banks and periods."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from tallied.db.models import Budget, PiggyBank, Transaction, TransactionType
from tallied.domain.currencies import Total, for_user
from tallied.domain.ledger import net_amount

INTERVAL_DAYS = {
    "week": 7,
    "month": 30.4375,
    "quarter": 91.3125,
    "halfyear": 182.625,
    "year": 365.25,
}
PER_MONTH = {
    "week": Decimal("4.348"),
    "month": Decimal(1),
    "quarter": Decimal(1) / 3,
    "halfyear": Decimal(1) / 6,
    "year": Decimal(1) / 12,
}


def add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def add_interval(d: date, interval: str, n: int = 1) -> date:
    if interval == "week":
        return d + timedelta(days=7 * n)
    months = {"month": 1, "quarter": 3, "halfyear": 6, "year": 12}[interval]
    return add_months(d, months * n)


def period_bounds(period: str, today: date) -> tuple[date, date]:
    if period == "week":
        start = today - timedelta(days=today.weekday())
        return start, start + timedelta(days=6)
    if period == "month":
        return today.replace(day=1), today.replace(
            day=calendar.monthrange(today.year, today.month)[1]
        )
    if period == "quarter":
        q = (today.month - 1) // 3
        start = date(today.year, 3 * q + 1, 1)
        return start, add_months(start, 3) - timedelta(days=1)
    if period == "year":
        return date(today.year, 1, 1), date(today.year, 12, 31)
    raise ValueError(period)


def _spent(db: Session, budget: Budget, start: date, end: date) -> Total:
    """In the budget's currency."""
    conds = [Transaction.budget_id == budget.id]
    if budget.category_ids:
        conds.append(Transaction.category_id.in_(budget.category_ids))
    rows = db.execute(
        select(Transaction.currency, Transaction.date, func.sum(net_amount()))
        .where(
            Transaction.user_id == budget.user_id,
            Transaction.type == TransactionType.WITHDRAWAL,
            Transaction.date >= start,
            Transaction.date <= end,
            or_(*conds),
        )
        .group_by(Transaction.currency, Transaction.date)
    ).all()
    total = Total(for_user(db, budget.user_id), to=budget.currency)
    for currency, day, amount in rows:
        total.add(Decimal(amount), currency, day)
    return total


def budget_status(db: Session, budget: Budget, today: date) -> dict:
    start, end = period_bounds(budget.period, today)
    available = Decimal(budget.amount)
    unconverted: set[str] = set()
    if budget.auto_budget == "rollover":
        # Carry over what was left (or overspent) in the previous period.
        prev_start, prev_end = period_bounds(budget.period, start - timedelta(days=1))
        before = _spent(db, budget, prev_start, prev_end)
        available += Decimal(budget.amount) - before.value
        unconverted.update(before.unconverted)
    total = _spent(db, budget, start, end)
    unconverted.update(total.unconverted)
    spent = total.value
    remaining = available - spent
    days_left = (end - today).days + 1
    return {
        "period_start": start,
        "period_end": end,
        "available": available,
        "spent": spent,
        "remaining": remaining,
        "percent": float(spent / available * 100) if available > 0 else 0.0,
        "per_day_left": (remaining / days_left).quantize(Decimal("0.01"))
        if remaining > 0 and days_left > 0
        else None,
        "unconverted": sorted(unconverted),
    }


def piggy_monthly_needed(piggy: PiggyBank, today: date) -> Decimal | None:
    if not piggy.target_date:
        return None
    left = Decimal(piggy.target_amount) - Decimal(piggy.saved_amount)
    if left <= 0:
        return Decimal(0)
    months = max(
        1, (piggy.target_date.year - today.year) * 12 + piggy.target_date.month - today.month
    )
    return (left / months).quantize(Decimal("0.01"))
