"""Book a group's entries, from the point of view of one member ("me").

The group is an own account. For each entry only what it changes between me and the others is
booked there:

- Someone else paid: my share is spending from the group's account.
- I paid: the bank already has the whole payment. The others' part goes into the group's
  account as a refund of that payment, so only my share counts as spent.
- Someone settled up: the bank already has that payment too. The group's entry is
  linked to it, which makes both a transfer.

If the bank's booking isn't found the entry is left out and reported, because booking it alone
would count income that never was; importing again later picks it up. With `paid_from` such
payments are booked in that account instead (cash).

An import is the whole group, so entries that were changed or deleted in the app since the
last one are taken back.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from tallied.automation import transfers
from tallied.automation.pipeline import process_new
from tallied.db.models import (
    OWN_ACCOUNT_TYPES,
    Account,
    ImportBatch,
    RawRecord,
    Transaction,
    TransactionGroup,
    TransactionType,
)
from tallied.domain import ledger
from tallied.domain.ledger import SplitSpec
from tallied.importers.base import ImportErrorMessage, json_safe
from tallied.importers.shared import INCOME, SETTLEMENT, SOURCES, SharedEntry, SharedGroup

#: The bank may book a payment before the day someone typed in, or some days after it.
DAYS_BEFORE, DAYS_AFTER = 3, 7

#: The apps' categories under the names Tallied starts with.
_CATEGORIES = {
    "dining out": "Eating out",
    "food and drink": "Eating out",
    "restaurants and bars": "Eating out",
    "hotel": "Leisure / Travel",
    "accommodation": "Leisure / Travel",
    "plane": "Leisure / Travel",
    "travel": "Leisure / Travel",
    "rent": "Housing / Rent",
    "rent and charges": "Housing / Rent",
    "electricity": "Housing / Utilities",
    "heat/gas": "Housing / Utilities",
    "water": "Housing / Utilities",
    "tv/phone/internet": "Housing / Internet & phone",
    "household supplies": "Shopping / Household",
    "furniture": "Housing / Furniture",
    "gas/fuel": "Transport / Fuel",
    "car": "Transport / Car",
    "taxi": "Transport / Taxi & rides",
    "bus/train": "Transport / Public transport",
    "transport": "Transport",
    "clothing": "Shopping / Clothing",
    "electronics": "Shopping / Electronics",
    "entertainment": "Leisure",
    "healthcare": "Health",
    "medical expenses": "Health",
}


@dataclass
class SharedStats:
    total: int = 0
    created: int = 0
    duplicates: int = 0
    transfers_matched: int = 0
    pending_replaced: int = 0
    linked: int = 0  # payments of mine that were found and reduced to my share
    removed: int = 0  # entries changed or deleted in the app since the last import
    not_found: list[dict[str, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {**self.__dict__, "errors": self.errors[:50]}


def group_account_ids(db: Session, user_id: int) -> set[int]:
    return {
        i
        for i in db.scalars(
            select(ImportBatch.account_id)
            .where(ImportBatch.user_id == user_id, ImportBatch.importer.in_(SOURCES))
            .distinct()
        )
        if i is not None
    }


def _hash(account: Account, me: str, e: SharedEntry, n: int) -> str:
    paid = str(e.paid.get(me, 0)) if e.paid is not None else None
    key = [f"shared:{account.id}", e.ref, str(e.net.get(me, 0)), paid, n]
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()


def _words(*texts: str | None) -> set[str]:
    return {w for t in texts for w in re.findall(r"[^\W\d_]{3,}", (t or "").lower())}


def _match(
    db: Session,
    user_id: int,
    wanted: list[tuple[int, SharedEntry, Decimal]],
    groups: set[int],
    rejected: set[tuple[int, int]],
) -> dict[int, Transaction]:
    """The bank's booking for each payment, by position. `wanted` amounts are signed as the
    bank sees them. Bookings sharing a word with the entry are given out first; if several
    payees fit equally well, none is taken rather than guessing. `rejected`: pairs of position
    and transaction ID that the user ruled out."""
    if not wanted:
        return {}
    days = [e.day for _, e, _ in wanted]
    own = select(Account.id).where(
        Account.user_id == user_id,
        Account.type.in_(OWN_ACCOUNT_TYPES),
        Account.id.not_in(groups),
    )
    rows = db.scalars(
        select(Transaction)
        .where(
            Transaction.user_id == user_id,
            Transaction.type.in_((TransactionType.WITHDRAWAL, TransactionType.DEPOSIT)),
            Transaction.pending.is_(False),
            Transaction.refund_of_id.is_(None),
            Transaction.amount.in_({abs(a) for _, _, a in wanted}),
            Transaction.date >= min(days) - timedelta(days=DAYS_BEFORE),
            Transaction.date <= max(days) + timedelta(days=DAYS_AFTER),
            Transaction.source_id.in_(own) | Transaction.destination_id.in_(own),
        )
        .options(
            selectinload(Transaction.source),
            selectinload(Transaction.destination),
            selectinload(Transaction.refunds),
            selectinload(Transaction.group).selectinload(TransactionGroup.splits),
        )
        .order_by(Transaction.date, Transaction.id)
    ).all()
    free = [t for t in rows if len(t.group.splits) == 1 and not t.refunds]
    pairs: list[tuple[tuple[bool, int], int, Transaction]] = []
    for i, e, amount in wanted:
        side = TransactionType.WITHDRAWAL if amount < 0 else TransactionType.DEPOSIT
        words = _words(e.title, *(e.net if e.kind == SETTLEMENT else ()))
        for t in free:
            late = (t.date - e.day).days
            if (
                (i, t.id) in rejected
                or t.type != side
                or Decimal(t.amount) != abs(amount)
                or t.currency != e.currency
                or not -DAYS_BEFORE <= late <= DAYS_AFTER
            ):
                continue
            known = words & _words(t.payee, t.counterparty_name, t.description)
            pairs.append(((not known, abs(late)), i, t))
    pairs.sort(key=lambda p: (p[0], p[1], p[2].id))
    out: dict[int, Transaction] = {}
    unclear: set[int] = set()
    used: set[int] = set()
    for score, i, t in pairs:
        if i in out or i in unclear or t.id in used:
            continue
        rivals = {x.payee for s, j, x in pairs if j == i and s == score and x.id not in used}
        if len(rivals) > 1:
            unclear.add(i)
            continue
        out[i] = t
        used.add(t.id)
    return out


def undo_records(db: Session, user_id: int, records: list[RawRecord]) -> int:
    """Take back what records of a shared-expense import did: bank bookings linked as
    transfers are ordinary again, and what the import booked itself is deleted, unless the
    bank has listed it since. Returns how many bookings were deleted."""
    deleted = 0
    for r in records:
        tx = db.get(Transaction, r.transaction_id) if r.transaction_id else None
        if tx is None:
            continue
        listed = db.scalar(
            select(RawRecord.id)
            .where(RawRecord.transaction_id == tx.id, RawRecord.source.not_in(SOURCES))
            .limit(1)
        )
        if listed is not None:
            continue
        other = db.get(Transaction, tx.linked_id) if tx.linked_id else None
        if other is not None:
            transfers.to_payment(db, other)
            other.provenance = {
                k: v for k, v in (other.provenance or {}).items() if k != transfers.FIELD
            }
        db.delete(tx.group)
        deleted += 1
    db.flush()
    db.execute(delete(RawRecord).where(RawRecord.id.in_([r.id for r in records])))
    return deleted


def import_group(
    db: Session,
    user_id: int,
    account: Account,
    group: SharedGroup,
    me: str,
    *,
    source: str,
    filename: str | None,
    paid_from: Account | None = None,
    rejected: Collection[tuple[str, int]] = (),
    notify: bool = True,
) -> tuple[ImportBatch, SharedStats, list[dict[str, Any]]]:
    """Import a group's entries. Also returns the plan: what was done with each new entry, for
    the preview, which runs this and rolls it back. `rejected`: the plan's entry IDs with the
    ID of a bank booking that isn't theirs."""
    mine = [e for e in group.entries if e.net.get(me)]
    stats = SharedStats(total=len(mine))
    seen: dict[str, int] = {}
    todo: dict[str, SharedEntry] = {}
    ids: dict[str, str] = {}  # the same for every account, unlike the hash
    for e in mine:
        n = seen[e.ref] = seen.get(e.ref, 0) + 1
        h = _hash(account, me, e, n)
        todo[h] = e
        ids[h] = hashlib.sha256(json.dumps([group.key, e.ref, n]).encode()).hexdigest()[:24]

    records = db.scalars(
        select(RawRecord).where(RawRecord.user_id == user_id, RawRecord.source == source)
    ).all()
    records = [r for r in records if r.payload.get("group_account") == account.id]
    known = {r.payload["entry"] for r in records if r.transaction_id is not None}
    last = db.scalar(
        select(ImportBatch)
        .where(ImportBatch.account_id == account.id, ImportBatch.importer.in_(SOURCES))
        .where(ImportBatch.status != "undone")
        .order_by(ImportBatch.id.desc())
        .limit(1)
    )
    # A new member changes the key of a Splitwise group, so shared entries count too.
    other_group = last is not None and (last.stats or {}).get("source_account") != group.key
    if other_group and known and not known & todo.keys():
        raise ImportErrorMessage(
            f"{account.name} already holds a different group; choose another account for this one"
        )
    # Changed or deleted in the app, or deleted in Tallied (then it is booked again).
    gone = [r for r in records if r.payload["entry"] not in todo or r.transaction_id is None]
    stats.removed = len({r.payload["entry"] for r in gone if r.payload["entry"] not in todo})
    plan: list[dict[str, Any]] = [
        {
            "id": key,
            "group": group.name,
            "action": "removed",
            "date": p["date"],
            "title": p["title"],
            "currency": p["currency"],
            "cost": p["cost"],
        }
        for key, p in {
            r.payload["entry"]: r.payload for r in gone if r.payload["entry"] not in todo
        }.items()
    ]
    undo_records(db, user_id, gone)
    stats.duplicates = len(known & todo.keys())
    for r in records:  # imported before the original data was kept
        e = todo.get(r.payload["entry"])
        if e is not None and r not in gone and r.payload.get("original") is None:
            r.payload = {**r.payload, "original": json_safe(e.original)}

    batch = ImportBatch(user_id=user_id, importer=source, account_id=account.id, filename=filename)
    db.add(batch)
    db.flush()

    new = [(h, e) for h, e in todo.items() if h not in known]
    wanted: list[tuple[int, SharedEntry, Decimal]] = []
    for i, (_, e) in enumerate(new):
        net = e.net[me]
        if e.kind == SETTLEMENT:
            wanted.append((i, e, -net))
        elif e.kind != INCOME and net > 0 and e.paid and e.paid.get(me):
            wanted.append((i, e, -e.paid[me]))
    groups = group_account_ids(db, user_id) | {account.id}
    no = {(i, tx) for i, (h, _) in enumerate(new) for entry, tx in rejected if entry == ids[h]}
    bank = _match(db, user_id, wanted, groups, no)

    def record(h: str, e: SharedEntry, tx: Transaction, where: Account, **more: Any) -> None:
        db.add(
            RawRecord(
                user_id=user_id,
                batch_id=batch.id,
                account_id=where.id,
                source=source,
                content_hash=hashlib.sha256(f"{h}:{where.id}".encode()).hexdigest(),
                payload={
                    "entry": h,
                    "group_account": account.id,
                    "date": e.day.isoformat(),
                    "title": e.title,
                    "cost": str(e.cost),
                    "currency": e.currency,
                    "net": {p: str(v) for p, v in e.net.items()},
                    "original": json_safe(e.original),
                    **more,
                },
                transaction_id=tx.id,
            )
        )

    def book(e: SharedEntry, amount: Decimal, where: Account, other: str, **kw: Any) -> Transaction:
        out = amount < 0
        category = _category(db, user_id, e)
        spec = SplitSpec(
            date=e.day,
            amount=abs(amount),
            currency=e.currency,
            description=e.title[:1000],
            source_id=where.id if out else kw.get("transfer"),
            destination_id=kw.get("transfer") if out else where.id,
            source_name=None if out else other,
            destination_name=other if out else None,
            counterparty_name=other[:300],
            category_id=category if out and "transfer" not in kw else None,
        )
        g = ledger.create_group(
            db, user_id, [spec], created_by=f"import:{source}", import_batch_id=batch.id
        )
        tx = g.splits[0]
        if tx.category_id:
            tx.provenance = {"category_id": {"by": f"import:{source}", "locked": False}}
        stats.created += 1
        return tx

    def planned(
        h: str, e: SharedEntry, action: str, mine: Decimal, tx: Transaction | None = None
    ) -> None:
        plan.append(
            {
                "id": ids[h],
                "group": group.name,
                "action": action,
                "date": e.day.isoformat(),
                "title": e.title,
                "currency": e.currency,
                "cost": str(e.cost),
                "mine": str(mine),
                "net": str(e.net[me]),
                "payer": e.payer,
                "bank": tx
                and {
                    "id": tx.id,
                    "date": tx.date.isoformat(),
                    "payee": tx.payee,
                    "account": (tx.source if ledger.is_own(tx.source) else tx.destination).name,
                },
            }
        )

    fresh: list[Transaction] = []
    can_pay = paid_from is not None and paid_from.currency == account.currency
    for i, (h, e) in enumerate(new):
        net = e.net[me]
        others = ", ".join(p for p in e.net if p != me)
        tx = bank.get(i)
        if e.kind == SETTLEMENT:
            if tx is not None:
                planned(h, e, "transfer", Decimal(0), tx)
                # Each account keeps its own booking, with its own day, linked to the other's.
                own = book(e, net, account, others)
                transfers.link(db, tx, own, by=f"import:{source}")
                record(h, e, own, account)
                stats.transfers_matched += 1
            elif can_pay and paid_from is not None:
                record(h, e, book(e, net, account, others, transfer=paid_from.id), account)
                planned(h, e, "paid_from", Decimal(0))
            else:
                planned(h, e, "missing", Decimal(0))
                stats.not_found.append(_missing(e, -net))
        elif e.kind == INCOME or net < 0:
            other = others if e.kind == INCOME else e.payer
            planned(h, e, "income" if e.kind == INCOME else "share", -net)
            tx = book(e, net, account, other)
            fresh.append(tx)
            record(h, e, tx, account)
        else:
            paid = (e.paid or {}).get(me)
            if tx is None and paid and can_pay and paid_from is not None:
                tx = book(e, -paid, paid_from, e.title or group.name)
                fresh.append(tx)
                record(h, e, tx, paid_from)
                planned(h, e, "paid_from", paid - net)
            elif tx is not None:
                stats.linked += 1
                planned(h, e, "linked", (paid or net) - net, tx)
            if tx is None:
                planned(h, e, "missing", (paid - net) if paid else Decimal(0))
                stats.not_found.append(_missing(e, -(paid or e.cost)))
                continue
            back = book(e, net, account, others)
            back.refund_of = tx
            db.flush()
            ledger.check_refunds(db, back)
            record(h, e, back, account)
    db.flush()
    process_new(db, user_id, fresh, notify=notify)
    batch.status = "done"
    # source_account and me: what to suggest next time.
    batch.stats = {**stats.as_dict(), "source_account": group.key, "me": me}
    batch.finished_at = datetime.now(UTC)
    db.flush()
    return batch, stats, plan


def _missing(e: SharedEntry, amount: Decimal) -> dict[str, str]:
    return {
        "date": e.day.isoformat(),
        "description": e.title,
        "amount": str(amount),
        "currency": e.currency,
    }


def _category(db: Session, user_id: int, e: SharedEntry) -> int | None:
    """The user's category for the app's, if there is one. None are created: the apps' lists
    are long and in the app's language."""
    for name in (e.category, _CATEGORIES.get(e.category.lower())):
        found = ledger.find_category(db, user_id, name) if name else None
        if found is not None:
            return found.id
    return None
