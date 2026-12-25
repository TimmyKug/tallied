"""Pending bookings a bank connection stopped listing, though they were never booked: a hotel
deposit that was released, or a payment booked at another amount under a new reference.

Only a complete fetch that covers the booking's day says anything about it, and banks often
drop a pending booking some days before they list the booked one (a weekend, say). So the
first fetch without it only notes the day; it is removed when it is still missing
``GRACE`` later. If the bank lists it again after all, the import simply brings it back."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from tallied import audit
from tallied.automation import transfers
from tallied.db.models import Account, RawRecord, Transaction
from tallied.domain import duplicates
from tallied.domain.duplicates import family

#: How long a pending booking must have been missing before it is removed.
GRACE = timedelta(days=3)
#: How far back a sync asks for the sake of old pending bookings. Below the 90 days after
#: which banks want a new approval.
LOOKBACK = timedelta(days=80)
#: Key in ``Transaction.extra``: the day of the first complete fetch without the booking.
UNLISTED = "unlisted_since"


def _pending(db: Session, account: Account, source: str) -> list[tuple[Transaction, date]]:
    """The account's pending bookings known only from this connection, with the bank's day.
    One entered by hand, or that a file or another account's statement lists too, isn't this
    connection's to judge."""
    records: dict[int, list[RawRecord]] = {}
    for raw in db.scalars(
        select(RawRecord)
        .join(Transaction, Transaction.id == RawRecord.transaction_id)
        .where(Transaction.user_id == account.user_id, Transaction.pending.is_(True))
        .order_by(RawRecord.id)
    ):
        assert raw.transaction_id is not None
        records.setdefault(raw.transaction_id, []).append(raw)
    out = []
    for tx_id, raws in records.items():
        if all(
            r.account_id == account.id
            and family(r.source) == family(source)
            and r.payload.get("pending")
            for r in raws
        ):
            tx = db.get(Transaction, tx_id)
            assert tx is not None
            out.append((tx, date.fromisoformat(raws[-1].payload["booking_date"])))
    return out


def fetch_start(db: Session, account: Account, source: str, start: date) -> date:
    """``start``, or earlier if a pending booking is older: only a fetch that covers its day
    can tell whether the bank still lists it."""
    days = [day for _tx, day in _pending(db, account, source)]
    return min(start, max(min(days, default=start), date.today() - LOOKBACK))


def _has_users_work(tx: Transaction) -> bool:
    """Whether removing the booking would lose more than a category or tags."""
    prov = tx.provenance or {}
    by_rule = str(prov.get("notes", {}).get("by", "")).startswith("rule:")
    return (
        bool((tx.notes or "").strip() and not by_rule)
        or len(tx.group.splits) > 1
        or tx.refund_of_id is not None
        or bool(tx.refunds)
        or (tx.linked_id is not None and bool(prov.get(transfers.FIELD, {}).get("locked")))
    )


def clear(db: Session, account: Account, source: str, hashes: list[str], since: date) -> int:
    """After a complete fetch of everything since ``since`` (``hashes``: the fetched entries),
    remove the pending bookings the bank has stopped listing. Returns how many."""
    today = date.today()
    listed = set(
        db.scalars(
            select(RawRecord.transaction_id).where(
                RawRecord.user_id == account.user_id, RawRecord.content_hash.in_(hashes)
            )
        )
    )
    removed = 0
    for tx, day in _pending(db, account, source):
        extra = dict(tx.extra or {})
        if tx.id in listed:
            if extra.pop(UNLISTED, None):
                tx.extra = extra
            continue
        if day < since or _has_users_work(tx):
            continue
        first = extra.get(UNLISTED)
        if first is None:
            tx.extra = {**extra, UNLISTED: today.isoformat()}
            continue
        if today - date.fromisoformat(first) < GRACE:
            continue
        group = tx.group
        audit.record(
            db,
            user_id=account.user_id,
            actor=f"import:{source}",
            action="delete",
            object_type="transaction_group",
            object_id=group.id,
            before=duplicates.snapshot(group),
            after={"reason": "pending booking the bank no longer lists", UNLISTED: first},
        )
        transfers.detach(db, tx)
        db.delete(group)
        db.flush()
        removed += 1
    return removed
