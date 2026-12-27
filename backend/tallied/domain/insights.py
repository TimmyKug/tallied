"""Read-only analytics: dashboard, cash flow, category breakdown, Sankey, forecast.

Amounts are in the user's main currency, converted at the rate of the booking's day (of today
for balances and what is still to come). `unconverted` names currencies without a rate, whose
amounts are missing from a total."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from tallied.db.models import (
    OWN_ACCOUNT_TYPES,
    Account,
    AccountRole,
    Category,
    Subscription,
    SubscriptionStatus,
    Transaction,
    TransactionType,
)
from tallied.domain import currencies, holdings, ledger
from tallied.domain.currencies import Total
from tallied.domain.planning import add_interval


def _cats(db: Session, user_id: int) -> dict[int, Category]:
    return {c.id: c for c in db.scalars(select(Category).where(Category.user_id == user_id))}


def top_category(cats: dict[int, Category], cat_id: int | None) -> Category | None:
    cat = cats.get(cat_id) if cat_id else None
    while cat is not None and cat.parent_id:
        cat = cats.get(cat.parent_id)
    return cat


def cash_flow(db: Session, user_id: int, start: date, end: date, granularity: str = "month"):
    """Income and expenses per period (transfers between own accounts excluded)."""
    if granularity == "day":
        key = Transaction.date
    else:
        key = func.date_trunc(granularity, Transaction.date)
    rows = db.execute(
        select(
            key.label("p"),
            Transaction.type,
            Transaction.currency,
            Transaction.date,
            func.sum(ledger.net_amount()),
        )
        .where(
            Transaction.user_id == user_id,
            ledger.not_a_refund(),
            Transaction.date >= start,
            Transaction.date <= end,
            Transaction.type.in_((TransactionType.WITHDRAWAL, TransactionType.DEPOSIT)),
        )
        .group_by("p", Transaction.type, Transaction.currency, Transaction.date)
        .order_by("p")
    ).all()
    rates = currencies.for_user(db, user_id)
    out: dict[str, dict[TransactionType, Total]] = defaultdict(
        lambda: {TransactionType.DEPOSIT: Total(rates), TransactionType.WITHDRAWAL: Total(rates)}
    )
    for p, typ, currency, day, total in rows:
        k = (p.date() if isinstance(p, datetime) else p).isoformat()
        out[k][typ].add(Decimal(total), currency, day)
    return [
        {
            "period": k,
            "income": str((income := v[TransactionType.DEPOSIT]).value),
            "expense": str((expense := v[TransactionType.WITHDRAWAL]).value),
            "net": str(income.value - expense.value),
            "unconverted": sorted({*income.unconverted, *expense.unconverted}),
        }
        for k, v in sorted(out.items())
    ]


def category_breakdown(
    db: Session, user_id: int, start: date, end: date, kind: str = "expense", depth: str = "top"
) -> list[dict[str, Any]]:
    typ = TransactionType.WITHDRAWAL if kind == "expense" else TransactionType.DEPOSIT
    rows = db.execute(
        select(
            Transaction.category_id,
            Transaction.currency,
            Transaction.date,
            func.sum(ledger.net_amount()),
            func.count(),
        )
        .where(
            Transaction.user_id == user_id,
            ledger.not_a_refund(),
            Transaction.type == typ,
            Transaction.date >= start,
            Transaction.date <= end,
        )
        .group_by(Transaction.category_id, Transaction.currency, Transaction.date)
    ).all()
    cats = _cats(db, user_id)
    rates = currencies.for_user(db, user_id)
    agg: dict[int | None, Total] = defaultdict(lambda: Total(rates))
    counts: dict[int | None, int] = defaultdict(int)
    for cat_id, currency, day, total, count in rows:
        cat = top_category(cats, cat_id) if depth == "top" else cats.get(cat_id) if cat_id else None
        k = cat.id if cat else None
        agg[k].add(Decimal(total), currency, day)
        counts[k] += count
    grand = sum((v.value for v in agg.values()), Decimal(0))
    out = []
    for k, sums in sorted(agg.items(), key=lambda kv: kv[1].value, reverse=True):
        total = sums.value
        if not total and not sums.unconverted:  # everything came back
            continue
        cat = cats.get(k) if k else None
        out.append(
            {
                "category_id": k,
                "name": cat.name if cat else "Uncategorised",
                "color": cat.color if cat else "#94a3b8",
                "icon": cat.icon if cat else "circle-help",
                "total": str(total),
                "count": counts[k],
                "share": float(total / grand) if grand else 0.0,
                "unconverted": sums.unconverted,
            }
        )
    return out


def sankey(db: Session, user_id: int, start: date, end: date) -> dict[str, Any]:
    """Income sources → budget pool → expense categories (+ savings)."""
    # Income by subcategory (Salary, Refunds, ...): one "Income" bar would say nothing.
    income = category_breakdown(db, user_id, start, end, "income", depth="leaf")
    expense = category_breakdown(db, user_id, start, end, "expense")
    nodes: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []

    def node(name: str, color: str, kind: str) -> int:
        nodes.append({"name": name, "color": color, "kind": kind})
        return len(nodes) - 1

    unconverted = sorted({c for r in (*income, *expense) for c in r["unconverted"]})
    income, expense = ([r for r in rows if Decimal(r["total"])] for rows in (income, expense))
    pool = node("Budget", "#6366f1", "pool")
    total_in = Decimal(0)
    for row in income:
        i = node(row["name"], row["color"], "income")
        links.append({"source": i, "target": pool, "value": row["total"]})
        total_in += Decimal(row["total"])
    total_out = sum((Decimal(r["total"]) for r in expense), Decimal(0))
    # Fold slivers (< 2.5 % of spending) into one "Other" flow so every band stays readable.
    small = [r for r in expense if Decimal(r["total"]) < total_out * Decimal("0.025")]
    if len(small) < 2:
        small = []
    for row in expense:
        if row in small:
            continue
        e = node(row["name"], row["color"], "expense")
        links.append({"source": pool, "target": e, "value": row["total"]})
    if small:
        rest = sum((Decimal(r["total"]) for r in small), Decimal(0))
        o = node(f"Other ({len(small)})", "#94a3b8", "expense")
        links.append({"source": pool, "target": o, "value": str(rest)})
    if total_in > total_out:
        s = node("Saved", "#10b981", "savings")
        links.append({"source": pool, "target": s, "value": str(total_in - total_out)})
    elif total_out > total_in:
        d = node("From savings", "#f43f5e", "deficit")
        links.insert(0, {"source": d, "target": pool, "value": str(total_out - total_in)})
    return {"nodes": nodes, "links": links, "unconverted": unconverted}


def top_payees(db: Session, user_id: int, start: date, end: date, limit: int = 10):
    dst = aliased(Account)
    rows = db.execute(
        select(
            dst.id,
            dst.name,
            Transaction.currency,
            Transaction.date,
            func.sum(ledger.net_amount()),
            func.count(),
        )
        .join(dst, dst.id == Transaction.destination_id)
        .where(
            Transaction.user_id == user_id,
            ledger.not_a_refund(),
            Transaction.type == TransactionType.WITHDRAWAL,
            Transaction.date >= start,
            Transaction.date <= end,
        )
        .group_by(dst.id, dst.name, Transaction.currency, Transaction.date)
    ).all()
    rates = currencies.for_user(db, user_id)
    names: dict[int, str] = {}
    totals: dict[int, Total] = defaultdict(lambda: Total(rates))
    counts: dict[int, int] = defaultdict(int)
    for i, name, currency, day, total, count in rows:
        names[i] = name
        totals[i].add(Decimal(total), currency, day)
        counts[i] += count
    top = sorted(totals, key=lambda i: (-totals[i].value, names[i]))
    return [
        {
            "account_id": i,
            "name": names[i],
            "total": str(totals[i].value),
            "count": counts[i],
            "unconverted": totals[i].unconverted,
        }
        for i in top
        if totals[i].value > 0 or totals[i].unconverted
    ][:limit]


def net_worth(
    accounts: dict[int, Account], balances: dict[int, Decimal], rates: currencies.Rates, day: date
) -> Total:
    total = Total(rates)
    for account in accounts.values():
        if account.include_in_net_worth and account.id in balances:
            total.add(balances[account.id], account.currency, day)
    return total


def net_worth_history(db: Session, user_id: int, months: int = 12, today: date | None = None):
    """Net worth at each month end for the last `months` months, plus today."""
    from tallied.domain.planning import add_months

    today = today or date.today()
    accts = {
        a.id: a
        for a in db.scalars(
            select(Account).where(Account.user_id == user_id, Account.type.in_(OWN_ACCOUNT_TYPES))
        )
    }
    first_of_month = today.replace(day=1)
    days = [add_months(first_of_month, -i + 1) - timedelta(days=1) for i in range(months, 0, -1)]
    days.append(today)
    rates = currencies.for_user(db, user_id)
    points = []
    for d in days:
        missing: set[str] = set()
        total = net_worth(accts, holdings.values(db, user_id, at=d, unconverted=missing), rates, d)
        points.append(
            {
                "date": d.isoformat(),
                "net_worth": str(total.value),
                "unconverted": sorted({*total.unconverted, *missing}),
            }
        )
    return points


def upcoming(db: Session, user_id: int, days: int = 30, today: date | None = None):
    today = today or date.today()
    horizon = today + timedelta(days=days)
    out = []
    for s in db.scalars(
        select(Subscription).where(
            Subscription.user_id == user_id,
            Subscription.status.in_((SubscriptionStatus.ACTIVE, SubscriptionStatus.DETECTED)),
            Subscription.next_date.is_not(None),
        )
    ):
        d = s.next_date
        assert d is not None
        while d < today:
            d = add_interval(d, s.interval)
        while d <= horizon:
            out.append(
                {
                    "date": d.isoformat(),
                    "name": s.name,
                    "amount": str((Decimal(s.amount_min) + Decimal(s.amount_max)) / 2),
                    "currency": s.currency,
                    "subscription_id": s.id,
                    "status": s.status.value,
                }
            )
            d = add_interval(d, s.interval)
    return sorted(out, key=lambda r: r["date"])


def forecast(db: Session, user_id: int, days: int = 90, today: date | None = None):
    """Projected total balance of own accounts (without depots) per day.

    Known recurring payments (subscriptions) are placed on their due dates; typical income
    (median monthly deposits, on the usual day) and variable spending (average daily
    spending outside subscriptions over the last 90 days) are spread over the horizon.
    """
    today = today or date.today()
    accts = {
        a.id: a
        for a in db.scalars(
            select(Account).where(Account.user_id == user_id, Account.type.in_(OWN_ACCOUNT_TYPES))
        )
    }
    rates = currencies.for_user(db, user_id)
    unconverted: set[str] = set()
    # Depots aren't spendable cash; their value swings with the market.
    cash = {
        k: v
        for k, v in ledger.balances(db, user_id, at=today, unconverted=unconverted).items()
        if accts[k].role != AccountRole.DEPOT
    }
    balance = net_worth(accts, cash, rates, today)
    unconverted.update(balance.unconverted)
    start_balance = balance.value

    def by_type(typ: TransactionType, *conds: Any) -> list[tuple[str, date, Decimal]]:
        """(currency, day, amount) of the bookings that count as income or spending."""
        rows = db.execute(
            select(Transaction.currency, Transaction.date, func.sum(ledger.net_amount()))
            .where(
                Transaction.user_id == user_id,
                ledger.not_a_refund(),
                Transaction.type == typ,
                *conds,
            )
            .group_by(Transaction.currency, Transaction.date)
        ).all()
        return [(currency, day, Decimal(amount)) for currency, day, amount in rows]

    def total(rows: list[tuple[str, date, Decimal]]) -> Decimal:
        out = Total(rates)
        for currency, day, amount in rows:
            out.add(amount, currency, day)
        unconverted.update(out.unconverted)
        return out.value

    since = today - timedelta(days=90)
    variable = total(
        by_type(
            TransactionType.WITHDRAWAL,
            Transaction.date > since,
            Transaction.date <= today,
            Transaction.subscription_id.is_(None),
        )
    )
    daily_variable = variable / 90

    # Income: deposits per month over the last 3 full months.
    income: dict[tuple[int, int], list[tuple[str, date, Decimal]]] = defaultdict(list)
    for row in by_type(
        TransactionType.DEPOSIT,
        Transaction.date >= today.replace(day=1) - timedelta(days=92),
        Transaction.date < today.replace(day=1),
    ):
        income[row[1].year, row[1].month].append(row)
    months = sorted(total(rows) for rows in income.values())
    first_days = sorted(min(day.day for _, day, _ in rows) for rows in income.values())
    monthly_income = months[len(months) // 2] if months else Decimal(0)
    income_day = first_days[len(first_days) // 2] if first_days else 1
    received_this_month = total(
        by_type(
            TransactionType.DEPOSIT,
            Transaction.date >= today.replace(day=1),
            Transaction.date <= today,
        )
    )
    events: dict[date, Decimal] = defaultdict(Decimal)
    for item in upcoming(db, user_id, days, today):
        d = date.fromisoformat(item["date"])
        if d > today:
            events[d] -= total([(item["currency"], today, Decimal(item["amount"]))])
    d = today + timedelta(days=1)
    while d <= today + timedelta(days=days):
        if d.day == min(income_day, 28):
            already = d.month == today.month and received_this_month >= monthly_income * Decimal(
                "0.8"
            )
            if not already:
                events[d] += monthly_income
        d += timedelta(days=1)

    points, bal = [], start_balance
    low, low_date = start_balance, today
    for i in range(days + 1):
        day = today + timedelta(days=i)
        if i:
            bal += events.get(day, Decimal(0)) - daily_variable
        if bal < low:
            low, low_date = bal, day
        spread = daily_variable * Decimal(i) ** Decimal("0.5") * 2
        points.append(
            {
                "date": day.isoformat(),
                "balance": str(bal.quantize(Decimal("0.01"))),
                "low": str((bal - spread).quantize(Decimal("0.01"))),
                "high": str((bal + spread).quantize(Decimal("0.01"))),
            }
        )
    return {
        "start_balance": str(start_balance),
        "daily_variable": str(daily_variable.quantize(Decimal("0.01"))),
        "monthly_income": str(monthly_income),
        "lowest": {"date": low_date.isoformat(), "balance": str(low.quantize(Decimal("0.01")))},
        "points": points,
        "unconverted": sorted(unconverted),
    }


def month_summary(db: Session, user_id: int, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    start = today.replace(day=1)
    prev_start = (start - timedelta(days=1)).replace(day=1)
    prev_same_day = min(today.day, ((start - timedelta(days=1)).day))
    rates = currencies.for_user(db, user_id)
    unconverted: set[str] = set()

    def sums(first: date, last: date) -> dict[TransactionType, Decimal]:
        rows = db.execute(
            select(
                Transaction.type,
                Transaction.currency,
                Transaction.date,
                func.sum(ledger.net_amount()),
            )
            .where(
                Transaction.user_id == user_id,
                ledger.not_a_refund(),
                Transaction.date >= first,
                Transaction.date <= last,
                Transaction.type.in_((TransactionType.WITHDRAWAL, TransactionType.DEPOSIT)),
            )
            .group_by(Transaction.type, Transaction.currency, Transaction.date)
        ).all()
        out: dict[TransactionType, Total] = defaultdict(lambda: Total(rates))
        for typ, currency, day, amount in rows:
            out[typ].add(Decimal(amount), currency, day)
        unconverted.update(c for t in out.values() for c in t.unconverted)
        return {typ: t.value for typ, t in out.items()}

    totals = sums(start, today)
    prev = sums(prev_start, prev_start.replace(day=prev_same_day))
    prev_full = sums(prev_start, start - timedelta(days=1))
    uncategorised = db.scalar(
        select(func.count()).where(
            Transaction.user_id == user_id,
            ledger.not_a_refund(),
            Transaction.category_id.is_(None),
            Transaction.type.in_((TransactionType.WITHDRAWAL, TransactionType.DEPOSIT)),
        )
    )
    return {
        "income": str(totals.get(TransactionType.DEPOSIT, Decimal(0))),
        "expense": str(totals.get(TransactionType.WITHDRAWAL, Decimal(0))),
        "prev_income": str(prev.get(TransactionType.DEPOSIT, Decimal(0))),
        "prev_expense": str(prev.get(TransactionType.WITHDRAWAL, Decimal(0))),
        # The whole previous month (prev_* above stop at today's day of the month).
        "prev_income_full": str(prev_full.get(TransactionType.DEPOSIT, Decimal(0))),
        "prev_expense_full": str(prev_full.get(TransactionType.WITHDRAWAL, Decimal(0))),
        "uncategorised": uncategorised or 0,
        "unconverted": sorted(unconverted),
    }
