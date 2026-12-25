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
from typing import Any

from sqlalchemy import and_, exists, false, func, or_, select
from sqlalchemy.orm import Session, aliased, selectinload

from tallied.db.models import (
    OWN_ACCOUNT_TYPES,
    Account,
    AccountType,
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


def make_transfer(db: Session, tx: Transaction, account: Account, by: str) -> None:
    """Make a payment (or money received) a transfer with ``account``; the direction stays.
    If the account's own statement already has the incoming side, the two are linked."""
    outgoing = tx.type == TransactionType.WITHDRAWAL
    mirror = _other_side(db, tx, account) if outgoing else None
    if mirror is None and _in_opening_balance(db, tx, account):
        delta = tx.amount if outgoing else -tx.amount
        account.opening_balance = Decimal(account.opening_balance or 0) - delta
        side = "destination" if outgoing else "source"
        tx.extra = {**(tx.extra or {}), FROM_OPENING: side}
    if outgoing:
        tx.destination = account
    else:
        tx.source = account
    tx.type = ledger.infer_type(tx.source, tx.destination)
    if mirror is not None:
        _to_transfer(mirror, tx.source, tx.destination)
        mirror.provenance = {**(mirror.provenance or {}), FIELD: {"by": by, "locked": False}}
        _connect(tx, mirror)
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


# --- both sides of a transfer -------------------------------------------------------------------
#
# Every account's statement lists its own booking of a transfer, with its own day and text.
# Both are kept and linked; each changes only its own account's balance (`Transaction.side`).
# If only one statement lists it, that booking counts for both accounts.

#: Sources that keep a transfer as one entry for both accounts: no second booking exists.
ONE_ENTRY = ("firefly",)
OTHER = {"source": "destination", "destination": "source"}


def _locked(tx: Transaction) -> bool:
    """The user chose this booking's accounts, or took its link away."""
    return bool((tx.provenance or {}).get(FIELD, {}).get("locked"))


def _account_id(tx: Transaction, side: str) -> int:
    return tx.source_id if side == "source" else tx.destination_id


def _connect(out: Transaction, into: Transaction) -> None:
    out.side, out.linked_id = "source", into.id
    into.side, into.linked_id = "destination", out.id


def _move_opening(tx: Transaction, new: Transaction) -> None:
    """The mark that a side came out of an opening balance belongs to that side's booking."""
    if (tx.extra or {}).get(FROM_OPENING) == new.side:
        tx.extra = {k: v for k, v in tx.extra.items() if k != FROM_OPENING}
        new.extra = {**(new.extra or {}), FROM_OPENING: new.side}


def add_side(
    db: Session, tx: Transaction, side: str, raw: RawRecord | None = None, **given: Any
) -> Transaction:
    """The other account's own booking of transfer ``tx``, as its statement has it."""
    p: dict[str, Any] = {**(raw.payload if raw is not None else {}), **given}
    group = TransactionGroup(
        user_id=tx.user_id,
        created_by=f"import:{raw.source}" if raw is not None else tx.group.created_by,
        import_batch_id=raw.batch_id if raw is not None else tx.group.import_batch_id,
    )
    text = (p.get("purpose") or "").strip() or p.get("booking_text") or p.get("counterparty_name")
    e2e = p.get("end_to_end_id")
    prov = (tx.provenance or {}).get(FIELD)
    value_date = p.get("value_date")
    new = Transaction(
        user_id=tx.user_id,
        type=TransactionType.TRANSFER,
        date=date.fromisoformat(str(p["booking_date"])) if p.get("booking_date") else tx.date,
        value_date=date.fromisoformat(str(value_date)) if value_date else None,
        amount=tx.amount,
        currency=tx.currency,
        description=(text or tx.description)[:1000],
        notes=p.get("notes") or "",
        pending=bool(p.get("pending")),
        reviewed=tx.reviewed,
        external_id=p.get("bank_reference"),
        end_to_end_id=e2e if e2e != "NOTPROVIDED" else None,
        mandate_id=p.get("mandate_id"),
        creditor_id=p.get("creditor_id"),
        counterparty_iban=ledger.normalize_iban(p.get("counterparty_iban")),
        counterparty_name=p.get("counterparty_name"),
        side=side,
        extra={
            k: v
            for k, v in {"booking_text": p.get("booking_text"), **(p.get("extra") or {})}.items()
            if v
        },
        provenance={FIELD: prov} if prov else {},
    )
    new.source, new.destination = tx.source, tx.destination
    new.tags = ledger.get_or_create_tags(db, tx.user_id, p.get("tags") or [])
    group.splits.append(new)
    db.add(group)
    db.flush()
    _connect(*((new, tx) if side == "source" else (tx, new)))
    _move_opening(tx, new)
    db.flush()
    return new


def separate(db: Session, tx: Transaction) -> Transaction | None:
    """Once the statements of both accounts list a transfer kept as one booking, give each
    account its own. Returns the new one."""
    if tx.type != TransactionType.TRANSFER or tx.linked_id is not None:
        return None
    db.flush()
    raws: dict[str, list[RawRecord]] = {"source": [], "destination": []}
    for raw in db.scalars(
        select(RawRecord).where(RawRecord.transaction_id == tx.id).order_by(RawRecord.id)
    ):
        for side, mine in raws.items():
            if raw.account_id == _account_id(tx, side):
                mine.append(raw)
    own = {s: [r for r in rs if r.source not in ONE_ENTRY] for s, rs in raws.items()}
    if tx.side is not None:
        away = OTHER[tx.side]
        if not raws[away]:
            return None
    elif own["source"] and own["destination"]:

        def fits(r: RawRecord) -> tuple:
            """The record ``tx`` shows: its day, its text, else the one that came first."""
            text = (r.payload.get("purpose") or "").strip()[:1000]
            same_day = r.payload.get("booking_date") == tx.date.isoformat()
            return (not same_day, text != tx.description, r.id)

        home = min(raws, key=lambda s: min(fits(r) for r in own[s]))
        away = OTHER[home]
    else:
        return None
    records = own[away] or raws[away]
    booked = [r for r in records if not r.payload.get("pending")]
    new = add_side(db, tx, away, (booked or records)[-1])
    for raw in raws[away]:
        raw.transaction_id = new.id
    db.flush()
    return new


def counterpart(db: Session, tx: Transaction) -> Transaction | None:
    """For a transfer just imported from one statement: the other account's own booking of
    it, if that is there already as money received (or paid) that named no account."""
    if tx.type != TransactionType.TRANSFER or tx.linked_id is not None or tx.side is not None:
        return None
    outgoing = db.scalar(
        select(RawRecord.id)
        .where(RawRecord.transaction_id == tx.id, RawRecord.account_id == tx.source_id)
        .limit(1)
    )
    account = tx.destination if outgoing is not None else tx.source
    found = _other_side(db, tx, account, incoming=outgoing is not None)
    if found is None:
        return None
    # An own IBAN on it that isn't this transfer's names another account.
    mine = tx.source if outgoing is not None else tx.destination
    if found.counterparty_iban and mine.iban and found.counterparty_iban != mine.iban:
        return None
    _to_transfer(found, tx.source, tx.destination)
    _connect(*((tx, found) if outgoing is not None else (found, tx)))
    db.flush()
    return found


def _to_transfer(tx: Transaction, source: Account, destination: Account) -> None:
    tx.source, tx.destination = source, destination
    tx.type = ledger.infer_type(source, destination)
    if not (tx.provenance or {}).get("category_id", {}).get("locked"):
        tx.category_id = None  # it was income or spending until now


def unlink(db: Session, tx: Transaction, by: str = "user") -> None:
    """Undo a link: money out and money in that have nothing to do with each other. Balances
    stay, and neither is made a transfer automatically again."""
    other = db.get(Transaction, tx.linked_id) if tx.linked_id else None
    if other is None:
        raise ledger.LedgerError("this isn't linked to another transaction")
    for t in (tx, other):
        to_payment(db, t)
        t.provenance = {**(t.provenance or {}), FIELD: {"by": by, "locked": True}}
    db.flush()


def to_payment(db: Session, tx: Transaction) -> None:
    """One account's own booking of a transfer, as ordinary spending or income instead."""
    out = tx.side == "source"
    far = tx.destination if out else tx.source
    cp = ledger.get_or_create_counterparty(
        db,
        tx.user_id,
        AccountType.EXPENSE if out else AccountType.REVENUE,
        tx.counterparty_name or far.name,
    )
    if out:
        tx.destination = cp
    else:
        tx.source = cp
    tx.type = ledger.infer_type(tx.source, tx.destination)
    tx.side = tx.linked_id = None


def detach(db: Session, tx: Transaction) -> None:
    """Before an import that brought ``tx`` is undone: the other booking is the only record
    of the transfer again, so it counts for both accounts."""
    other = db.get(Transaction, tx.linked_id) if tx.linked_id else None
    if other is None:
        return
    mark = (tx.extra or {}).get(FROM_OPENING)
    if mark:
        other.extra = {**(other.extra or {}), FROM_OPENING: mark}
    other.side = other.linked_id = None
    tx.linked_id = None
    db.flush()


def _sides(tx: Transaction) -> set[str]:
    """The sides of a transfer this booking can be."""
    if tx.type == TransactionType.WITHDRAWAL:
        return {"source"}
    if tx.type == TransactionType.DEPOSIT:
        return {"destination"}
    if tx.type == TransactionType.TRANSFER:
        return {tx.side} if tx.side else {"source", "destination"}
    return set()


def link(db: Session, one: Transaction, two: Transaction, by: str = "user") -> None:
    """Link money that left one own account to the money that arrived in another, as chosen by
    hand. The amounts may differ (fees, currencies): each account keeps its own."""
    if one.id == two.id:
        raise ledger.LedgerError("choose another transaction")
    for t in (one, two):
        if t.linked_id is not None:
            raise ledger.LedgerError("one of these is already linked; unlink it first")
        if len(t.group.splits) > 1:
            raise ledger.LedgerError("one of these is split; undo the split first")
        if t.refund_of_id is not None or t.refunds:
            raise ledger.LedgerError("one of these has a refund; remove the refund first")
    fits = [
        (out, into)
        for out, into in ((one, two), (two, one))
        if "source" in _sides(out)
        and "destination" in _sides(into)
        and ledger.is_own(out.source)
        and ledger.is_own(into.destination)
        and out.source_id != into.destination_id
        # The only record of a transfer with some other account can't be a side of this one.
        and (out.type != TransactionType.TRANSFER or out.destination_id == into.destination_id)
        and (into.type != TransactionType.TRANSFER or into.source_id == out.source_id)
    ]
    if not fits:
        raise ledger.LedgerError(
            "a transfer needs money that left one of your accounts and arrived in another"
        )
    # Two records of the same two accounts: the earlier one is the money leaving.
    out, into = min(fits, key=lambda f: f[0].date)
    for t, side in ((out, "source"), (into, "destination")):
        if (t.extra or {}).get(FROM_OPENING) == OTHER[side]:
            # It no longer supplies the other account, so that opening balance is whole again.
            account = t.destination if side == "source" else t.source
            back = Decimal(t.amount) if side == "source" else -Decimal(t.amount)
            account.opening_balance = Decimal(account.opening_balance or 0) + back
            t.extra = {k: v for k, v in t.extra.items() if k != FROM_OPENING}
    source, destination = out.source, into.destination
    for t in (out, into):
        _to_transfer(t, source, destination)
        t.provenance = {**(t.provenance or {}), FIELD: {"by": by, "locked": True}}
    _connect(out, into)
    db.flush()


def candidates(tx: Transaction) -> list[Any]:
    """SQL conditions for what ``link`` accepts as the other side of ``tx``."""
    if tx.linked_id is not None or len(tx.group.splits) > 1 or tx.refund_of_id or tx.refunds:
        return [false()]
    refund, part = aliased(Transaction), aliased(Transaction)
    options = []
    if "source" in _sides(tx):
        into = Transaction.destination_id
        only = [into == tx.destination_id] if tx.type == TransactionType.TRANSFER else []
        options += [
            and_(Transaction.type == TransactionType.DEPOSIT, into != tx.source_id, *only),
            and_(
                Transaction.type == TransactionType.TRANSFER,
                Transaction.source_id == tx.source_id,
                or_(Transaction.side.is_(None), Transaction.side == "destination"),
                *only,
            ),
        ]
    if "destination" in _sides(tx):
        out = Transaction.source_id
        only = [out == tx.source_id] if tx.type == TransactionType.TRANSFER else []
        options += [
            and_(Transaction.type == TransactionType.WITHDRAWAL, out != tx.destination_id, *only),
            and_(
                Transaction.type == TransactionType.TRANSFER,
                Transaction.destination_id == tx.destination_id,
                or_(Transaction.side.is_(None), Transaction.side == "source"),
                *only,
            ),
        ]
    return [
        Transaction.id != tx.id,
        Transaction.linked_id.is_(None),
        Transaction.refund_of_id.is_(None),
        ~exists(select(1).where(refund.refund_of_id == Transaction.id)),
        ~exists(select(1).where(part.group_id == Transaction.group_id, part.id != Transaction.id)),
        or_(*options) if options else false(),
    ]


def find_transfer(
    db: Session, account: Account, amount: Decimal, day: date, iban: str | None, taken: set[int]
) -> Transaction | None:
    """For a booking of ``account`` (signed amount) that names no own account: the transfer
    the other account's statement already told of. Its amount, direction and day must fit,
    and there must be just one."""
    incoming = amount > 0
    claimed = select(RawRecord.transaction_id).where(
        RawRecord.account_id == account.id, RawRecord.transaction_id.is_not(None)
    )
    far = Transaction.source_id if incoming else Transaction.destination_id
    found = [
        t
        for t in db.scalars(
            select(Transaction).where(
                Transaction.user_id == account.user_id,
                Transaction.type == TransactionType.TRANSFER,
                Transaction.linked_id.is_(None),
                Transaction.pending.is_(False),
                ledger.enters([account.id]) if incoming else ledger.leaves([account.id]),
                Transaction.amount == abs(amount),
                Transaction.date >= day - timedelta(days=MIRROR_DAYS),
                Transaction.date <= day + timedelta(days=MIRROR_DAYS),
                Transaction.id.not_in(claimed),
                exists(
                    select(1).where(
                        RawRecord.transaction_id == Transaction.id,
                        RawRecord.account_id == far,
                        RawRecord.source.not_in(ONE_ENTRY),
                    )
                ),
            )
        )
        if t.id not in taken and not made_by_rule(t)
    ]
    if len(found) != 1:
        return None
    other = found[0].source if incoming else found[0].destination
    iban = ledger.normalize_iban(iban)
    return None if iban and other.iban and iban != other.iban else found[0]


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
    side = ledger.leaves if tx.type == TransactionType.WITHDRAWAL else ledger.enters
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
            side([account.id]),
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


def _other_side(
    db: Session, tx: Transaction, account: Account, *, incoming: bool = True
) -> Transaction | None:
    """The booking on ``account``'s own statement for the money ``tx`` sent there (or, if not
    ``incoming``, took from there)."""
    found = db.scalars(
        select(Transaction)
        .join(TransactionGroup, TransactionGroup.id == Transaction.group_id)
        .where(
            Transaction.user_id == tx.user_id,
            Transaction.type
            == (TransactionType.DEPOSIT if incoming else TransactionType.WITHDRAWAL),
            (Transaction.destination_id if incoming else Transaction.source_id) == account.id,
            Transaction.pending.is_(False),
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
    payees = _payees(db, account) if incoming else set()
    found = [
        t
        for t in found
        if len(t.group.splits) == 1
        and not t.refunds
        and not _locked(t)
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
                Transaction.linked_id.is_(None),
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
