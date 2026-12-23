"""Payments to your own accounts that the bank names only by the service ("PayPal Europe",
"Revolut**1234"): the rule action that makes them transfers, and the suggestion to add it.

Without an IBAN Tallied can't tell by itself that such a debit went to an account it also
knows, so the money would count as spent twice: at the bank, and again where it was spent.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, aliased, selectinload

from tallied.db.models import (
    OWN_ACCOUNT_TYPES,
    Account,
    ImportBatch,
    OpenBankingConnection,
    RawRecord,
    Rule,
    Transaction,
    TransactionGroup,
    TransactionType,
    User,
)
from tallied.domain import ledger

ACTION = "transfer_to_account"
#: Provenance key for a booking's accounts: set by a rule, locked when the user chose them.
FIELD = "accounts"
#: Key in ``Transaction.extra``: the side ("source" or "destination") whose account's opening
#: balance the transfer came out of, so that merging a duplicate can put it back.
FROM_OPENING = "from_opening_balance"
#: Days between the two sides of one transfer.
MIRROR_DAYS = 4
#: Days a bank may take to collect the money for a purchase.
FUNDING_DAYS = 10
#: Syncs that set a new account's opening balance so that it matches the bank's.
_ALIGNING = ("enablebanking", "fints", "traderepublic")
#: Suggest a rule from this many payments on.
MIN_PAYMENTS = 3
DISMISSED = "dismissed_transfer_suggestions"


# --- the action -------------------------------------------------------------------------------


def history_start(db: Session, account: Account) -> date | None:
    """From when on the account's own bookings are known. Earlier payments to it stay as they
    are: they are the only record of that spending. ``None`` = no limit (e.g. a cash account
    kept by hand)."""
    if account.opening_date:
        return account.opening_date
    return db.scalar(
        select(func.min(Transaction.date))
        .join(RawRecord, RawRecord.transaction_id == Transaction.id)
        .where(RawRecord.account_id == account.id)
    )


def can_transfer(tx: Transaction, account: Account, since: date | None) -> bool:
    return (
        account.user_id == tx.user_id
        and account.type in OWN_ACCOUNT_TYPES
        and tx.type in (TransactionType.WITHDRAWAL, TransactionType.DEPOSIT)
        and account.id not in (tx.source_id, tx.destination_id)
        and tx.currency == account.currency
        and len(tx.group.splits) == 1  # split by the user: theirs to decide
        and tx.refund_of_id is None  # as is what they linked as an expense and its refund
        and not tx.refunds
        and (since is None or tx.date >= since)
    )


def make_transfer(db: Session, tx: Transaction, account: Account) -> None:
    """Make a payment (or money received) a transfer with ``account``; the direction stays.
    If the account's own statement already has the incoming side, the two become one."""
    outgoing = tx.type == TransactionType.WITHDRAWAL
    mirror = _incoming_side(db, tx, account) if outgoing else None
    if mirror is not None:
        db.execute(
            update(RawRecord)
            .where(RawRecord.transaction_id == mirror.id)
            .values(transaction_id=tx.id)
        )
        db.delete(mirror.group)
    elif _in_opening_balance(db, tx, account):
        delta = tx.amount if outgoing else -tx.amount
        account.opening_balance = Decimal(account.opening_balance or 0) - delta
        side = "destination" if outgoing else "source"
        tx.extra = {**(tx.extra or {}), FROM_OPENING: side}
    if outgoing:
        tx.destination = account
    else:
        tx.source = account
    tx.type = ledger.infer_type(tx.source, tx.destination)
    db.flush()


def merge_transfers(keep: Transaction, drop: Transaction) -> None:
    """Before two copies of one transfer become one: if both supplied the same money, only
    one of them may have come out of the opening balance."""
    sides = [(t.extra or {}).get(FROM_OPENING) for t in (keep, drop)]
    side = sides[0] or sides[1]
    if side is None:
        return
    account = keep.source if side == "source" else keep.destination
    back = keep.amount if side == "destination" else -keep.amount
    account.opening_balance = Decimal(account.opening_balance or 0) + back
    if not all(sides):
        for t in (keep, drop):
            t.extra = {k: v for k, v in (t.extra or {}).items() if k != FROM_OPENING}


def _in_opening_balance(db: Session, tx: Transaction, account: Account) -> bool:
    """Whether the account's opening balance already makes up for this transfer.

    The first sync of an account sets the opening balance so that the result matches the
    bank's, with the money that came in missing. A transfer that supplies it later, for
    bookings of that sync, must come out of the opening balance again.
    """
    if not account.opening_date:
        return False
    first = db.scalar(
        select(ImportBatch)
        .where(ImportBatch.account_id == account.id)
        .order_by(ImportBatch.id)
        .limit(1)
    )
    if first is None or first.importer.split("-", 1)[0] not in _ALIGNING:
        return False
    # Decided by the purchase (or refund) behind it, where there is one: the bank may collect
    # the money after that sync, or the purchase may have reached Tallied later.
    side = (
        Transaction.source_id
        if tx.type == TransactionType.WITHDRAWAL
        else Transaction.destination_id
    )
    # The purchase may be split by now; the bank collects all of it.
    part = aliased(Transaction)
    whole = (
        select(func.sum(part.amount))
        .where(part.group_id == Transaction.group_id)
        .correlate(Transaction)
        .scalar_subquery()
    )
    batches = db.scalars(
        select(TransactionGroup.import_batch_id)
        .join(Transaction, Transaction.group_id == TransactionGroup.id)
        .where(
            side == account.id,
            whole == tx.amount,
            Transaction.date >= tx.date - timedelta(days=FUNDING_DAYS),
            Transaction.date <= tx.date + timedelta(days=1),
        )
        .order_by(Transaction.date.desc())
        .limit(1)
    ).all()
    if batches:
        return batches[0] == first.id
    return tx.date <= first.started_at.date()


def _payees(db: Session, account: Account) -> set[str]:
    """Whom the account paid: money coming back from them is a refund, not a top-up."""
    rows = db.execute(
        select(Transaction.counterparty_name, Account.name)
        .join(Account, Account.id == Transaction.destination_id)
        .where(Transaction.source_id == account.id)
        .distinct()
    )
    return {name.casefold() for row in rows for name in row if name}


def _incoming_side(db: Session, tx: Transaction, account: Account) -> Transaction | None:
    """The booking on ``account``'s own statement for the money ``tx`` sent there."""
    found = db.scalars(
        select(Transaction)
        .join(TransactionGroup, TransactionGroup.id == Transaction.group_id)
        .where(
            Transaction.user_id == tx.user_id,
            Transaction.type == TransactionType.DEPOSIT,
            Transaction.destination_id == account.id,
            Transaction.refund_of_id.is_(None),
            Transaction.amount == tx.amount,
            Transaction.date >= tx.date - timedelta(days=MIRROR_DAYS),
            Transaction.date <= tx.date + timedelta(days=MIRROR_DAYS),
            TransactionGroup.created_by.like("import:%"),
        )
        .options(selectinload(Transaction.group), selectinload(Transaction.source))
    ).all()
    if not found:
        return None
    payees = _payees(db, account)
    found = [
        t
        for t in found
        if len(t.group.splits) == 1
        and not {n.casefold() for n in (t.counterparty_name, t.source.name) if n} & payees
    ]
    return min(found, key=lambda t: (abs((t.date - tx.date).days), t.id), default=None)


def find_rule_transfer(
    db: Session,
    account: Account,
    amount: Decimal,
    day: date,
    name: str | None,
    paid_in_file: Collection[str],
    taken: set[int],
) -> Transaction | None:
    """For money arriving in an import of ``account``: the transfer a rule already made of the
    other side. ``paid_in_file``: whom the same import pays (their refunds don't count)."""
    claimed = select(RawRecord.transaction_id).where(
        RawRecord.account_id == account.id, RawRecord.transaction_id.is_not(None)
    )
    found = [
        t
        for t in db.scalars(
            select(Transaction).where(
                Transaction.user_id == account.user_id,
                Transaction.type == TransactionType.TRANSFER,
                Transaction.destination_id == account.id,
                Transaction.amount == amount,
                Transaction.date >= day - timedelta(days=MIRROR_DAYS),
                Transaction.date <= day + timedelta(days=MIRROR_DAYS),
                Transaction.id.not_in(claimed),
            )
        )
        if t.id not in taken and made_by_rule(t)
    ]
    if not found:
        return None
    if name and (name.casefold() in paid_in_file or name.casefold() in _payees(db, account)):
        return None
    return min(found, key=lambda t: (abs((t.date - day).days), t.id))


def made_by_rule(tx: Transaction) -> bool:
    by = (tx.provenance or {}).get(FIELD, {}).get("by") or ""
    return tx.type == TransactionType.TRANSFER and by.startswith("rule:")


# --- the suggestion ---------------------------------------------------------------------------


@dataclass
class Suggestion:
    account: Account
    payee: str
    count: int
    total: Decimal

    def rule(self) -> dict:
        return {
            "name": f"{self.payee} → transfer to {self.account.name}"[:200],
            "triggers": [
                {"field": "payee", "op": "contains", "value": self.payee},
                {"field": "type", "op": "equals", "value": "withdrawal"},
            ],
            "actions": [{"type": ACTION, "value": str(self.account.id)}],
        }


def _word(name: str | None) -> str:
    """The first word of a name, which is where services put theirs ("PAYPAL *SHOP")."""
    m = re.match(r"\W*([^\W_]+)", name or "")
    word = m.group(1) if m else ""
    return word if len(word) >= 4 and not word.isdigit() else ""


def suggestions(db: Session, user: User) -> list[Suggestion]:
    """Own accounts that other accounts keep paying by name, without a rule for it yet."""
    accounts = [
        a
        for a in db.scalars(
            select(Account).where(Account.user_id == user.id, Account.type.in_(OWN_ACCOUNT_TYPES))
        )
        if a.id not in ((user.settings or {}).get(DISMISSED) or [])
    ]
    handled = {
        str(action.get("value"))
        for actions in db.scalars(select(Rule.actions).where(Rule.user_id == user.id))
        for action in actions
        if action.get("type") == ACTION
    }
    words = {a.id: {_word(a.name).casefold()} for a in accounts}
    # An account keeps its bank's name even if it was renamed.
    for conn in db.scalars(
        select(OpenBankingConnection).where(OpenBankingConnection.user_id == user.id)
    ):
        for account_id in (conn.account_map or {}).values():
            if account_id in words:
                words[account_id].add(_word(conn.aspsp_name).casefold())
    targets = {
        a.id: (a, words[a.id] - {""}, history_start(db, a))
        for a in accounts
        if str(a.id) not in handled and words[a.id] - {""}
    }
    if not targets:
        return []
    every = {w for _, ws, _ in targets.values() for w in ws}
    txs = db.scalars(
        select(Transaction)
        .join(Account, Account.id == Transaction.destination_id)
        .where(
            Transaction.user_id == user.id,
            Transaction.type == TransactionType.WITHDRAWAL,
            or_(
                *(
                    col.icontains(w, autoescape=True)
                    for w in every
                    for col in (Transaction.counterparty_name, Account.name)
                )
            ),
        )
        .options(
            selectinload(Transaction.destination),
            selectinload(Transaction.refunds),
            selectinload(Transaction.group).selectinload(TransactionGroup.splits),
        )
        .order_by(Transaction.date.desc())
        .limit(5000)
    ).all()
    out = []
    for account, ws, since in targets.values():
        hits = [
            t
            for t in txs
            if _word(t.destination.name).casefold() in ws
            and not ws & words.get(t.source_id, set())  # the bank's own fees and the like
            and not (t.provenance or {}).get(FIELD, {}).get("locked")
            and can_transfer(t, account, since)
        ]
        if len(hits) >= MIN_PAYMENTS:
            out.append(
                Suggestion(
                    account,
                    _word(hits[0].destination.name),
                    len(hits),
                    sum((Decimal(t.amount) for t in hits), Decimal(0)),
                )
            )
    return out
