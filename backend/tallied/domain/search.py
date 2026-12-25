"""Search query language for transactions (Firefly-style).

Examples::

    rewe                         free text in description, payee, notes
    category:groceries           category name (or "Parent / Child"); category:none
    tag:tax  -tag:reimbursed     tags, "-" negates any term
    payee:"deutsche bahn"        counterparty account name
    account:checking             one of your accounts (name or ID)
    amount>50 amount<=100 amount:12.99
    date:2026-11  date:2026-11-03  date:2026-01-01..2026-03-31
    after:2026-01-01 before:2026-02-01
    type:withdrawal|deposit|transfer
    is:pending is:reviewed is:uncategorized is:split is:refund is:refunded
    is:linked                    a transfer whose other booking is known too
    has:notes has:tags has:attachment
    origin:connection origin:file origin:manual
                                 synced, imported from a file, or neither; also a kind of
                                 source (origin:finanzguru) or a file's or connection's name
    subscription:netflix  budget:food
"""

from __future__ import annotations

import calendar
import re
import shlex
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, false, func, not_, or_, select, true
from sqlalchemy.orm import aliased

from tallied.db.models import (
    Account,
    Budget,
    Category,
    ImportBatch,
    RawRecord,
    Subscription,
    Tag,
    Transaction,
    TransactionGroup,
    TransactionType,
    transaction_tags,
)
from tallied.domain.origins import CONNECTIONS


class SearchError(ValueError):
    pass


_TERM = re.compile(r"^(-?)([a-z_]+)(:|>=|<=|>|<)(.*)$", re.S)


@dataclass
class Term:
    negate: bool
    key: str | None
    op: str
    value: str


def tokenize(query: str) -> list[Term]:
    try:
        parts = shlex.split(query)
    except ValueError as e:
        raise SearchError(f"unbalanced quotes: {e}") from e
    terms: list[Term] = []
    for part in parts:
        m = _TERM.match(part)
        if m and m.group(2) in KEYS:
            terms.append(Term(m.group(1) == "-", m.group(2), m.group(3), m.group(4)))
        else:
            neg = part.startswith("-") and len(part) > 1
            terms.append(Term(neg, None, ":", part[1:] if neg else part))
    return terms


def _parse_date_range(value: str) -> tuple[date, date]:
    def one(v: str, end: bool) -> date:
        parts = v.split("-")
        try:
            if len(parts) == 1:
                y = int(parts[0])
                return date(y, 12, 31) if end else date(y, 1, 1)
            if len(parts) == 2:
                y, m = int(parts[0]), int(parts[1])
                return date(y, m, calendar.monthrange(y, m)[1]) if end else date(y, m, 1)
            return date.fromisoformat(v)
        except ValueError as e:
            raise SearchError(f"bad date {v!r} (use YYYY, YYYY-MM or YYYY-MM-DD)") from e

    if ".." in value:
        a, b = value.split("..", 1)
        return one(a, False) if a else date.min, one(b, True) if b else date.max
    return one(value, False), one(value, True)


def _decimal(v: str) -> Decimal:
    try:
        return Decimal(v.replace(",", "."))
    except InvalidOperation as e:
        raise SearchError(f"bad amount {v!r}") from e


def _like(v: str) -> str:
    return "%" + v.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _origin(v: str, user_id: int) -> ColumnElement[bool]:
    """Transactions by where they came from, as `TransactionGroup.origins` tells it."""

    def family(col: Any, *names: str) -> ColumnElement[bool]:
        return or_(*(or_(col == n, col.like(_like(n)[1:-1] + "-%")) for n in names))

    def listed(match: ColumnElement[bool] | None, created: ColumnElement[bool]) -> Any:
        part = aliased(Transaction)
        by_record = (
            select(part.group_id)
            .join(RawRecord, RawRecord.transaction_id == part.id)
            .outerjoin(ImportBatch, ImportBatch.id == RawRecord.batch_id)
            .where(part.user_id == user_id)
        )
        # Without records, what the transaction says of itself.
        by_itself = select(TransactionGroup.id).where(
            TransactionGroup.user_id == user_id,
            TransactionGroup.created_by.like("import:%"),
            created,
            TransactionGroup.id.not_in(by_record),
        )
        found = by_record if match is None else by_record.where(match)
        return or_(Transaction.group_id.in_(found), Transaction.group_id.in_(by_itself))

    source = func.substr(TransactionGroup.created_by, len("import:") + 1)
    v = v.lower()
    if v == "manual":
        return not_(listed(None, true()))
    if v == "connection":
        return listed(family(RawRecord.source, *CONNECTIONS), family(source, *CONNECTIONS))
    if v == "file":
        return listed(
            not_(family(RawRecord.source, *CONNECTIONS)), not_(family(source, *CONNECTIONS))
        )
    if not v:
        raise SearchError("origin: needs connection, file, manual or a name")
    return listed(
        or_(family(RawRecord.source, v), ImportBatch.filename.ilike(_like(v))), family(source, v)
    )


def _condition(term: Term, user_id: int) -> ColumnElement[bool]:
    key, op, v = term.key, term.op, term.value
    src = aliased(Account)
    if key is None:
        pattern = _like(v)
        payee = exists(
            select(1)
            .select_from(src)
            .where(
                or_(src.id == Transaction.source_id, src.id == Transaction.destination_id),
                src.name.ilike(pattern),
            )
        )
        return or_(
            Transaction.description.ilike(pattern),
            Transaction.notes.ilike(pattern),
            Transaction.counterparty_name.ilike(pattern),
            payee,
        )
    if key == "amount":
        amt = _decimal(v)
        if op == ":":  # a part, or the whole transaction it belongs to
            other = aliased(Transaction)
            whole = (
                select(func.sum(other.amount))
                .where(other.group_id == Transaction.group_id)
                .correlate(Transaction)
                .scalar_subquery()
            )
            return or_(Transaction.amount == amt, whole == amt)
        return {
            ">": Transaction.amount > amt,
            "<": Transaction.amount < amt,
            ">=": Transaction.amount >= amt,
            "<=": Transaction.amount <= amt,
        }[op]
    if op != ":":
        raise SearchError(f"{key} only supports ':'")
    if key == "date":
        a, b = _parse_date_range(v)
        return and_(Transaction.date >= a, Transaction.date <= b)
    if key == "after":
        return Transaction.date >= _parse_date_range(v)[0]
    if key == "before":
        return Transaction.date < _parse_date_range(v)[0]
    if key == "category":
        if v.lower() in ("none", "null", ""):
            return Transaction.category_id.is_(None)
        names = [p.strip().lower() for p in v.split("/") if p.strip()]
        parent = aliased(Category)
        cat_ids = select(Category.id).where(
            Category.user_id == user_id, func.lower(Category.name) == names[-1]
        )
        if len(names) > 1:
            cat_ids = cat_ids.join(parent, parent.id == Category.parent_id).where(
                func.lower(parent.name) == names[0]
            )
        # Matching a parent category also matches its children.
        child_ids = select(Category.id).where(Category.parent_id.in_(cat_ids))
        return or_(Transaction.category_id.in_(cat_ids), Transaction.category_id.in_(child_ids))
    if key == "tag":
        return exists(
            select(1)
            .select_from(transaction_tags.join(Tag, Tag.id == transaction_tags.c.tag_id))
            .where(
                transaction_tags.c.transaction_id == Transaction.id,
                func.lower(Tag.name) == v.lower(),
            )
        )
    if key in ("payee", "account"):
        cond = src.name.ilike(_like(v))
        if key == "account" and v.isdigit():
            cond = or_(cond, src.id == int(v))
        own_types = ("asset", "liability", "cash")
        type_cond = src.type.in_(own_types) if key == "account" else src.type.notin_(own_types)
        sides = [src.id == Transaction.source_id, src.id == Transaction.destination_id]
        if key == "account":  # not the other account's own booking of a transfer
            sides = [
                and_(c, or_(Transaction.side.is_(None), Transaction.side == side))
                for c, side in zip(sides, ("source", "destination"), strict=True)
            ]
        return exists(
            select(1)
            .select_from(src)
            .where(
                or_(*sides),
                type_cond,
                cond,
            )
        )
    if key == "type":
        try:
            return Transaction.type == TransactionType(v.lower())
        except ValueError as e:
            raise SearchError(f"unknown type {v!r}") from e
    if key == "is":
        # A refund counts with its expense, so it needs no category of its own.
        no_category = and_(Transaction.category_id.is_(None), Transaction.refund_of_id.is_(None))
        flags: dict[str, Any] = {
            "refund": Transaction.refund_of_id.is_not(None),
            "linked": Transaction.linked_id.is_not(None),
            "pending": Transaction.pending.is_(True),
            "reviewed": Transaction.reviewed.is_(True),
            "uncategorized": no_category,
            "uncategorised": no_category,
        }
        if v.lower() == "split":
            other = aliased(Transaction)
            return exists(
                select(1).where(other.group_id == Transaction.group_id, other.id != Transaction.id)
            )
        if v.lower() == "refunded":
            other = aliased(Transaction)
            return exists(select(1).where(other.refund_of_id == Transaction.id))
        if v.lower() not in flags:
            raise SearchError(f"unknown is:{v}")
        return flags[v.lower()]
    if key == "has":
        if v == "notes":
            return Transaction.notes != ""
        if v == "tags":
            return exists(select(1).where(transaction_tags.c.transaction_id == Transaction.id))
        if v == "category":
            return Transaction.category_id.is_not(None)
        if v == "attachment":
            return false()  # attachments arrive in a later milestone
        raise SearchError(f"unknown has:{v}")
    if key == "origin":
        return _origin(v, user_id)
    if key == "subscription":
        if v.isdigit():
            return Transaction.subscription_id == int(v)
        ids = select(Subscription.id).where(
            Subscription.user_id == user_id, Subscription.name.ilike(_like(v))
        )
        return Transaction.subscription_id.in_(ids)
    if key == "budget":
        ids = select(Budget.id).where(Budget.user_id == user_id, Budget.name.ilike(_like(v)))
        return Transaction.budget_id.in_(ids)
    if key == "id":
        return Transaction.id == int(v)
    raise SearchError(f"unknown filter {key!r}")


KEYS = {
    "amount",
    "date",
    "after",
    "before",
    "category",
    "tag",
    "payee",
    "account",
    "type",
    "is",
    "has",
    "origin",
    "subscription",
    "budget",
    "id",
}


def build_filter(query: str, user_id: int) -> ColumnElement[bool]:
    conds: list[ColumnElement[bool]] = []
    for term in tokenize(query or ""):
        c = _condition(term, user_id)
        # An empty field makes the condition NULL, and NOT NULL is NULL: count it as no match,
        # so excluding a word or category keeps the transactions without one.
        conds.append(not_(func.coalesce(c, false())) if term.negate else c)
    return and_(true(), *conds)
