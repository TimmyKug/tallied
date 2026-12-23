"""PayPal: the bank's PayPal debits are transfers to the PayPal account, not expenses.

PayPal reports a purchase paid from the bank as one booking, the purchase; that it took the
money from the bank appears only at the bank ("PayPal Europe", no shop). Counting both would
double the spending. So after each PayPal sync, the bank's imported debits to PayPal become
transfers into the PayPal account, and refunds PayPal passes on to the bank transfers out of
it. This runs only after a successful PayPal sync: were PayPal's bookings to stop coming, the
bank's debits stay expenses instead of vanishing from the spending.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from tallied.db.models import (
    OWN_ACCOUNT_TYPES,
    Account,
    ImportBatch,
    Transaction,
    TransactionGroup,
    TransactionType,
)
from tallied.domain import ledger

#: In ``Transaction.extra``: the PayPal account this bank booking was linked to. It stays
#: when the user changes the booking back, so that it isn't linked again.
MARK = "paypal_account_id"
#: Days between a purchase (or refund) at PayPal and its booking at the bank.
WINDOW = timedelta(days=10)


def is_paypal(aspsp_name: str) -> bool:
    return "paypal" in aspsp_name.lower()


def _names_paypal(tx: Transaction) -> bool:
    other = tx.destination if tx.type == TransactionType.WITHDRAWAL else tx.source
    return any(
        (name or "").strip().lower().startswith("paypal")
        for name in (tx.counterparty_name, other.name)
    )


def link_bank_bookings(db: Session, account: Account, paypal_ids: set[int]) -> int:
    """Turn the bank's PayPal bookings into transfers with ``account`` (one of the PayPal
    accounts ``paypal_ids``). Returns how many were linked."""
    # So that this sync's bookings are seen.
    db.flush()
    rows = list(
        db.scalars(
            select(Transaction)
            .join(TransactionGroup, TransactionGroup.id == Transaction.group_id)
            .where(
                Transaction.user_id == account.user_id,
                Transaction.currency == account.currency,
                Transaction.type.in_((TransactionType.WITHDRAWAL, TransactionType.DEPOSIT)),
                TransactionGroup.created_by.like("import:%"),
            )
            .options(
                selectinload(Transaction.source),
                selectinload(Transaction.destination),
                selectinload(Transaction.group).selectinload(TransactionGroup.splits),
            )
            .order_by(Transaction.date, Transaction.id)
        )
    )
    at_paypal = [t for t in rows if account.id in (t.source_id, t.destination_id)]
    if not at_paypal:
        return 0
    covered_from = at_paypal[0].date
    first_batch = _aligned_batch(db, account)
    aligned = [t.date for t in at_paypal if first_batch and t.group.import_batch_id == first_batch]

    used: set[int] = set()
    linked = 0
    correction = Decimal(0)
    for tx in rows:
        own = tx.source if tx.type == TransactionType.WITHDRAWAL else tx.destination
        if (
            own.type not in OWN_ACCOUNT_TYPES
            or own.id in paypal_ids
            or tx.pending
            or MARK in (tx.extra or {})
            or len(tx.group.splits) != 1  # split by the user: theirs to decide
            or tx.date < covered_from
            or not _names_paypal(tx)
        ):
            continue
        twin = _twin(tx, at_paypal, used)
        if twin is None and (
            # A refund PayPal kept as balance and paid out later can't be told from other
            # payouts: leave it to the user.
            tx.type == TransactionType.DEPOSIT
            # Possibly for a purchase from before PayPal's history: still the only record.
            or tx.date <= covered_from + WINDOW
        ):
            continue
        if twin is not None:
            used.add(twin.id)
            _hand_over(tx, twin)
        # The first sync set the opening balance so that the balance matched PayPal's without
        # these transfers. Take out what they now add for the bookings it covered.
        if (
            twin.group.import_batch_id == first_batch
            if twin is not None
            else bool(aligned) and aligned[0] <= tx.date <= aligned[-1]
        ):
            correction += tx.amount if tx.type == TransactionType.WITHDRAWAL else -tx.amount
        if tx.type == TransactionType.WITHDRAWAL:
            tx.destination = account
        else:
            tx.source = account
        tx.type = ledger.infer_type(tx.source, tx.destination)
        tx.extra = {**(tx.extra or {}), MARK: account.id}
        linked += 1
    if correction:
        account.opening_balance = Decimal(account.opening_balance or 0) - correction
    db.flush()
    return linked


def _aligned_batch(db: Session, account: Account) -> int | None:
    """The import whose sync set the opening balance: the account's first, if from here."""
    first = db.scalar(
        select(ImportBatch)
        .where(ImportBatch.account_id == account.id)
        .order_by(ImportBatch.id)
        .limit(1)
    )
    return first.id if first is not None and first.importer == "enablebanking" else None


def _twin(tx: Transaction, at_paypal: list[Transaction], used: set[int]) -> Transaction | None:
    """The purchase (or refund) at PayPal behind a bank booking: same amount and direction,
    shortly before it; the closest one."""
    found = [
        t
        for t in at_paypal
        if t.id not in used
        and t.type == tx.type
        and t.amount == tx.amount
        and tx.date - WINDOW <= t.date <= tx.date + timedelta(days=1)
    ]
    return min(found, key=lambda t: (abs((tx.date - t.date).days), t.id), default=None)


def _hand_over(tx: Transaction, twin: Transaction) -> None:
    """What the user or Tallied knew about the bank booking belongs to the purchase now."""
    mine = (tx.provenance or {}).get("category_id", {})
    theirs = (twin.provenance or {}).get("category_id", {})
    if tx.category_id is not None and mine.get("locked") and not theirs.get("locked"):
        twin.category_id = tx.category_id
        twin.provenance = {**(twin.provenance or {}), "category_id": mine}
    if tx.subscription_id is not None and twin.subscription_id is None:
        twin.subscription_id = tx.subscription_id
    tx.subscription_id = None
