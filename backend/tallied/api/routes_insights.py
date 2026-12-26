"""Dashboard, reports and forecast (read-only)."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from tallied.api.deps import Caller, require
from tallied.api.schemas import SplitOut
from tallied.db import get_db
from tallied.db.models import OWN_ACCOUNT_TYPES, Account, Budget, Transaction
from tallied.domain import currencies, holdings, insights, ledger
from tallied.domain.planning import budget_status

router = APIRouter(prefix="/api/insights", tags=["insights"])


def _range(start: date | None, end: date | None, default_days: int = 365) -> tuple[date, date]:
    end = end or date.today()
    return start or end - timedelta(days=default_days), end


@router.get("/dashboard")
def dashboard(caller: Caller = Depends(require("read")), db: Session = Depends(get_db)):
    uid = caller.user.id
    today = date.today()
    accounts = db.scalars(
        select(Account)
        .where(
            Account.user_id == uid, Account.type.in_(OWN_ACCOUNT_TYPES), Account.active.is_(True)
        )
        .order_by(Account.name)
    ).all()
    missing: set[str] = set()
    bal = holdings.values(db, uid, [a.id for a in accounts], unconverted=missing)
    rates = currencies.for_user(db, uid)
    net = insights.net_worth({a.id: a for a in accounts}, bal, rates, today)
    budgets = [
        {
            "id": b.id,
            "name": b.name,
            "color": b.color,
            "currency": b.currency,
            **{
                k: str(v) if not isinstance(v, float | list) else v
                for k, v in budget_status(db, b, today).items()
            },
        }
        for b in db.scalars(select(Budget).where(Budget.user_id == uid, Budget.active.is_(True)))
    ]
    recent = db.scalars(
        select(Transaction)
        .where(Transaction.user_id == uid)
        .options(*ledger.split_load())
        .order_by(Transaction.date.desc(), Transaction.group_id.desc(), Transaction.order)
        .limit(8)
    ).all()
    fc = insights.forecast(db, uid, 30, today)
    return {
        "currency": rates.main,
        "net_worth": str(net.value),
        # Currencies left out of the net worth, as there is no exchange rate for them.
        "unconverted": sorted({*net.unconverted, *missing}),
        "accounts": [
            {
                "id": a.id,
                "name": a.name,
                "type": a.type.value,
                "role": a.role.value if a.role else None,
                "balance": str(bal[a.id]),
                "color": a.color,
                "currency": a.currency,
            }
            for a in accounts
        ],
        "month": insights.month_summary(db, uid, today),
        "budgets": budgets,
        "upcoming": insights.upcoming(db, uid, 14, today),
        "forecast": {
            "lowest": fc["lowest"],
            "end": fc["points"][-1],
            "points": fc["points"][:: max(1, len(fc["points"]) // 30)],
        },
        "top_categories": insights.category_breakdown(db, uid, today.replace(day=1), today)[:6],
        "recent": [SplitOut.model_validate(t).model_dump(mode="json") for t in recent],
    }


@router.get("/currencies")
def currency_overview(caller: Caller = Depends(require("read")), db: Session = Depends(get_db)):
    """The exchange rates totals use (one unit in the main currency), currencies without one,
    and accounts with bookings in another currency than their own."""
    return currencies.overview(db, caller.user.id, date.today())


@router.get("/cash-flow")
def cash_flow(
    start: date | None = None,
    end: date | None = None,
    granularity: str = Query("month", pattern="^(day|week|month|quarter|year)$"),
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    s, e = _range(start, end)
    return insights.cash_flow(db, caller.user.id, s, e, granularity)


@router.get("/categories")
def categories(
    start: date | None = None,
    end: date | None = None,
    kind: str = Query("expense", pattern="^(expense|income)$"),
    depth: str = Query("top", pattern="^(top|all)$"),
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    s, e = _range(start, end, 30)
    return insights.category_breakdown(db, caller.user.id, s, e, kind, depth)


@router.get("/sankey")
def sankey(
    start: date | None = None,
    end: date | None = None,
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    s, e = _range(start, end, 30)
    return insights.sankey(db, caller.user.id, s, e)


@router.get("/payees")
def payees(
    start: date | None = None,
    end: date | None = None,
    limit: int = Query(10, le=100),
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    s, e = _range(start, end, 365)
    return insights.top_payees(db, caller.user.id, s, e, limit)


@router.get("/net-worth")
def net_worth(
    months: int = Query(12, ge=1, le=120),
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    return insights.net_worth_history(db, caller.user.id, months)


@router.get("/forecast")
def forecast(
    days: int = Query(90, ge=7, le=365),
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    return insights.forecast(db, caller.user.id, days)


@router.get("/upcoming")
def upcoming(
    days: int = Query(30, ge=1, le=365),
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    return insights.upcoming(db, caller.user.id, days)
