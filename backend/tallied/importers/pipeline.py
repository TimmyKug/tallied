"""Turn importer entries into transactions: raw record → dedupe → transaction → automation."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from tallied.automation import transfers
from tallied.automation.pipeline import process_new
from tallied.db.models import (
    Account,
    ImportBatch,
    RawRecord,
    Transaction,
    TransactionGroup,
    TransactionType,
)
from tallied.domain import duplicates, ledger
from tallied.domain.currency_codes import stated
from tallied.domain.duplicates import family as _family
from tallied.domain.ledger import SplitSpec
from tallied.importers import unlisted
from tallied.importers.base import Entry, content_hashes


@dataclass
class ImportStats:
    total: int = 0
    created: int = 0
    duplicates: int = 0
    transfers_matched: int = 0
    pending_replaced: int = 0
    pending_removed: int = 0  # never booked, and the bank stopped listing them
    split: int = 0  # bookings divided into the parts the source had
    annotated: int = 0  # known bookings that got tags or a note from this import
    # Bookings known twice (from before, or dated differently) that this import merged.
    merged: int = 0
    # The account the entries are in now: another one if that was the same bank account.
    account_id: int | None = None
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "total": self.total,
            "created": self.created,
            "duplicates": self.duplicates,
            "transfers_matched": self.transfers_matched,
            "pending_replaced": self.pending_replaced,
            "pending_removed": self.pending_removed,
            "split": self.split,
            "annotated": self.annotated,
            "merged": self.merged,
            "errors": self.errors[:50],
        }


def _description(e: Entry) -> str:
    text = (e.purpose or "").strip()
    if not text:
        text = e.booking_text or e.counterparty_name or ""
    return text[:1000]


def _find_pending(db: Session, account: Account, e: Entry, listed: set[int]) -> Transaction | None:
    """A pending booking that this booked entry replaces (same amount, ±5 days): rather one
    the source has stopped listing as pending (not in ``listed``), then the nearest day."""
    amount = abs(Decimal(e.amount))
    side = ledger.leaves if e.amount < 0 else ledger.enters
    # A transfer only the other account's statement lists isn't this account's booking.
    record = aliased(RawRecord)
    records = select(1).where(record.transaction_id == Transaction.id)
    return db.scalar(
        select(Transaction)
        .where(
            Transaction.user_id == account.user_id,
            Transaction.pending.is_(True),
            side([account.id]),
            or_(
                Transaction.type != TransactionType.TRANSFER,
                ~exists(records),
                exists(records.where(record.account_id == account.id)),
            ),
            Transaction.amount == amount,
            Transaction.date >= e.booking_date - timedelta(days=5),
            Transaction.date <= e.booking_date + timedelta(days=5),
        )
        .order_by(
            Transaction.id.in_(listed),
            func.abs(Transaction.date - e.booking_date),
            Transaction.id,
        )
        .limit(1)
    )


def _find_transfer_mirror(
    db: Session, account: Account, other: Account, e: Entry, taken: set[int]
) -> Transaction | None:
    """The same transfer already imported from the other account's statement.

    Only transfers that no statement of *this* account has claimed yet qualify, so repeated
    transfers of the same amount (weekly top-ups, savings plans) each count once instead of
    all collapsing onto the first. The closest date wins.
    """
    amount = abs(Decimal(e.amount))
    src, dst = (account, other) if e.amount < 0 else (other, account)
    claimed = select(RawRecord.transaction_id).where(
        RawRecord.account_id == account.id, RawRecord.transaction_id.is_not(None)
    )
    candidates = db.scalars(
        select(Transaction).where(
            Transaction.user_id == account.user_id,
            Transaction.type == TransactionType.TRANSFER,
            Transaction.source_id == src.id,
            Transaction.destination_id == dst.id,
            Transaction.linked_id.is_(None),
            or_(
                Transaction.side.is_(None),
                Transaction.side == ("destination" if e.amount < 0 else "source"),
            ),
            Transaction.amount == amount,
            Transaction.date >= e.booking_date - timedelta(days=4),
            Transaction.date <= e.booking_date + timedelta(days=4),
            Transaction.id.not_in(claimed),
        )
    ).all()
    free = [t for t in candidates if t.id not in taken]
    free.sort(key=lambda t: (abs((t.date - e.booking_date).days), t.id))
    return free[0] if free else None


def _find_cross_source_duplicate(
    db: Session, account: Account, e: Entry, source: str, taken: set[int]
) -> Transaction | None:
    """The same booking, already imported from another kind of source.

    Bank sync and a CSV export of the same account describe one booking differently
    (purpose formatting, references), so their hashes differ. Match on what both agree
    on: the account, the signed amount, the booking date (±1 day) and the other party's
    IBAN when both have it. Only transactions that came from a different source and have
    no record from this source yet qualify, so genuine repeats (two coffees) stay two.
    """
    amount = abs(Decimal(e.amount))
    side = ledger.leaves if e.amount < 0 else ledger.enters
    # A split transaction is still one booking: compare its total, not a part's amount.
    part = aliased(Transaction)
    whole = (
        select(func.sum(part.amount))
        .where(part.group_id == Transaction.group_id)
        .correlate(Transaction)
        .scalar_subquery()
    )
    candidates = db.scalars(
        select(Transaction)
        .join(TransactionGroup, TransactionGroup.id == Transaction.group_id)
        .where(
            Transaction.user_id == account.user_id,
            Transaction.pending.is_(False),
            side([account.id]),
            whole == amount,
            Transaction.date >= e.booking_date - timedelta(days=1),
            Transaction.date <= e.booking_date + timedelta(days=1),
            TransactionGroup.created_by.like("import:%"),
        )
        .order_by(Transaction.date, Transaction.group_id, Transaction.order, Transaction.id)
    ).all()
    if not candidates:
        return None
    first_part: dict[int, Transaction] = {}
    for t in candidates:
        first_part.setdefault(t.group_id, t)
    candidates = list(first_part.values())
    # Transactions that already have a record from this kind of source are spoken for
    # (matched by an earlier import), whatever their own origin.
    linked = {
        gid
        for gid, src in db.execute(
            select(Transaction.group_id, RawRecord.source)
            .join(Transaction, Transaction.id == RawRecord.transaction_id)
            .where(Transaction.group_id.in_(first_part))
        )
        if _family(src) == _family(source)
    }
    iban = (e.counterparty_iban or "").replace(" ", "").upper()

    def other_payee(tx: Transaction) -> bool:
        names = (e.counterparty_name, tx.counterparty_name)
        return all(names) and not ledger.names_compatible(names[0] or "", names[1] or "")

    likeliest = sorted(candidates, key=lambda t: (other_payee(t), t.date != e.booking_date))
    for tx in likeliest:
        if tx.id in taken or tx.group_id in linked:
            continue
        if tx.side is None and tx.destination_id == account.id and transfers.made_by_rule(tx):
            continue  # find_rule_transfer decides on these (a refund isn't the transfer)
        created_by = tx.group.created_by.removeprefix("import:")
        if _family(created_by) == _family(source):
            continue
        other = (tx.counterparty_iban or "").replace(" ", "").upper()
        if iban and other and iban != other:
            continue
        return tx
    return None


def _annotate(
    db: Session, user_id: int, tx_id: int, e: Entry, *, category_from: str | None = None
) -> bool:
    """Give a booking Tallied already has the tags and note from the source: missing tags
    are added (unless the user set the tags by hand), the note only if it has none. With
    `category_from` (the source, when it lists the booking for the first time) the source's
    category replaces an automatic one, but never one from the user or another source.
    Returns whether anything changed."""
    if not e.tags and not e.notes and not (category_from and e.category_hint):
        return False
    tx = db.get(Transaction, tx_id)
    if tx is None or tx.user_id != user_id:
        return False
    changed = False
    if e.tags and not (tx.provenance or {}).get("tags", {}).get("locked"):
        have = {t.name.lower() for t in tx.tags}
        add = [
            t for t in ledger.get_or_create_tags(db, user_id, e.tags) if t.name.lower() not in have
        ]
        if add:
            tx.tags = [*tx.tags, *add]
            changed = True
    if e.notes and not (tx.notes or "").strip():
        tx.notes = e.notes
        changed = True
    if category_from and e.category_hint and tx.type != TransactionType.TRANSFER:
        prov = (tx.provenance or {}).get("category_id") or {}
        if not prov.get("locked") and not str(prov.get("by", "")).startswith("import:"):
            tx.category_id = ledger.get_or_create_category(db, user_id, e.category_hint).id
            tx.provenance = {
                **(tx.provenance or {}),
                "category_id": {"by": f"import:{category_from}", "locked": False},
            }
            changed = True
    return changed


def _by_reference(db: Session, account: Account, entries: list[Entry]) -> dict[str, int]:
    """Bank reference → transaction, from this account's raw records. A booking known from
    two sources carries only one reference itself."""
    refs = {e.bank_reference for e in entries if e.bank_reference and not e.pending}
    if not refs:
        return {}
    ref = RawRecord.payload["bank_reference"].as_string()
    return {
        r: tid
        for r, tid in db.execute(
            select(ref, RawRecord.transaction_id).where(
                RawRecord.account_id == account.id,
                RawRecord.transaction_id.is_not(None),
                ref.in_(refs),
            )
        )
        if tid is not None
    }


def _apply_parts(db: Session, user_id: int, tx_id: int, e: Entry, source: str) -> bool:
    """Divide a booking the way the source did. Leaves it alone if it is already split or
    not the same any more, or if the user chose its category, split or merged it by hand."""
    if not e.parts:
        return False
    tx = db.get(Transaction, tx_id)
    if tx is None or tx.user_id != user_id or tx.pending or len(tx.group.splits) != 1:
        return False
    prov = tx.provenance or {}
    if any(prov.get(f, {}).get("locked") for f in ("category_id", "split")):
        return False
    if tx.type not in (TransactionType.WITHDRAWAL, TransactionType.DEPOSIT):
        return False
    if Decimal(tx.amount) != abs(Decimal(e.amount)):
        return False
    own_tags = [t.name for t in tx.tags]
    try:
        with db.begin_nested():
            splits = ledger.split_group(
                db,
                tx.group,
                [
                    (tx.id if i == 0 else None, abs(Decimal(p.amount)))
                    for i, p in enumerate(e.parts)
                ],
            )
    except ledger.LedgerError:  # e.g. a refund larger than its part
        db.refresh(tx.group)
        db.refresh(tx)
        return False
    for split, p in zip(splits, e.parts, strict=True):
        # Splitting was the user's own work in the other app: rules must not undo it.
        prov = {
            **(split.provenance or {}),
            "category_id": {"by": f"import:{source}", "locked": True},
        }
        split.category_id = (
            ledger.get_or_create_category(db, user_id, p.category_hint).id
            if p.category_hint
            else None
        )
        if not p.category_hint:
            del prov["category_id"]
        split.provenance = prov
        if p.description and not prov.get("description", {}).get("locked"):
            split.description = p.description[:1000]
        # Tags of the whole booking hold for every part.
        names = list(dict.fromkeys([*own_tags, *p.tags]))
        split.tags = ledger.get_or_create_tags(db, user_id, names)
        if p.notes and p.notes not in (split.notes or ""):
            split.notes = f"{split.notes}\n{p.notes}" if split.notes else p.notes
    db.flush()
    return True


def _known_as_booked(
    db: Session, account: Account, entries: list[Entry], hashes: list[str]
) -> dict[str, int]:
    """Pending entries that are already here as booked, because an earlier version or the bank
    took them for that: their hash → the transaction. Not if the bank lists an equal booked
    one next to it."""
    booked = content_hashes(f"acct:{account.id}", [replace(e, pending=False) for e in entries])
    listed = set(hashes)
    twins = {
        b: h
        for e, h, b in zip(entries, hashes, booked, strict=True)
        if e.pending and b not in listed
    }
    if not twins:
        return {}
    return {
        twins[b]: tid
        for b, tid in db.execute(
            select(RawRecord.content_hash, RawRecord.transaction_id).where(
                RawRecord.user_id == account.user_id,
                RawRecord.content_hash.in_(twins),
                RawRecord.transaction_id.is_not(None),
            )
        )
        if tid is not None
    }


def _same_text(p: dict[str, Any]) -> tuple:
    """What stays the same when the bank only moves a booking to another day."""
    return (
        Decimal(p["amount"]),
        (p.get("counterparty_iban") or "").replace(" ", "").upper(),
        (p.get("counterparty_name") or "").casefold(),
        " ".join((p.get("purpose") or "").casefold().split()),
        p.get("end_to_end_id") or "",
    )


def _keep_originals(
    db: Session, user_id: int, source: str, entries: list[Entry], hashes: list[str]
) -> None:
    """Records from before Tallied kept the source's original data get it when the source
    lists the booking again. Nothing that was received is changed."""
    originals = {h: e.to_json()["original"] for e, h in zip(entries, hashes, strict=True)}
    for raw in db.scalars(
        select(RawRecord).where(
            RawRecord.user_id == user_id,
            RawRecord.source == source,
            RawRecord.content_hash.in_(hashes),
            RawRecord.payload["original"].as_string().is_(None),
        )
    ):
        if originals[raw.content_hash] is not None:
            raw.payload = {**raw.payload, "original": originals[raw.content_hash]}


class _Moved:
    """Bookings the bank listed on another day before. Some banks date a pending payment
    "today" for as long as it waits, so every day would bring another copy of it.

    Only bookings that are gone from a complete fetch covering their day qualify: a real one
    would still be listed there. (Equal payments on two days are both listed.)"""

    def __init__(
        self, db: Session, account: Account, batch: ImportBatch, since: date, listed: set[int]
    ):
        self.db, self.user_id, self.batch_id = db, account.user_id, batch.id
        self.gone: dict[tuple, dict[int, date]] = {}
        self.found: list[tuple[int, tuple]] = []
        records: dict[int, list[RawRecord]] = {}
        for raw in db.scalars(
            select(RawRecord)
            .where(
                RawRecord.user_id == account.user_id,
                RawRecord.transaction_id.in_(
                    select(RawRecord.transaction_id).where(
                        RawRecord.account_id == account.id,
                        RawRecord.payload["booking_date"].as_string() > since.isoformat(),
                    )
                ),
            )
            .order_by(RawRecord.id)
        ):
            assert raw.transaction_id is not None
            records.setdefault(raw.transaction_id, []).append(raw)
        for tx_id, raws in records.items():
            if tx_id in listed or any(
                r.account_id != account.id or _family(r.source) != _family(batch.importer)
                for r in raws
            ):
                continue
            last = raws[-1].payload
            day = date.fromisoformat(last["booking_date"])
            if day > since:
                self.gone.setdefault(_same_text(last), {})[tx_id] = day

    def _claimed(self, tx_id: int) -> bool:
        """Whether another entry of this import turned out to be that transaction."""
        self.db.flush()
        return bool(
            self.db.scalar(
                select(RawRecord.id)
                .where(RawRecord.transaction_id == tx_id, RawRecord.batch_id == self.batch_id)
                .limit(1)
            )
        )

    def take(self, e: Entry) -> Transaction | None:
        """The transaction that ``e`` is, now on another day."""
        key = _same_text(e.to_json())
        days = self.gone.get(key, {})
        near = {t: abs((d - e.booking_date).days) for t, d in days.items()}
        for tx_id in sorted((t for t in near if near[t] <= 5), key=lambda t: (near[t], t)):
            was = days.pop(tx_id)
            tx = self.db.get(Transaction, tx_id)
            if tx is None or self._claimed(tx_id) or (e.pending and len(tx.group.splits) > 1):
                continue
            for part in tx.group.splits:
                if part.date == was:  # unless the user chose another day
                    part.date = e.booking_date
                part.value_date = e.value_date
                part.pending = e.pending
                part.external_id = e.bank_reference or part.external_id
            self.found.append((tx_id, key))
            return tx
        return None

    def merge_copies(self) -> None:
        """Copies that earlier syncs made of a booking found again."""
        for tx_id, key in self.found:
            for copy in list(self.gone.get(key, {})):
                one, two = self.db.get(Transaction, tx_id), self.db.get(Transaction, copy)
                del self.gone[key][copy]
                if one is None or two is None or self._claimed(copy):
                    continue
                pending, day = one.pending, one.date
                try:
                    with self.db.begin_nested():
                        kept, _ = duplicates.merge_groups(
                            self.db, self.user_id, one.group_id, two.group_id
                        )
                except ledger.LedgerError:
                    continue
                left = self.db.get(TransactionGroup, kept)
                assert left is not None
                for part in left.splits:
                    part.pending, part.date = pending, day
                tx_id = left.splits[0].id
        self.db.flush()


def import_entries(
    db: Session,
    user_id: int,
    account: Account,
    entries: list[Entry],
    *,
    source: str,
    filename: str | None = None,
    notify: bool = True,
    absorb: bool = False,
    complete_since: date | None = None,
    settled_before: date | None = None,
) -> tuple[ImportBatch, ImportStats]:
    """Import one account's entries. Bookings that end up there twice, because two sources
    describe them differently, are merged. With `absorb`, so is another
    account that turns out to be the same one: ``stats.account_id`` is the account left.

    ``complete_since``: the entries are all the bank lists since that day, booked and
    pending, so pending bookings that are gone from it can be cleared. ``settled_before``:
    bookings before that day which the user deleted stay deleted."""
    batch = ImportBatch(user_id=user_id, importer=source, account_id=account.id, filename=filename)
    db.add(batch)
    db.flush()
    stats = ImportStats(total=len(entries))
    hashes = content_hashes(f"acct:{account.id}", entries)
    # Records whose booking never became a transaction (it failed, e.g. before a fix) or
    # whose transaction was deleted don't count as imported: drop them so the row is retried.
    db.execute(
        delete(RawRecord).where(
            RawRecord.user_id == user_id,
            RawRecord.content_hash.in_(
                [
                    h
                    for e, h in zip(entries, hashes, strict=True)
                    if e.pending or settled_before is None or e.booking_date >= settled_before
                ]
            ),
            RawRecord.transaction_id.is_(None),
        )
    )
    known: dict[str, int | None] = {
        h: tid
        for h, tid in db.execute(
            select(RawRecord.content_hash, RawRecord.transaction_id).where(
                RawRecord.user_id == user_id, RawRecord.content_hash.in_(hashes)
            )
        )
    }
    existing = set(known)
    still_pending = {
        tid
        for e, h in zip(entries, hashes, strict=True)
        if e.pending and (tid := known.get(h)) is not None
    }
    by_ref = _by_reference(db, account, entries)
    new_txs: list[Transaction] = []
    taken: set[int] = set()
    seen: set[int] = set()  # transactions this source lists in words already known
    paid = {e.counterparty_name.casefold() for e in entries if e.amount < 0 and e.counterparty_name}

    def enrich(tx_id: int, e: Entry, category_from: str | None = None) -> None:
        """What the source adds to a booking Tallied already has."""
        if _annotate(db, user_id, tx_id, e, category_from=category_from):
            stats.annotated += 1
        if _apply_parts(db, user_id, tx_id, e, source):
            stats.split += 1

    def own_booking(tx_id: int) -> bool:
        """If the other account's statement told of this transfer first, this account gets
        its own booking, linked to that one."""
        tx = db.get(Transaction, tx_id)
        new = transfers.separate(db, tx) if tx is not None else None
        if new is None:
            return False
        stats.created += 1
        new_txs.append(new)
        return True

    def settle(tx_id: int) -> None:
        """The source lists this booking as booked, in words known from before. One that only
        the user marked as pending stays so."""
        tx = db.get(Transaction, tx_id)
        if tx is None or not tx.pending:
            return
        last = db.scalar(
            select(RawRecord)
            .where(RawRecord.transaction_id == tx_id)
            .order_by(RawRecord.id.desc())
            .limit(1)
        )
        if last is not None and last.payload.get("pending"):
            tx.pending = False
            stats.pending_replaced += 1

    early = _known_as_booked(db, account, entries, hashes)
    moved = (
        _Moved(db, account, batch, complete_since, {t for t in known.values() if t is not None})
        if complete_since is not None
        else None
    )
    # Booked ones first: they take the pending bookings they replace before a pending entry
    # with the same text could.
    for e, h in sorted(zip(entries, hashes, strict=True), key=lambda x: x[0].pending):
        if h in existing:
            stats.duplicates += 1
            tid = known.get(h)
            if tid is not None:
                seen.add(tid)
                if not e.pending:
                    settle(tid)
                enrich(tid, e)
            continue
        if h in early:
            # Imported as booked, though it is still pending.
            tx = db.get(Transaction, early[h])
            if tx is not None and len(tx.group.splits) == 1:
                tx.pending = True
                seen.add(tx.id)
                existing.add(h)
                stats.duplicates += 1
                db.add(
                    RawRecord(
                        user_id=user_id,
                        batch_id=batch.id,
                        account_id=account.id,
                        source=source,
                        content_hash=h,
                        payload=e.to_json(),
                        transaction_id=tx.id,
                    )
                )
                continue
        if e.bank_reference and not e.pending:
            found = db.scalar(
                select(Transaction)
                .where(
                    Transaction.user_id == user_id,
                    Transaction.external_id == e.bank_reference,
                    ledger.touching(account.id),
                )
                .order_by(Transaction.group_id, Transaction.order)
                .limit(1)
            )
            if found is None and e.bank_reference in by_ref:
                found = db.get(Transaction, by_ref[e.bank_reference])
            dup = found.id if found is not None else None
            if found is not None and found.pending:
                # The same booking, seen pending before (sources that keep their reference
                # from pending to booked): it is booked now.
                found.pending = False
                found.date = e.booking_date
                found.value_date = e.value_date
                if Decimal(e.amount) != 0 and (e.amount < 0) == (found.source_id == account.id):
                    found.amount = abs(Decimal(e.amount))
                stats.pending_replaced += 1
            elif found is not None:
                stats.duplicates += 1
                enrich(found.id, e)
            if dup:
                seen.add(dup)
                existing.add(h)
                db.add(
                    RawRecord(
                        user_id=user_id,
                        batch_id=batch.id,
                        account_id=account.id,
                        source=source,
                        content_hash=h,
                        payload=e.to_json(),
                        transaction_id=dup,
                    )
                )
                own_booking(dup)
                continue
        raw = RawRecord(
            user_id=user_id,
            batch_id=batch.id,
            account_id=account.id,
            source=source,
            content_hash=h,
            payload=e.to_json(),
        )
        db.add(raw)
        existing.add(h)
        try:
            if Decimal(e.amount) == 0:
                continue
            if not e.pending:
                pending = _find_pending(db, account, e, still_pending)
                if pending is not None:
                    pending.pending = False
                    pending.date = e.booking_date
                    pending.value_date = e.value_date
                    pending.external_id = e.bank_reference or pending.external_id
                    pending.end_to_end_id = e.end_to_end_id or pending.end_to_end_id
                    raw.transaction_id = pending.id
                    stats.pending_replaced += 1
                    continue
            same = moved.take(e) if moved is not None else None
            if same is not None:
                raw.transaction_id = same.id
                seen.add(same.id)
                stats.duplicates += 1
                continue
            cp_iban = e.counterparty_iban
            other = None
            if e.transfer_account_id is not None:
                other = db.get(Account, e.transfer_account_id)
                if other is None or other.user_id != user_id:
                    other = None
            if other is None and not e.transfer_blocked:
                other = ledger.find_own_account_by_iban(db, user_id, cp_iban)
            if other is not None and other.id == account.id:
                # Money out and back in on the same account (sub-accounts sharing an IBAN, or
                # a booking and its reversal): a normal booking, not a transfer to itself.
                other = cp_iban = None
            if other is not None:
                mirror = _find_transfer_mirror(db, account, other, e, taken)
                if mirror is not None:
                    raw.transaction_id = mirror.id
                    taken.add(mirror.id)
                    stats.transfers_matched += 1
                    if not own_booking(mirror.id):
                        _annotate(db, user_id, mirror.id, e)
                    continue
                if e.transfer_covered:
                    other, e.transfer_blocked = None, True
            if other is None and e.amount > 0 and not e.pending:
                made = transfers.find_rule_transfer(
                    db,
                    account,
                    Decimal(e.amount),
                    e.booking_date,
                    e.counterparty_name,
                    paid,
                    taken,
                )
                if made is not None:
                    raw.transaction_id = made.id
                    taken.add(made.id)
                    stats.transfers_matched += 1
                    if not own_booking(made.id):
                        _annotate(db, user_id, made.id, e)
                    continue
            if other is None and not e.pending and not e.transfer_blocked:
                told = transfers.find_transfer(
                    db, account, Decimal(e.amount), e.booking_date, cp_iban, taken
                )
                if told is not None:
                    raw.transaction_id = told.id
                    taken.add(told.id)
                    stats.transfers_matched += 1
                    if not own_booking(told.id):
                        _annotate(db, user_id, told.id, e)
                    continue
            if not e.pending:
                twin = _find_cross_source_duplicate(db, account, e, source, taken)
                if twin is not None:
                    raw.transaction_id = twin.id
                    taken.add(twin.id)
                    if own_booking(twin.id):
                        stats.transfers_matched += 1
                        continue
                    stats.duplicates += 1
                    enrich(twin.id, e, category_from=source)
                    continue
            out = Decimal(e.amount) < 0
            name = e.counterparty_name or e.booking_text or (e.purpose or "")[:60] or None
            spec = SplitSpec(
                date=e.booking_date,
                value_date=e.value_date,
                amount=abs(Decimal(e.amount)),
                currency=stated(e.currency) or account.currency,
                description=_description(e),
                source_id=account.id if out else (other.id if other else None),
                destination_id=(other.id if other else None) if out else account.id,
                source_name=None if out else name,
                destination_name=name if out else None,
                # A blocked transfer keeps its IBAN only for display (set below), so the
                # ledger doesn't make it a transfer to that account after all.
                counterparty_iban=cp_iban if other is None and not e.transfer_blocked else None,
                counterparty_name=e.counterparty_name,
                category_name=e.category_hint,
                pending=e.pending,
                external_id=e.bank_reference,
                end_to_end_id=e.end_to_end_id if e.end_to_end_id != "NOTPROVIDED" else None,
                mandate_id=e.mandate_id,
                creditor_id=e.creditor_id,
                extra={k: v for k, v in {"booking_text": e.booking_text, **e.extra}.items() if v},
                tags=list(e.tags),
                notes=e.notes,
            )
            group = ledger.create_group(
                db, user_id, [spec], created_by=f"import:{source}", import_batch_id=batch.id
            )
            if e.category_hint:
                for tx in group.splits:
                    tx.provenance = {
                        **tx.provenance,
                        "category_id": {"by": f"import:{source}", "locked": False},
                    }
            raw.transaction_id = group.splits[0].id
            db.flush()
            if not e.pending and source not in transfers.ONE_ENTRY:
                paired = transfers.counterpart(db, group.splits[0])
                if paired is not None:
                    taken.add(paired.id)
                    stats.transfers_matched += 1
            if e.transfer_blocked and cp_iban:
                group.splits[0].counterparty_iban = cp_iban
            stats.created += 1
            if _apply_parts(db, user_id, group.splits[0].id, e, source):
                stats.split += 1
            new_txs.extend(group.splits)
        except (ledger.LedgerError, IntegrityError) as err:
            stats.errors.append(f"{e.booking_date} {e.amount}: {err}")
    db.flush()
    _keep_originals(db, user_id, source, entries, hashes)
    if moved is not None and complete_since is not None:
        moved.merge_copies()
        stats.pending_removed = unlisted.clear(db, account, source, hashes, complete_since)
    batch.stats = stats.as_dict()  # tells whether the source repeated known texts
    left = duplicates.absorb(db, user_id, account) if absorb else account
    stats.account_id = left.id
    new_groups = {t.id: t.group_id for t in new_txs}
    in_it = set(db.scalars(select(Transaction.group_id).where(Transaction.id.in_(seen))))
    stats.merged = len(duplicates.merge_certain(db, user_id, left.id, listed=(batch.id, in_it)))
    if left is not account or stats.merged:
        # Only what is still there is new; the rest was merged into a known booking.
        remaining = set(
            db.scalars(select(Transaction.id).where(Transaction.id.in_(list(new_groups))))
        )
        gone = {g for t, g in new_groups.items() if t not in remaining}
        stats.created -= len(gone)
        stats.duplicates += len(gone)
        new_txs = [t for i, t in zip(new_groups, new_txs, strict=True) if i in remaining]
    process_new(db, user_id, new_txs, notify=notify)
    batch.status = "done" if not stats.errors else "partial"
    batch.stats = stats.as_dict()
    batch.finished_at = datetime.now(UTC)
    db.flush()
    return batch, stats
