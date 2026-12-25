"""Subscription & contract detection from recurring payments.

Groups withdrawals by SEPA creditor ID + mandate ID (strongest signal: one direct-debit
mandate is one contract), otherwise by counterparty account. A group becomes a candidate
when its payments recur at a regular interval with a stable-ish amount.
"""

from __future__ import annotations

import itertools
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from tallied.db.models import (
    Subscription,
    SubscriptionStatus,
    Transaction,
    TransactionType,
)
from tallied.domain.planning import add_interval

# interval name → (nominal days, tolerance in days)
INTERVALS = {
    "week": (7, 2),
    "month": (30.44, 5),
    "quarter": (91.3, 10),
    "halfyear": (182.6, 15),
    "year": (365.25, 20),
}
LOOKBACK_DAYS = 800


@dataclass
class Candidate:
    key: str
    name: str
    interval: str
    currency: str
    amounts: list[Decimal]
    dates: list[date]
    counterparty_id: int | None
    creditor_id: str | None
    mandate_id: str | None
    category_id: int | None
    transaction_ids: list[int]

    @property
    def amount_min(self) -> Decimal:
        return min(self.amounts[-3:])

    @property
    def amount_max(self) -> Decimal:
        return max(self.amounts[-3:])

    @property
    def next_date(self) -> date:
        return add_interval(self.dates[-1], self.interval)


def _classify_interval(dates: list[date]) -> str | None:
    if len(dates) < 2:
        return None
    gaps = [(b - a).days for a, b in itertools.pairwise(dates)]
    med = statistics.median(gaps)
    for name, (days, tol) in INTERVALS.items():
        if abs(med - days) <= tol:
            # Most gaps must fit too (one skipped/early payment is tolerated).
            fitting = sum(1 for g in gaps if abs(g - days) <= tol or abs(g - 2 * days) <= tol)
            if fitting >= max(1, len(gaps) - 1):
                return name
    return None


def _stable(amounts: list[Decimal]) -> bool:
    recent = amounts[-4:]
    lo, hi = min(recent), max(recent)
    # Allow ±20 % variation (utilities, price changes) between recent payments.
    return hi <= lo * Decimal("1.2") + Decimal("1")


def find_candidates(db: Session, user_id: int, today: date | None = None) -> list[Candidate]:
    today = today or date.today()
    txs = db.scalars(
        select(Transaction)
        .where(
            Transaction.user_id == user_id,
            Transaction.type == TransactionType.WITHDRAWAL,
            Transaction.date >= today - timedelta(days=LOOKBACK_DAYS),
            Transaction.pending.is_(False),
        )
        .options(selectinload(Transaction.destination))
        .order_by(Transaction.date, Transaction.group_id, Transaction.order)
    ).all()
    groups: dict[str, list[Transaction]] = defaultdict(list)
    for tx in txs:
        if tx.creditor_id and tx.mandate_id:
            key = f"sepa:{tx.creditor_id}:{tx.mandate_id}"
        else:
            key = f"cp:{tx.destination_id}"
        key += f":{tx.currency}"  # amounts are compared
        groups[key].append(tx)

    out: list[Candidate] = []
    for key, items in groups.items():
        totals: dict[int, Decimal] = defaultdict(Decimal)
        parts: dict[int, list[int]] = defaultdict(list)
        for tx in items:
            totals[tx.group_id] += Decimal(tx.amount)
            parts[tx.group_id].append(tx.id)
        # One payment per day at most (multiple card payments at a shop aren't a contract).
        by_day: dict[date, Transaction] = {}
        for tx in items:
            by_day.setdefault(tx.date, tx)
        items = sorted(by_day.values(), key=lambda t: t.date)
        dates = [t.date for t in items]
        # A split payment counts as a whole: its parts share the group.
        amounts = [totals[t.group_id] for t in items]
        interval = _classify_interval(dates)
        if not interval:
            continue
        min_count = 2 if interval in ("year", "halfyear") else 3
        if len(items) < min_count or not _stable(amounts):
            continue
        # Still alive? Last payment within ~1.5 intervals.
        if (today - dates[-1]).days > INTERVALS[interval][0] * 1.5 + INTERVALS[interval][1]:
            continue
        # Many payments to the same shop at a regular-ish pace (groceries) aren't contracts:
        # require that the group isn't much denser than the interval.
        span_days = max(1, (dates[-1] - dates[0]).days)
        expected = span_days / INTERVALS[interval][0] + 1
        if len(items) > expected * 1.5 + 1:
            continue
        last = items[-1]
        out.append(
            Candidate(
                key=key,
                name=last.destination.name,
                interval=interval,
                currency=last.currency,
                amounts=amounts,
                dates=dates,
                counterparty_id=last.destination_id,
                creditor_id=last.creditor_id,
                mandate_id=last.mandate_id,
                category_id=last.category_id,
                transaction_ids=[i for t in items for i in parts[t.group_id]],
            )
        )
    return out


def _match_existing(db: Session, user_id: int, c: Candidate) -> Subscription | None:
    subs = db.scalars(select(Subscription).where(Subscription.user_id == user_id)).all()
    for s in subs:
        if c.mandate_id and s.mandate_id == c.mandate_id and s.creditor_id == c.creditor_id:
            return s
    for s in subs:
        if (
            not s.mandate_id
            and s.counterparty_id == c.counterparty_id
            and s.interval == c.interval
            and s.currency == c.currency
        ):
            return s
    return None


def detect_and_store(db: Session, user_id: int, today: date | None = None) -> list[Subscription]:
    """Create 'detected' subscriptions, update known ones, emit price-change events."""
    from tallied.notify.events import emit, fmt_money

    today = today or date.today()
    created: list[Subscription] = []
    for c in find_candidates(db, user_id, today):
        sub = _match_existing(db, user_id, c)
        evidence = {
            "count": len(c.dates),
            "last_amounts": [str(a) for a in c.amounts[-6:]],
            "first_date": c.dates[0].isoformat(),
        }
        if sub is None:
            sub = Subscription(
                user_id=user_id,
                name=c.name,
                status=SubscriptionStatus.DETECTED,
                counterparty_id=c.counterparty_id,
                creditor_id=c.creditor_id,
                mandate_id=c.mandate_id,
                interval=c.interval,
                currency=c.currency,
                amount_min=c.amount_min,
                amount_max=c.amount_max,
                last_date=c.dates[-1],
                next_date=c.next_date,
                category_id=c.category_id,
                evidence=evidence,
            )
            db.add(sub)
            db.flush()
            created.append(sub)
            emit(
                db,
                user_id,
                "subscription.detected",
                f"New subscription? {c.name}",
                f"{fmt_money(c.amounts[-1], c.currency)} every {c.interval}, "
                f"{len(c.dates)} payments so far",
                link=f"/subscriptions/{sub.id}",
                data={"subscription_id": sub.id},
            )
        else:
            if sub.status == SubscriptionStatus.DISMISSED:
                continue
            last_amount = c.amounts[-1]
            if (
                sub.last_date != c.dates[-1]
                and sub.status == SubscriptionStatus.ACTIVE
                and not (Decimal(sub.amount_min) <= last_amount <= Decimal(sub.amount_max))
            ):
                emit(
                    db,
                    user_id,
                    "subscription.price_change",
                    f"{sub.name}: price changed",
                    f"{fmt_money(Decimal(sub.amount_max), sub.currency)} → "
                    f"{fmt_money(last_amount, c.currency)}",
                    link=f"/subscriptions/{sub.id}",
                    data={"subscription_id": sub.id, "new_amount": str(last_amount)},
                )
                sub.amount_min = sub.amount_max = last_amount
                sub.currency = c.currency
            sub.last_date = c.dates[-1]
            sub.next_date = c.next_date
            sub.evidence = evidence
        # Link the payments to the subscription.
        db.query(Transaction).filter(
            Transaction.id.in_(c.transaction_ids), Transaction.subscription_id.is_(None)
        ).update({Transaction.subscription_id: sub.id}, synchronize_session=False)
    db.flush()
    return created


def monthly_cost(sub: Subscription) -> Decimal:
    from tallied.domain.planning import PER_MONTH

    avg = (Decimal(sub.amount_min) + Decimal(sub.amount_max)) / 2
    return (avg * PER_MONTH[sub.interval]).quantize(Decimal("0.01"))


def cancellation_deadline(sub: Subscription, today: date | None = None) -> date | None:
    """Last day to give notice that can still be met.

    Before the minimum term (contract_end) ends, that's contract_end minus the notice period.
    After it, the contract has renewed and can end at a payment date (German consumer
    contracts since 2022): the first one still reachable with the notice period."""
    if not sub.notice_period_days:
        return None
    today = today or date.today()
    if sub.contract_end and sub.contract_end - timedelta(days=sub.notice_period_days) >= today:
        return sub.contract_end - timedelta(days=sub.notice_period_days)
    end = sub.next_date
    if end and sub.interval:
        from tallied.domain.planning import add_interval

        # The first payment date that can still be reached with the notice period.
        for _ in range(60):
            if end - timedelta(days=sub.notice_period_days) >= today:
                break
            end = add_interval(end, sub.interval)
    if not end:
        return None
    return end - timedelta(days=sub.notice_period_days)
