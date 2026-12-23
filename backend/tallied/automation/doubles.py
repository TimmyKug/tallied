"""Charged twice? Flags a new payment that matches a recent one to the same payee.

Import deduplication already drops the same booking seen twice (re-imports, overlaps
between FinTS and files). What's left are separate bookings: usually fine (two coffees),
sometimes a merchant or direct debit charged twice. Only recent payments of a noticeable
amount are checked, so a first import of years of history stays quiet.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from tallied.db.models import Transaction, TransactionType

#: Payments below this are too common to be worth a notification.
MIN_AMOUNT = Decimal("10")
#: Two bookings at most this many days apart count as "the same charge".
WINDOW_DAYS = 2
#: Only payments booked within this many days of today are checked.
RECENT_DAYS = 14


def find_double_charges(
    db: Session, user_id: int, txs: Iterable[Transaction], today: date | None = None
) -> list[tuple[Transaction, Transaction]]:
    """(new, earlier) pairs: same account, payee and amount, within ``WINDOW_DAYS``."""
    today = today or date.today()
    pairs: list[tuple[Transaction, Transaction]] = []
    seen: set[int] = set()
    for t in txs:
        if (
            t.type != TransactionType.WITHDRAWAL
            or t.pending
            or Decimal(t.amount) < MIN_AMOUNT
            or t.date < today - timedelta(days=RECENT_DAYS)
            or t.id in seen
        ):
            continue
        other = db.scalar(
            select(Transaction)
            .where(
                Transaction.user_id == user_id,
                Transaction.group_id != t.group_id,  # equal parts of one split are fine
                Transaction.type == TransactionType.WITHDRAWAL,
                Transaction.pending.is_(False),
                Transaction.source_id == t.source_id,
                Transaction.destination_id == t.destination_id,
                Transaction.amount == t.amount,
                Transaction.date >= t.date - timedelta(days=WINDOW_DAYS),
                Transaction.date <= t.date + timedelta(days=WINDOW_DAYS),
            )
            .order_by(Transaction.id)
            .limit(1)
        )
        if other is None:
            continue
        seen.update((t.id, other.id))
        pairs.append((t, other))
    return pairs
