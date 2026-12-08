"""Core bookkeeping: resolving accounts, creating transactions, computing balances."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from tallied.db.models import (
    OWN_ACCOUNT_TYPES,
    Account,
    AccountType,
    Category,
    Tag,
    Transaction,
    TransactionGroup,
    TransactionType,
)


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
    if len({s.type for s in group.splits}) > 1:
        raise LedgerError("all splits of a transaction must be of the same type")
    db.add(group)
    db.flush()
    return group


def load_group(db: Session, user_id: int, group_id: int) -> TransactionGroup | None:
    group = db.scalar(
        select(TransactionGroup)
        .where(TransactionGroup.id == group_id, TransactionGroup.user_id == user_id)
        .options(
            selectinload(TransactionGroup.splits).selectinload(Transaction.tags),
            selectinload(TransactionGroup.splits).selectinload(Transaction.source),
            selectinload(TransactionGroup.splits).selectinload(Transaction.destination),
            selectinload(TransactionGroup.splits).selectinload(Transaction.category),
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
) -> dict[int, Decimal]:
    """Balance per own account: opening balance + incoming - outgoing (up to `at`)."""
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
    incoming = db.execute(
        select(Transaction.destination_id, func.sum(Transaction.amount))
        .where(*conds, Transaction.destination_id.in_(ids))
        .group_by(Transaction.destination_id)
    ).all()
    outgoing = db.execute(
        select(Transaction.source_id, func.sum(Transaction.amount))
        .where(*conds, Transaction.source_id.in_(ids))
        .group_by(Transaction.source_id)
    ).all()
    for acct_id, total in incoming:
        result[acct_id] += Decimal(total)
    for acct_id, total in outgoing:
        result[acct_id] -= Decimal(total)
    return result


def signed_amount_for(account_ids: list[int]):
    """SQL expression: amount, positive when money enters one of `account_ids`."""
    return case(
        (Transaction.destination_id.in_(account_ids), Transaction.amount),
        (Transaction.source_id.in_(account_ids), -Transaction.amount),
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


def touching(account_id: int):
    return or_(Transaction.source_id == account_id, Transaction.destination_id == account_id)
