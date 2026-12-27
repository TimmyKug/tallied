"""Core bookkeeping: resolving accounts, creating transactions, computing balances."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, and_, case, func, or_, select, update
from sqlalchemy.orm import (
    Session,
    aliased,
    joinedload,
    load_only,
    object_session,
    selectinload,
)

from tallied.db.models import (
    OWN_ACCOUNT_TYPES,
    Account,
    AccountType,
    Category,
    ImportBatch,
    RawRecord,
    Tag,
    Transaction,
    TransactionGroup,
    TransactionType,
)
from tallied.domain import currencies
from tallied.domain.currency_codes import stated


class LedgerError(ValueError):
    """Invalid bookkeeping input (shown to the user as a 422)."""


_WS = re.compile(r"\s+")


def normalize_name(name: str) -> str:
    return _WS.sub(" ", name).strip()


_IBAN = re.compile(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}")


def normalize_iban(iban: str | None) -> str | None:
    """The IBAN without spaces, upper case; None if the value isn't shaped like one.

    Bank and app exports sometimes put other IDs in the IBAN column (e.g. a card payment's
    UUID), which must not end up as a payee's IBAN.
    """
    if not iban:
        return None
    iban = iban.replace(" ", "").upper()
    return iban if _IBAN.fullmatch(iban) else None


def change_currency(db: Session, account: Account, currency: str) -> None:
    """The account was in another currency than Tallied thought. Its own bookings in the old
    one were only assumed to be, so they change too; amounts stay as they are. Not a booking
    that stands for both accounts of a transfer, as it is also the other one's."""
    if currency == account.currency:
        return
    db.execute(
        update(Transaction)
        .where(
            Transaction.user_id == account.user_id,
            Transaction.currency == account.currency,
            touching(account.id),
            or_(Transaction.type != TransactionType.TRANSFER, Transaction.side.is_not(None)),
        )
        .values(currency=currency)
    )
    account.currency = currency


def settle_currency(db: Session, account: Account, used: Iterable[str | None]) -> None:
    """For an account without bookings whose bank doesn't say its currency: the one most of
    its first bookings are in (`used`)."""
    if found := Counter(c for code in used if (c := stated(code))).most_common(1):
        change_currency(db, account, found[0][0])


def is_own(account: Account) -> bool:
    return account.type in OWN_ACCOUNT_TYPES


def infer_type(source: Account, destination: Account) -> TransactionType:
    if source.id == destination.id:
        raise LedgerError("source and destination must differ")
    s_own, d_own = is_own(source), is_own(destination)
    if s_own and d_own:
        return TransactionType.TRANSFER
    if s_own and destination.type == AccountType.EXPENSE:
        return TransactionType.WITHDRAWAL
    if source.type == AccountType.REVENUE and d_own:
        return TransactionType.DEPOSIT
    raise LedgerError(
        f"money can't move from a {source.type.value} account to a {destination.type.value} account"
    )


# --- lookups that create on demand ----------------------------------------------------------


_NAME_WORD = re.compile(r"[a-z0-9äöüß]+")


def names_compatible(a: str, b: str) -> bool:
    """Two spellings of one payee ("STADTWERKE MUSTERSTADT" / "Stadtwerke Musterstadt GmbH")
    rather than two payees sharing a collection IBAN (Spotify and Uber via one provider)."""
    wa, wb = _NAME_WORD.findall(a.lower()), _NAME_WORD.findall(b.lower())
    if not wa or not wb:
        return True
    return (
        wa[0] == wb[0] or "".join(wa).startswith("".join(wb)) or "".join(wb).startswith("".join(wa))
    )


def find_counterparty(
    db: Session, user_id: int, kind: AccountType, name: str | None, iban: str | None = None
) -> Account | None:
    """Find an expense/revenue account by exact name or alias, else by IBAN.

    An IBAN match only counts when the names fit: payment providers collect for many
    merchants with one IBAN, and those must stay separate payees.
    """
    iban = normalize_iban(iban)
    if name:
        name = normalize_name(name)
        acct = db.scalar(
            select(Account).where(
                Account.user_id == user_id,
                Account.type == kind,
                func.lower(Account.name) == name.lower(),
            )
        )
        if acct:
            return acct
        # Aliases: small table per user, so a Python scan is fine.
        lowered = name.lower()
        for acct in db.scalars(
            select(Account).where(Account.user_id == user_id, Account.type == kind)
        ):
            if any(lowered == a.lower() for a in acct.aliases or []):
                return acct
    if iban:
        for acct in db.scalars(
            select(Account)
            .where(Account.user_id == user_id, Account.type == kind, Account.iban == iban)
            .order_by(Account.id)
        ):
            if not name or names_compatible(name, acct.name):
                return acct
    return None


def get_or_create_counterparty(
    db: Session, user_id: int, kind: AccountType, name: str | None, iban: str | None = None
) -> Account:
    acct = find_counterparty(db, user_id, kind, name, iban)
    if acct:
        if iban and not acct.iban:
            acct.iban = normalize_iban(iban)
        return acct
    display = normalize_name(name or "") or (normalize_iban(iban) or "(unknown)")
    acct = Account(user_id=user_id, type=kind, name=display[:200], iban=normalize_iban(iban))
    db.add(acct)
    db.flush()
    return acct


def find_own_account_by_iban(db: Session, user_id: int, iban: str | None) -> Account | None:
    iban = normalize_iban(iban)
    if not iban:
        return None
    return db.scalar(
        select(Account).where(
            Account.user_id == user_id,
            Account.iban == iban,
            Account.type.in_(OWN_ACCOUNT_TYPES),
        )
    )


def find_category(db: Session, user_id: int, name: str) -> Category | None:
    """The category get_or_create_category would return, or None if it would create one."""
    parts = [normalize_name(p) for p in name.split("/") if normalize_name(p)]
    cat: Category | None = None
    for part in parts[:2]:
        cat = db.scalar(
            select(Category).where(
                Category.user_id == user_id,
                func.lower(Category.name) == part.lower(),
                Category.parent_id == cat.id if cat else Category.parent_id.is_(None),
            )
        )
        if cat is None:
            return None
    return cat


def get_or_create_category(db: Session, user_id: int, name: str) -> Category:
    """`name` may be "Parent / Child"."""
    parts = [normalize_name(p) for p in name.split("/") if normalize_name(p)]
    if not parts:
        raise LedgerError("empty category name")
    parent: Category | None = None
    for part in parts[:2]:
        parent_cond = Category.parent_id == parent.id if parent else Category.parent_id.is_(None)
        stmt = select(Category).where(
            Category.user_id == user_id,
            func.lower(Category.name) == part.lower(),
            parent_cond,
        )
        cat = db.scalar(stmt)
        if not cat:
            cat = Category(user_id=user_id, name=part, parent_id=parent.id if parent else None)
            if parent is not None:  # a new subcategory looks like its parent
                from tallied.domain.defaults import CHILD_ICONS

                cat.icon = CHILD_ICONS.get(part, parent.icon)
                cat.color, cat.kind = parent.color, parent.kind
            db.add(cat)
            db.flush()
        parent = cat
    assert parent is not None
    return parent


def get_or_create_tags(db: Session, user_id: int, names: Iterable[str]) -> list[Tag]:
    out: list[Tag] = []
    for raw in names:
        name = normalize_name(raw)
        if not name:
            continue
        tag = db.scalar(
            select(Tag).where(Tag.user_id == user_id, func.lower(Tag.name) == name.lower())
        )
        if not tag:
            tag = Tag(user_id=user_id, name=name)
            db.add(tag)
            db.flush()
        if tag not in out:
            out.append(tag)
    return out


def get_account(db: Session, user_id: int, account_id: int) -> Account:
    acct = db.get(Account, account_id)
    if not acct or acct.user_id != user_id:
        raise LedgerError(f"account {account_id} not found")
    return acct


# --- creating transactions -----------------------------------------------------------------


@dataclass
class SplitSpec:
    """Input for one split. Accounts by ID, or a counterparty by name/IBAN."""

    date: date
    amount: Decimal
    description: str = ""
    source_id: int | None = None
    destination_id: int | None = None
    source_name: str | None = None
    destination_name: str | None = None
    counterparty_iban: str | None = None
    category_id: int | None = None
    category_name: str | None = None
    budget_id: int | None = None
    tags: list[str] = field(default_factory=list)
    notes: str = ""
    currency: str | None = None
    foreign_amount: Decimal | None = None
    foreign_currency: str | None = None
    value_date: date | None = None
    pending: bool = False
    external_id: str | None = None
    end_to_end_id: str | None = None
    mandate_id: str | None = None
    creditor_id: str | None = None
    counterparty_name: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def _resolve_side(
    db: Session,
    user_id: int,
    account_id: int | None,
    name: str | None,
    kind: AccountType,
    iban: str | None,
) -> Account:
    if account_id is not None:
        return get_account(db, user_id, account_id)
    own = find_own_account_by_iban(db, user_id, iban)
    if own:
        return own
    if not name and not iban:
        raise LedgerError("each split needs a source and a destination")
    return get_or_create_counterparty(db, user_id, kind, name, iban)


def build_split(db: Session, user_id: int, spec: SplitSpec, order: int = 0) -> Transaction:
    if spec.amount is None or Decimal(spec.amount) == 0:
        raise LedgerError("amount must not be zero")
    amount = Decimal(spec.amount)
    if amount < 0:
        raise LedgerError("amount must be positive; direction comes from source/destination")

    if spec.source_id is None and spec.destination_id is None:
        raise LedgerError("at least one side must be one of your accounts")
    # A named source is a revenue account (payer); a named destination an expense account.
    source = _resolve_side(
        db,
        user_id,
        spec.source_id,
        spec.source_name,
        AccountType.REVENUE,
        spec.counterparty_iban if spec.source_id is None else None,
    )
    destination = _resolve_side(
        db,
        user_id,
        spec.destination_id,
        spec.destination_name,
        AccountType.EXPENSE,
        spec.counterparty_iban if spec.destination_id is None else None,
    )
    tx_type = infer_type(source, destination)
    own = source if is_own(source) else destination

    category_id = spec.category_id
    if category_id is None and spec.category_name:
        category_id = get_or_create_category(db, user_id, spec.category_name).id
    elif category_id is not None:
        cat = db.get(Category, category_id)
        if not cat or cat.user_id != user_id:
            raise LedgerError(f"category {category_id} not found")

    tx = Transaction(
        user_id=user_id,
        order=order,
        type=tx_type,
        date=spec.date,
        value_date=spec.value_date,
        amount=amount,
        currency=spec.currency or own.currency,
        foreign_amount=spec.foreign_amount,
        foreign_currency=spec.foreign_currency,
        source_id=source.id,
        destination_id=destination.id,
        description=spec.description or "",
        notes=spec.notes or "",
        category_id=category_id,
        budget_id=spec.budget_id,
        pending=spec.pending,
        external_id=spec.external_id,
        end_to_end_id=spec.end_to_end_id,
        mandate_id=spec.mandate_id,
        creditor_id=spec.creditor_id,
        counterparty_iban=normalize_iban(spec.counterparty_iban),
        counterparty_name=spec.counterparty_name,
        extra=spec.extra or {},
        provenance={},
    )
    tx.source = source
    tx.destination = destination
    tx.tags = get_or_create_tags(db, user_id, spec.tags)
    return tx


def create_group(
    db: Session,
    user_id: int,
    splits: list[SplitSpec],
    *,
    title: str | None = None,
    created_by: str = "user",
    import_batch_id: int | None = None,
    lock_fields: bool = False,
) -> TransactionGroup:
    if not splits:
        raise LedgerError("a transaction needs at least one split")
    group = TransactionGroup(
        user_id=user_id, title=title, created_by=created_by, import_batch_id=import_batch_id
    )
    for i, spec in enumerate(splits):
        tx = build_split(db, user_id, spec, i)
        if lock_fields:
            # Values the user typed in are theirs: automation must not overwrite them.
            for f in ("category_id", "description", "notes", "budget_id"):
                if getattr(tx, f):
                    tx.provenance[f] = {"by": "user", "locked": True}
            if tx.tags:
                tx.provenance["tags"] = {"by": "user", "locked": True}
        group.splits.append(tx)
    if len(group.splits) > 1:
        _check_same_booking(group.splits)
    db.add(group)
    db.flush()
    return group


def _check_same_booking(splits: list[Transaction]) -> None:
    """Parts divide one real transaction, so they can't differ in what the bank booked."""
    if splits[0].type not in (TransactionType.WITHDRAWAL, TransactionType.DEPOSIT):
        raise LedgerError("only income and expenses can be split")
    if len({(s.type, s.date, s.source_id, s.destination_id, s.currency) for s in splits}) > 1:
        raise LedgerError("all parts of a transaction need the same date, accounts and currency")


def split_group(
    db: Session, group: TransactionGroup, parts: list[tuple[int | None, Decimal]]
) -> list[Transaction]:
    """Divide a transaction into `parts`: (ID of an existing part or None, amount).

    The parts must add up to the transaction, whose amount never changes. Existing parts not
    listed are removed; a single part undoes the split. Returns the parts in that order; new
    ones carry the bank's data but no category, tags or notes.
    """
    current = sorted(group.splits, key=lambda s: (s.order, s.id))
    first = current[0]
    _check_same_booking(current)
    if any(s.pending for s in current):
        raise LedgerError("this transaction is still pending; split it once it is booked")
    if not parts:
        raise LedgerError("a transaction needs at least one part")
    if any(amount <= 0 for _, amount in parts):
        raise LedgerError("every part needs an amount above zero")
    total = sum((Decimal(s.amount) for s in current), Decimal(0))
    given = sum((amount for _, amount in parts), Decimal(0))
    if given != total:
        raise LedgerError(f"the parts add up to {given:.2f}, but the transaction is {total:.2f}")
    if all(pid is None for pid, _ in parts):
        parts = [(first.id, parts[0][1]), *parts[1:]]
    by_id = {s.id: s for s in current}
    ids = [pid for pid, _ in parts if pid is not None]
    if len(set(ids)) != len(ids) or not set(ids) <= set(by_id):
        raise LedgerError("a part doesn't belong to this transaction")
    removed = [s for s in current if s.id not in ids]
    if any(s.refund_of_id or s.refunds for s in removed):
        raise LedgerError("a part with a refund can't be removed; remove the refund first")

    # The text of the whole transaction outlives the parts' own descriptions.
    if len(parts) > 1 and group.title is None:
        group.title = first.description
    # A foreign amount is divided in proportion; the last part takes the rounding.
    fx = [s.foreign_amount for s in current]
    fx_total = (
        sum((Decimal(f) for f in fx if f is not None), Decimal(0))
        if None not in fx and len({s.foreign_currency for s in current}) == 1
        else None
    )
    fx_left = fx_total
    out: list[Transaction] = []
    for i, (pid, amount) in enumerate(parts):
        tx = by_id[pid] if pid is not None else _new_part(first)
        tx.amount = amount
        tx.order = i
        if fx_total is not None and fx_left is not None:
            last = i == len(parts) - 1
            share = fx_left if last else (fx_total * amount / total).quantize(Decimal("0.01"))
            fx_left -= share
            tx.foreign_amount = share
        out.append(tx)
    for tx in out:
        check_refunds(db, tx)
    if removed:
        # Bank records point at a part; without one, the next import would book it again.
        keep = next(s for s in out if s.id is not None)
        db.execute(
            update(RawRecord)
            .where(RawRecord.transaction_id.in_([s.id for s in removed]))
            .values(transaction_id=keep.id)
        )
        for s in removed:
            group.splits.remove(s)
    if len(out) == 1 and group.title is not None:
        out[0].description = group.title
        group.title = None
    group.splits.extend(tx for tx in out if tx not in group.splits)
    db.flush()
    return out


def _new_part(tx: Transaction) -> Transaction:
    """Another part of `tx`'s booking: the bank's data, nothing the user or a rule added."""
    new = Transaction(
        **{
            f: getattr(tx, f)
            for f in (
                "user_id",
                "type",
                "date",
                "value_date",
                "currency",
                "foreign_currency",
                "description",
                "budget_id",
                "subscription_id",
                "pending",
                "reviewed",
                "external_id",
                "end_to_end_id",
                "mandate_id",
                "creditor_id",
                "counterparty_iban",
                "counterparty_name",
            )
        },
        extra={k: v for k, v in (tx.extra or {}).items() if k != "suggested_category_id"},
        provenance={},
    )
    new.source, new.destination = tx.source, tx.destination
    return new


# --- refunds -------------------------------------------------------------------------------


def refunded_amount() -> ColumnElement[Decimal]:
    """SQL: what came back for the expense in the current row."""
    r = aliased(Transaction)
    return (
        select(func.coalesce(func.sum(r.amount), 0))
        .where(r.refund_of_id == Transaction.id)
        .correlate(Transaction)
        .scalar_subquery()
    )


def net_amount() -> ColumnElement[Decimal]:
    """SQL: an expense less its refunds, for anything that adds up spending. Refunds
    themselves aren't income: use it with `not_a_refund()`. Balances use the real amount."""
    return Transaction.amount - refunded_amount()


def not_a_refund() -> ColumnElement[bool]:
    return Transaction.refund_of_id.is_(None)


def check_refunds(db: Session, tx: Transaction) -> None:
    """Refunds can't exceed the expense they belong to, seen from either side of the link."""
    expense = db.get(Transaction, tx.refund_of_id) if tx.refund_of_id else tx
    if expense is None or expense.id is None:
        return
    # One at a time, so two refunds entered at once can't both take what is left.
    db.execute(select(Transaction.id).where(Transaction.id == expense.id).with_for_update())
    refunds = db.scalars(select(Transaction).where(Transaction.refund_of_id == expense.id)).all()
    if not refunds:
        return
    if expense.type != TransactionType.WITHDRAWAL or any(
        r.type != TransactionType.DEPOSIT for r in refunds
    ):
        raise LedgerError("a refund is money that came in for an expense")
    if any(r.currency != expense.currency for r in refunds):
        raise LedgerError("a refund needs the same currency as the expense")
    back = sum((Decimal(r.amount) for r in refunds), Decimal(0))
    if back > Decimal(expense.amount):
        raise LedgerError(
            f"refunds of {back:.2f} are more than the expense of {Decimal(expense.amount):.2f}; "
            "split the incoming payment to use only part of it"
        )


def split_load() -> tuple[Any, ...]:
    """Loader options for everything the API shows of a part."""
    both = (selectinload(Transaction.source), selectinload(Transaction.destination))
    return (
        selectinload(Transaction.tags),
        *both,
        selectinload(Transaction.category),
        selectinload(Transaction.group)
        .selectinload(TransactionGroup.splits)
        .selectinload(Transaction.raw_records)
        .options(
            load_only(RawRecord.source, RawRecord.received_at),  # not the bank's data
            joinedload(RawRecord.batch).load_only(ImportBatch.filename),
        ),
        selectinload(Transaction.refund_of).options(*both),
        selectinload(Transaction.refunds).options(*both),
        selectinload(Transaction.linked).options(*both),
    )


def load_group(db: Session, user_id: int, group_id: int) -> TransactionGroup | None:
    group = db.scalar(
        select(TransactionGroup)
        .where(TransactionGroup.id == group_id, TransactionGroup.user_id == user_id)
        .options(
            selectinload(TransactionGroup.splits).options(*split_load()),
        )
        # Sessions don't expire on commit; refresh relationships changed via their FK columns.
        .execution_options(populate_existing=True)
    )
    return group


# --- balances ------------------------------------------------------------------------------


def balances(
    db: Session,
    user_id: int,
    account_ids: list[int] | None = None,
    at: date | None = None,
    include_pending: bool = True,
    unconverted: set[str] | None = None,
) -> dict[int, Decimal]:
    """Balance per own account: opening balance + incoming - outgoing (up to `at`), in the
    account's currency. Bookings in another one count at the rate of their day; those without
    a rate are left out, and their currency is added to `unconverted`."""
    accounts = db.scalars(
        select(Account).where(
            Account.user_id == user_id,
            Account.type.in_(OWN_ACCOUNT_TYPES),
            *([Account.id.in_(account_ids)] if account_ids else []),
        )
    ).all()
    result = {a.id: Decimal(a.opening_balance or 0) for a in accounts}
    if not result:
        return result
    ids = list(result)
    conds = [Transaction.user_id == user_id]
    if at:
        conds.append(Transaction.date <= at)
    if not include_pending:
        conds.append(Transaction.pending.is_(False))
    for acct_id, _, value in _moved(db, ids, conds, unconverted=unconverted):
        result[acct_id] += value
    return result


def daily_changes(db: Session, account: Account, start: date, end: date) -> dict[date, Decimal]:
    """What each day changed the account's balance by, as `balances` counts it."""
    conds = [
        Transaction.user_id == account.user_id,
        Transaction.date >= start,
        Transaction.date <= end,
    ]
    out: dict[date, Decimal] = {}
    for _, day, value in _moved(db, [account.id], conds, by_day=True):
        out[day] = out.get(day, Decimal(0)) + value
    return out


def _moved(
    db: Session,
    account_ids: list[int],
    conds: list[ColumnElement[bool]],
    *,
    by_day: bool = False,
    unconverted: set[str] | None = None,
) -> Iterable[tuple[int, date, Decimal]]:
    """(account, a day, change of its balance), added up in the database (per day if `by_day`)
    except for bookings in another currency than the account's: those come one by one,
    converted."""
    rates = currencies.shared(db)
    foreign = case((Transaction.currency != Account.currency, Transaction.id))  # else NULL
    for side, own, sign in (
        (enters, Transaction.destination_id, 1),
        (leaves, Transaction.source_id, -1),
    ):
        rows = db.execute(
            select(
                own,
                func.max(Transaction.date),
                func.sum(Transaction.amount),
                func.max(Transaction.currency),
                Account.currency,
            )
            .join(Account, Account.id == own)
            .where(*conds, side(account_ids))
            .group_by(own, Account.currency, foreign, *([Transaction.date] if by_day else []))
        ).all()
        for account_id, day, amount, booked, currency in rows:
            value = rates.booked(Decimal(amount), booked, day, currency)
            if value is not None:
                yield account_id, day, sign * value
            elif unconverted is not None:
                unconverted.add(booked)


def follow_bank(db: Session, account: Account, bank_balance: Decimal) -> None:
    """The bank converts bookings in other currencies at its own rate, Tallied at the public
    one. The opening balance takes the difference, so the balance stays the bank's."""
    if db.scalar(
        select(
            select(Transaction.id)
            .where(touching(account.id), Transaction.currency != account.currency)
            .exists()
        )
    ):
        ours = balances(db, account.user_id, [account.id], include_pending=False)[account.id]
        account.opening_balance = Decimal(account.opening_balance or 0) + bank_balance - ours
        db.flush()


@dataclass(frozen=True)
class InAccount:
    """What a booking in another currency than the account's counts for there. None: there is
    no exchange rate, so the balance is without it."""

    account_id: int
    account: str
    currency: str
    amount: Decimal | None
    group_total: Decimal | None


def in_accounts(tx: Transaction) -> list[InAccount]:
    """For each of the user's accounts whose balance the booking changes, unless that is in
    the booking's own currency."""
    db = object_session(tx)
    if db is None:
        return []
    rates = currencies.shared(db)
    out = []
    for side, account in (("source", tx.source), ("destination", tx.destination)):
        if not is_own(account) or tx.side not in (None, side) or account.currency == tx.currency:
            continue

        def value(t: Transaction, to: str = account.currency) -> Decimal | None:
            return rates.booked(Decimal(t.amount), t.currency, t.date, to)

        parts = [value(t) for t in tx.group.splits]
        known = [p for p in parts if p is not None]
        out.append(
            InAccount(
                account_id=account.id,
                account=account.name,
                currency=account.currency,
                amount=value(tx),
                group_total=sum(known, Decimal(0)) if len(known) == len(parts) else None,
            )
        )
    return out


def leaves(account_ids: list[int], tx: Any = Transaction) -> ColumnElement[bool]:
    """SQL: the booking takes money out of one of these accounts. The other account's own
    booking of the same transfer doesn't."""
    return and_(tx.source_id.in_(account_ids), or_(tx.side.is_(None), tx.side == "source"))


def enters(account_ids: list[int], tx: Any = Transaction) -> ColumnElement[bool]:
    """SQL: the booking brings money into one of these accounts."""
    return and_(
        tx.destination_id.in_(account_ids), or_(tx.side.is_(None), tx.side == "destination")
    )


def signed_amount_for(account_ids: list[int]):
    """SQL expression: amount, positive when money enters one of `account_ids`."""
    return case(
        (enters(account_ids), Transaction.amount),
        (leaves(account_ids), -Transaction.amount),
        else_=0,
    )


def own_account_ids(db: Session, user_id: int) -> list[int]:
    return list(
        db.scalars(
            select(Account.id).where(
                Account.user_id == user_id, Account.type.in_(OWN_ACCOUNT_TYPES)
            )
        )
    )


def touching(account_id: int) -> ColumnElement[bool]:
    """SQL: the account's own bookings, the ones that change its balance."""
    return or_(leaves([account_id]), enters([account_id]))


def naming(account_id: int) -> ColumnElement[bool]:
    """SQL: also the other account's bookings of transfers with it."""
    return or_(Transaction.source_id == account_id, Transaction.destination_id == account_id)
