"""One booking known twice, and one bank account known twice: finding and merging them.

The same account often arrives by two ways: a Finanzguru export (with years of history,
categories and tags) and a bank connection. Finanzguru often gives no IBAN, so the bank
connection can't tell and creates a second account; and the two may date a booking
differently, so matching on the exact day misses it.

*Certain* pairs are merged without asking (after each import and bank sync); the rest is
shown as a possible duplicate, for the user to merge or dismiss. Two bookings are only ever
paired when they come from different sources: a source lists each booking once, so two equal
ones from the same source are two real payments. Files count as different sources when one
clearly repeats another in its own words (two apps' CSV exports of one account).

Merging keeps one booking and gives it what the other knows. The user's own edits win, then
the category the source assigned (Finanzguru), then automatic ones. Raw records move along,
so later imports recognise the booking from either source.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from tallied import audit
from tallied.automation import transfers
from tallied.db.models import (
    OWN_ACCOUNT_TYPES,
    Account,
    BankConnection,
    BrokerConnection,
    Holding,
    ImportBatch,
    ImportProfile,
    OpenBankingConnection,
    PiggyBank,
    RawRecord,
    Rule,
    Transaction,
    TransactionGroup,
    TransactionType,
    User,
)
from tallied.domain import ledger
from tallied.domain.ledger import LedgerError
from tallied.importers.base import Entry

#: Bookings at most this many days apart can be the same one.
WINDOW_DAYS = 5
#: Sources that agree on everything else may still date a booking a day apart.
NEAR_DAYS = 1
#: Two accounts are certainly one when at least this many bookings match…
SAME_ACCOUNT_MATCHES = 5
#: …with at least this many different amounts (not one standing order)…
SAME_ACCOUNT_AMOUNTS = 3
#: …and this share of the bookings in the period both cover.
SAME_ACCOUNT_SHARE = 0.8
#: Statement files, unlike connections and Finanzguru, don't say which accounts are distinct.
FILES = {"csv", "camt", "mt940"}
#: Key in ``Transaction.extra``: groups the user said are not the same booking.
DISMISSED = "not_duplicate_of"
#: Key in ``User.settings``: pairs of account IDs the user said are different accounts.
DISMISSED_ACCOUNTS = "different_accounts"


def family(source: str) -> str:
    """ "fints-camt" and "fints-mt940" are one source; "csv", "camt", "mt940" are others."""
    return source.split("-", 1)[0]


# --- bookings ----------------------------------------------------------------------------------


@dataclass
class Booking:
    """One transaction (group) as seen from one account."""

    group_id: int
    tx_id: int  # its first split
    day: date
    amount: Decimal  # signed: negative = money out of the account
    splits: int
    transfer: bool
    # The own account on the other side of a transfer.
    other_id: int | None
    pending: bool
    names: set[str] = field(default_factory=set)
    ibans: set[str] = field(default_factory=set)
    e2e: set[str] = field(default_factory=set)
    text: str = ""
    dismissed: set[int] = field(default_factory=set)
    # (account, source family) statements that list this booking.
    claims: set[tuple[int, str]] = field(default_factory=set)
    # The imports that list it, and the source's own reference for it.
    batches: set[int] = field(default_factory=set)
    refs: set[str] = field(default_factory=set)

    def sources(self, account_id: int) -> set[str]:
        return {f for a, f in self.claims if a == account_id}


def _bookings(db: Session, user_id: int, account_id: int) -> list[Booking]:
    src, dst = aliased(Account), aliased(Account)
    rows = db.execute(
        select(
            Transaction.id,
            Transaction.group_id,
            Transaction.date,
            Transaction.amount,
            Transaction.type,
            Transaction.source_id,
            Transaction.destination_id,
            Transaction.pending,
            Transaction.description,
            Transaction.counterparty_name,
            Transaction.counterparty_iban,
            Transaction.end_to_end_id,
            Transaction.external_id,
            Transaction.extra,
            Transaction.provenance,
            TransactionGroup.created_by,
            src.name.label("src_name"),
            src.iban.label("src_iban"),
            dst.name.label("dst_name"),
            dst.iban.label("dst_iban"),
        )
        .join(TransactionGroup, TransactionGroup.id == Transaction.group_id)
        .join(src, src.id == Transaction.source_id)
        .join(dst, dst.id == Transaction.destination_id)
        .where(Transaction.user_id == user_id, ledger.touching(account_id))
        .order_by(Transaction.group_id, Transaction.order, Transaction.id)
    ).all()
    out: dict[int, Booking] = {}
    created_by: dict[int, str] = {}
    group_of: dict[int, int] = {}
    for r in rows:
        outgoing = r.source_id == account_id
        transfer = r.type == TransactionType.TRANSFER
        b = out.get(r.group_id)
        if b is None:
            b = out[r.group_id] = Booking(
                group_id=r.group_id,
                tx_id=r.id,
                day=r.date,
                amount=Decimal(0),
                splits=0,
                transfer=transfer,
                other_id=(r.destination_id if outgoing else r.source_id) if transfer else None,
                pending=r.pending,
            )
            created_by[r.group_id] = r.created_by
        group_of[r.id] = r.group_id
        b.amount += -r.amount if outgoing else r.amount
        b.splits += 1
        b.pending = b.pending or r.pending
        name = r.counterparty_name or (r.dst_name if outgoing else r.src_name)
        if name and name != "(unknown)":
            b.names.add(name)
        # A payee's own IBAN isn't used: payees collect several. Nor is that of an account a
        # rule chose: the statement names only the service, or gives another IBAN.
        by_rule = str((r.provenance or {}).get(transfers.FIELD, {}).get("by") or "")
        iban = r.counterparty_iban or (
            (r.dst_iban if outgoing else r.src_iban)
            if transfer and not by_rule.startswith("rule:")
            else None
        )
        if iban:
            b.ibans.add(iban.replace(" ", "").upper())
        if r.end_to_end_id and r.end_to_end_id != "NOTPROVIDED":
            b.e2e.add(r.end_to_end_id)
        if r.external_id:
            b.refs.add(r.external_id)
        b.text += f" {r.description}"
        b.dismissed.update((r.extra or {}).get(DISMISSED) or [])
    if not out:
        return []
    raws = db.execute(
        select(RawRecord.transaction_id, RawRecord.account_id, RawRecord.source, RawRecord.batch_id)
        .join(Transaction, Transaction.id == RawRecord.transaction_id)
        .where(RawRecord.user_id == user_id, ledger.touching(account_id))
    ).all()
    for tx_id, acct, source, batch_id in raws:
        if tx_id is not None and acct is not None:
            out[group_of[tx_id]].claims.add((acct, family(source)))
            if batch_id is not None and acct == account_id:
                out[group_of[tx_id]].batches.add(batch_id)
    for gid, b in out.items():
        if not b.claims and created_by[gid].startswith("import:"):
            b.claims.add((account_id, family(created_by[gid].removeprefix("import:"))))
    return list(out.values())


Coverage = dict[str, tuple[date, date]]
#: An import under way and the known bookings (group IDs) it has in the same words.
Listed = tuple[int, set[int]]


def _coverage(db: Session, account_id: int) -> Coverage:
    """The period each source's statements of the account cover."""
    day = RawRecord.payload["booking_date"].as_string()
    out: Coverage = {}
    for source, lo, hi in db.execute(
        select(RawRecord.source, func.min(day), func.max(day))
        .where(RawRecord.account_id == account_id)
        .group_by(RawRecord.source)
    ):
        if not lo or not hi:
            continue
        first, last = date.fromisoformat(lo), date.fromisoformat(hi)
        f = family(source)
        if f in out:
            first, last = min(first, out[f][0]), max(last, out[f][1])
        out[f] = (first, last)
    return out


# --- matching ----------------------------------------------------------------------------------

_WORD = re.compile(r"[a-z0-9äöüß]{4,}")


def _conflict(a: Booking, b: Booking, restated: tuple[int, str] | None = None) -> bool:
    """Something says these are two bookings, whatever else matches. `restated`: a claim
    that doesn't count, as two files of that kind list the same bookings."""
    if a.group_id == b.group_id or (a.claims & b.claims) - {restated}:
        return True  # one statement lists both: two real bookings
    if b.group_id in a.dismissed or a.group_id in b.dismissed:
        return True
    if a.transfer and b.transfer and a.other_id != b.other_id:
        return True
    return bool(a.ibans and b.ibans and not a.ibans & b.ibans)


def _evidence(a: Booking, b: Booking) -> bool:
    """More than the amount agrees: the other party, the reference or the text."""
    if a.ibans & b.ibans or a.e2e & b.e2e:
        return True
    if any(ledger.names_compatible(x, y) for x in a.names for y in b.names):
        return True
    wa, wb = set(_WORD.findall(a.text.lower())), set(_WORD.findall(b.text.lower()))
    return bool(wa and wb) and len(wa & wb) * 2 >= min(len(wa), len(wb))


@dataclass
class Pair:
    a: Booking
    b: Booking
    account_id: int
    sure: bool

    @property
    def days(self) -> int:
        return abs((self.a.day - self.b.day).days)


def _candidates(
    bookings: list[Booking], window: int, restated: tuple[int, str] | None = None
) -> Iterable[tuple[Booking, Booking]]:
    by_amount: dict[Decimal, list[Booking]] = defaultdict(list)
    for b in bookings:
        if not b.pending:
            by_amount[b.amount].append(b)
    for same in by_amount.values():
        same.sort(key=lambda b: (b.day, b.group_id))
        for i, a in enumerate(same):
            for b in same[i + 1 :]:
                if (b.day - a.day).days > window:
                    break
                if not _conflict(a, b, restated):
                    yield a, b


def _pairs(account_id: int, bookings: list[Booking], cover: Coverage) -> list[Pair]:
    """Pairs of bookings from different sources."""

    def expected(x: Booking, other: Booking) -> bool:
        """The other's source covers x's day, so it must list x too."""
        return any(
            f in cover and cover[f][0] <= x.day <= cover[f][1] for f in other.sources(account_id)
        )

    return _choose(
        account_id,
        (
            (
                a,
                b,
                bool(a.sources(account_id) and b.sources(account_id)),
                expected(a, b) and expected(b, a),
            )
            for a, b in _candidates(bookings, WINDOW_DAYS)
        ),
    )


def _list_pairs(
    account_id: int, one: list[Booking], two: list[Booking], restated: tuple[int, str] | None = None
) -> list[Pair]:
    """Pairs between two lists of the same account's bookings, whatever their sources."""
    one, two = [x for x in one if not x.pending], [x for x in two if not x.pending]
    if not one or not two:
        return []
    first = {x.group_id for x in one}
    lo = max(min(x.day for x in one), min(x.day for x in two))
    hi = min(max(x.day for x in one), max(x.day for x in two))
    return _choose(
        account_id,
        (
            (a, b, True, lo <= a.day <= hi and lo <= b.day <= hi)
            for a, b in _candidates([*one, *two], WINDOW_DAYS, restated)
            if (a.group_id in first) != (b.group_id in first)
        ),
    )


def _choose(account_id: int, options: Iterable[tuple[Booking, Booking, bool, bool]]) -> list[Pair]:
    """Each booking is in at most one pair: the likeliest one. Options are (a, b, both are
    listed by a source, each source covers the other's day)."""
    strong: list[Pair] = []
    weak: list[Pair] = []
    for a, b, both, covered in options:
        if a.splits > 1 and b.splits > 1:
            continue  # both split by hand: nothing to decide on
        covered = both and covered
        pair = Pair(a, b, account_id, sure=False)
        if _evidence(a, b):
            pair.sure = both and (pair.days <= NEAR_DAYS or covered)
            strong.append(pair)
        elif both and pair.days <= NEAR_DAYS:
            pair.sure = covered
            weak.append(pair)
    out: list[Pair] = []
    used: set[int] = set()

    def free(p: Pair) -> bool:
        return p.a.group_id not in used and p.b.group_id not in used

    def take(p: Pair) -> None:
        used.update((p.a.group_id, p.b.group_id))
        out.append(p)

    for p in sorted(strong, key=lambda p: (not p.sure, p.days, p.a.group_id, p.b.group_id)):
        if free(p):
            take(p)
    # Only amount and day agree: certain only when nothing else could be meant.
    left = [p for p in weak if free(p)]
    choices = Counter(g for p in left for g in (p.a.group_id, p.b.group_id))
    for p in sorted(left, key=lambda p: (p.days, p.a.group_id, p.b.group_id)):
        if free(p):
            p.sure = p.sure and choices[p.a.group_id] == 1 and choices[p.b.group_id] == 1
            take(p)
    return out


def find_pairs(
    db: Session, user_id: int, account_id: int, listed: Listed | None = None
) -> list[Pair]:
    cover = _coverage(db, account_id)
    bookings = _bookings(db, user_id, account_id)
    out = _restated(db, account_id, bookings, listed)
    used = {g for p in out for g in (p.a.group_id, p.b.group_id)}
    for p in _pairs(account_id, bookings, cover):
        if p.a.group_id not in used and p.b.group_id not in used:
            out.append(p)
    return out


def _restated(
    db: Session, account_id: int, bookings: list[Booking], listed: Listed | None
) -> list[Pair]:
    """A file that repeats an earlier file's bookings in its own words, e.g. the CSV exports
    of two apps. Rows a file has in the same words are recognised on import: those bookings
    are in it already, so none of its other rows can be them. During an import `listed` tells
    which; later that isn't known, so files with recognised rows are left out."""
    out: list[Pair] = []
    used: set[int] = set()
    batches = db.scalars(
        select(ImportBatch)
        .where(ImportBatch.id.in_({i for b in bookings for i in b.batches}))
        .order_by(ImportBatch.id)
    ).all()
    for batch in batches:
        kind = family(batch.importer)
        here = listed is not None and listed[0] == batch.id
        if kind not in FILES or (not here and (batch.stats or {}).get("duplicates")):
            continue
        in_it = listed[1] if listed is not None and here else set()
        claim = (account_id, kind)
        mine = [b for b in bookings if batch.id in b.batches and b.group_id not in used]
        earlier = [
            b
            for b in bookings
            if claim in b.claims
            and b.batches
            and max(b.batches) < batch.id
            and b.group_id not in used
            and b.group_id not in in_it
        ]
        if not _compare(mine, earlier).sure:
            continue
        for p in _list_pairs(account_id, mine, earlier, restated=claim):
            out.append(p)
            used.update((p.a.group_id, p.b.group_id))
    return out


# --- merging bookings --------------------------------------------------------------------------


def _by_rank(tx: Transaction, fld: str) -> int:
    """Whose value counts more: the user's, the source's, an automatic one, none."""
    prov = (tx.provenance or {}).get(fld) or {}
    if prov.get("locked"):
        return 3
    if getattr(tx, fld) in (None, ""):
        return 0
    return 2 if str(prov.get("by", "")).startswith("import:") else 1


def _richness(g: TransactionGroup) -> tuple:
    locked = sum(1 for t in g.splits for p in (t.provenance or {}).values() if p.get("locked"))
    return (
        len(g.splits),
        g.splits[0].type == TransactionType.TRANSFER,
        locked,
        max(_by_rank(t, "category_id") for t in g.splits),
        sum(len(t.tags) for t in g.splits),
        -g.id,
    )


def _snapshot(g: TransactionGroup) -> dict[str, Any]:
    return {
        "group_id": g.id,
        "created_by": g.created_by,
        "splits": [
            {
                "id": t.id,
                "date": t.date,
                "amount": t.amount,
                "source": t.source.name,
                "destination": t.destination.name,
                "description": t.description,
                "category": t.category.name if t.category else None,
                "tags": [x.name for x in t.tags],
                "notes": t.notes,
            }
            for t in g.splits
        ],
    }


def _take_over(keep: Transaction, drop: Transaction, *, split: bool) -> None:
    """Give `keep` what `drop` knows and it doesn't. `split`: keep is one part of a split
    booking, so its own category and description stand."""
    prov = dict(keep.provenance or {})
    theirs = drop.provenance or {}
    if "split" in theirs and "split" not in prov:
        prov["split"] = theirs["split"]  # the user (un)did a split: imports keep it that way
    if theirs.get(transfers.FIELD, {}).get("locked"):
        prov[transfers.FIELD] = theirs[transfers.FIELD]  # rules must not change the accounts
    if not split:
        for f in ("category_id", "budget_id"):
            if _by_rank(drop, f) > _by_rank(keep, f):
                setattr(keep, f, getattr(drop, f))
                prov.pop(f, None)
                if f in theirs:
                    prov[f] = theirs[f]
        if theirs.get("description", {}).get("locked") and not prov.get("description", {}).get(
            "locked"
        ):
            keep.description = drop.description
            prov["description"] = theirs["description"]
        if keep.subscription_id is None:
            keep.subscription_id = drop.subscription_id
    tags_locked = theirs.get("tags", {}).get("locked")
    if drop.tags and (tags_locked or not prov.get("tags", {}).get("locked")):
        have = {t.id for t in keep.tags}
        keep.tags = [*keep.tags, *(t for t in drop.tags if t.id not in have)]
        if tags_locked:
            prov["tags"] = theirs["tags"]
    note = (drop.notes or "").strip()
    if note and note not in (keep.notes or ""):
        keep.notes = f"{keep.notes.rstrip()}\n{note}" if (keep.notes or "").strip() else note
        if "notes" in theirs and "notes" not in prov:
            prov["notes"] = theirs["notes"]
    for f in (
        "value_date",
        "external_id",
        "end_to_end_id",
        "mandate_id",
        "creditor_id",
        "counterparty_iban",
        "counterparty_name",
    ):
        if not getattr(keep, f):
            setattr(keep, f, getattr(drop, f))
    if keep.foreign_amount is None:
        keep.foreign_amount, keep.foreign_currency = drop.foreign_amount, drop.foreign_currency
    keep.reviewed = keep.reviewed or drop.reviewed
    ruled_out = {
        *((drop.extra or {}).get(DISMISSED) or []),
        *((keep.extra or {}).get(DISMISSED) or []),
    }
    extra = {**(drop.extra or {}), **(keep.extra or {})}
    if ruled_out:
        extra[DISMISSED] = sorted(ruled_out)
    keep.extra = extra
    keep.provenance = prov


def _group(db: Session, user_id: int, group_id: int) -> TransactionGroup:
    g = ledger.load_group(db, user_id, group_id)
    if g is None:
        raise LedgerError("transaction not found")
    return g


def _net(g: TransactionGroup) -> dict[int, Decimal]:
    """What the booking does to each own account."""
    out: dict[int, Decimal] = defaultdict(Decimal)
    for t in g.splits:
        if ledger.is_own(t.source) and t.side != "destination":
            out[t.source_id] -= t.amount
        if ledger.is_own(t.destination) and t.side != "source":
            out[t.destination_id] += t.amount
    return dict(out)


def _part_pairs(
    keep: TransactionGroup, drop: TransactionGroup
) -> list[tuple[Transaction, Transaction]]:
    """Which part of `keep` takes over which part of `drop`."""
    if len(drop.splits) == 1:
        return [(keep.splits[0], drop.splits[0])]
    left = list(keep.splits)
    out = []
    for theirs in drop.splits:
        mine = next((t for t in left if t.amount == theirs.amount), None)
        if mine is None:
            break
        left.remove(mine)
        out.append((mine, theirs))
    if left or len(out) != len(drop.splits):
        raise LedgerError("both transactions are split differently; undo one split first")
    return out


def _refund_moves(
    keep: TransactionGroup, pairs: list[tuple[Transaction, Transaction]]
) -> list[tuple[Transaction, Transaction]]:
    """(refund, expense) links that `keep` gets from the other copy. Refuses the merge if one
    doesn't fit, as it would be lost."""
    out: list[tuple[Transaction, Transaction]] = []
    room = {t.id: Decimal(t.amount) - t.refunded for t in keep.splits}
    for mine, theirs in pairs:
        if theirs.refund_of is not None and mine.refund_of is None:
            if mine.type != TransactionType.DEPOSIT or mine.amount != theirs.amount:
                raise LedgerError("one of these is a refund, the other is split; unlink it first")
            out.append((mine, theirs.refund_of))
        for refund in theirs.refunds:
            to = next(
                (
                    t
                    for t in [mine, *keep.splits]
                    if t.type == TransactionType.WITHDRAWAL and room[t.id] >= refund.amount
                ),
                None,
            )
            if to is None:
                raise LedgerError("both have refunds that together exceed the amount")
            room[to.id] -= Decimal(refund.amount)
            out.append((refund, to))
    return out


def merge_groups(
    db: Session, user_id: int, one: int, two: int, *, actor: str = "duplicates"
) -> tuple[int, int]:
    """Merge two transactions that are the same booking. Returns (kept, dropped) group IDs."""
    if one == two:
        raise LedgerError("choose two different transactions")
    db.flush()
    a, b = _group(db, user_id, one), _group(db, user_id, two)
    na, nb = _net(a), _net(b)
    if not any(acct in nb and nb[acct] == amount for acct, amount in na.items()):
        if set(na) & set(nb):
            raise LedgerError("the amounts differ, so these aren't the same booking")
        raise LedgerError(
            "these are in different accounts; if both accounts are the same one at the bank, "
            "merge the accounts instead"
        )
    keep, drop = (a, b) if _richness(a) >= _richness(b) else (b, a)
    if drop.splits[0].type == TransactionType.TRANSFER != keep.splits[0].type:
        # The other account would lose its side of the transfer.
        raise LedgerError("one is split, the other a transfer; undo the split first")
    if transfers.made_by_rule(keep.splits[0]) and any(
        t.type != TransactionType.TRANSFER
        and (t.provenance or {}).get(transfers.FIELD, {}).get("locked")
        for t in drop.splits
    ):
        raise LedgerError("a rule made one a transfer, you chose otherwise for the other")
    pairs = _part_pairs(keep, drop)
    refunds = _refund_moves(keep, pairs)
    kept_id, dropped_id = keep.id, drop.id
    before = _snapshot(drop)
    target = keep.splits[0]
    if target.type == drop.splits[0].type == TransactionType.TRANSFER:
        transfers.merge_transfers(target, drop.splits[0])
    for mine, theirs in pairs:
        _take_over(mine, theirs, split=len(keep.splits) > len(drop.splits))
    for refund, expense in refunds:
        refund.refund_of = expense
    for raw in db.scalars(
        select(RawRecord).where(RawRecord.transaction_id.in_([t.id for t in drop.splits]))
    ):
        raw.transaction_id = target.id
    if keep.title is None:
        keep.title = drop.title
    theirs = drop.splits[0]
    if target.linked_id is None and target.type == theirs.type == TransactionType.TRANSFER:
        # The transfer's other booking stays linked.
        other = db.get(Transaction, theirs.linked_id) if theirs.linked_id else None
        if other is not None:
            target.side, target.linked_id = theirs.side, other.id
            other.linked_id = target.id
    db.flush()
    for t in drop.splits:
        db.expire(t, ["refunds"])
    db.delete(drop)
    audit.record(
        db,
        user_id=user_id,
        actor=actor,
        action="merge",
        object_type="transaction_group",
        object_id=kept_id,
        before={"merged": before},
    )
    db.flush()
    transfers.separate(db, target)
    return kept_id, dropped_id


def merge_certain(
    db: Session,
    user_id: int,
    account_id: int,
    *,
    listed: Listed | None = None,
    actor: str = "duplicates",
) -> set[int]:
    """Merge the account's certain duplicates. Returns the IDs of the dropped groups. Pairs
    that can't be merged as they are (e.g. split differently) stay listed for the user."""
    dropped: set[int] = set()
    for _ in range(5):  # a booking known from three sources merges in two rounds
        sure = [p for p in find_pairs(db, user_id, account_id, listed) if p.sure]
        before = len(dropped)
        for p in sure:
            try:
                dropped.add(merge_groups(db, user_id, p.a.group_id, p.b.group_id, actor=actor)[1])
            except LedgerError:
                continue
        if len(dropped) == before:
            break
    return dropped


def dismiss_groups(db: Session, user_id: int, one: int, two: int) -> None:
    """Remember that two transactions are not the same booking."""
    a, b = _group(db, user_id, one), _group(db, user_id, two)
    for x, y in ((a, b), (b, a)):
        tx = x.splits[0]
        extra = dict(tx.extra or {})
        extra[DISMISSED] = sorted({*(extra.get(DISMISSED) or []), y.id})
        tx.extra = extra
    db.flush()


# --- the same account twice --------------------------------------------------------------------


@dataclass
class SameAccount:
    keep: Account
    drop: Account
    matched: int
    overlap: int  # bookings of the smaller side in the period both cover
    sure: bool


def _connections(db: Session, user_id: int) -> list[Any]:
    return [
        c
        for model in (BankConnection, BrokerConnection, OpenBankingConnection)
        for c in db.scalars(select(model).where(model.user_id == user_id))
    ]


def connected_ids(db: Session, user_id: int) -> set[int]:
    """Accounts a bank connection syncs into."""
    maps = [c.account_map or {} for c in _connections(db, user_id)]
    return {v for m in maps for v in m.values() if v is not None}


@dataclass
class Overlap:
    """How well two lists of bookings agree over the period both cover."""

    matched: int = 0
    amounts: int = 0  # different ones among the matches
    evident: int = 0  # matches where more than amount and day agrees
    smaller: int = 0
    larger: int = 0

    @property
    def possible(self) -> bool:
        # A PayPal account's payments are all on the bank account too, but as "PayPal" and
        # among many others.
        alike = self.evident * 2 >= self.matched or self.matched * 2 >= self.larger
        return self.matched >= 2 and self.matched >= self.smaller * SAME_ACCOUNT_SHARE and alike

    @property
    def sure(self) -> bool:
        return (
            self.possible
            and self.matched >= SAME_ACCOUNT_MATCHES
            and self.amounts >= SAME_ACCOUNT_AMOUNTS
            and self.matched * 2 >= self.larger
            and self.evident * 2 >= self.matched
        )


def _compare(a: list[Booking], b: list[Booking]) -> Overlap:
    a, b = [x for x in a if not x.pending], [x for x in b if not x.pending]
    if not a or not b:
        return Overlap()
    lo = max(min(x.day for x in a), min(x.day for x in b))
    hi = min(max(x.day for x in a), max(x.day for x in b))
    a, b = [x for x in a if lo <= x.day <= hi], [x for x in b if lo <= x.day <= hi]
    by_amount: dict[Decimal, list[Booking]] = defaultdict(list)
    for x in b:
        by_amount[x.amount].append(x)
    options = []
    for x in a:
        for y in by_amount.get(x.amount, []):
            days = abs((x.day - y.day).days)
            if days > WINDOW_DAYS or (x.ibans and y.ibans and not x.ibans & y.ibans):
                continue
            # The same transfer seen from its two ends isn't the same account.
            if x.group_id == y.group_id:
                continue
            evident = _evidence(x, y)
            if days <= NEAR_DAYS or evident:
                options.append((not evident, days, x.group_id, y.group_id, x.amount))
    used_a: set[int] = set()
    used_b: set[int] = set()
    amounts: set[Decimal] = set()
    evidence = 0
    for unclear, _days, ga, gb, amount in sorted(options):
        if ga not in used_a and gb not in used_b:
            used_a.add(ga)
            used_b.add(gb)
            amounts.add(amount)
            evidence += not unclear
    return Overlap(len(used_a), len(amounts), evidence, min(len(a), len(b)), max(len(a), len(b)))


def _different_accounts(db: Session, user_id: int) -> set[frozenset[int]]:
    user = db.get(User, user_id)
    raw = (user.settings or {}).get(DISMISSED_ACCOUNTS) if user else None
    return {frozenset(p) for p in raw or [] if isinstance(p, list)}


def _listed_apart(x: Account, y: Account, bx: list[Booking], by: list[Booking]) -> bool:
    """One source (a connection, Finanzguru) lists these as two accounts, with different
    bookings. The same references in both mean one account that was imported twice."""
    shared = {f for b in bx for f in b.sources(x.id)} & {f for b in by for f in b.sources(y.id)}
    if not shared - FILES:
        return False
    return not {r for b in bx for r in b.refs} & {r for b in by for r in b.refs}


def find_same_accounts(
    db: Session, user_id: int, account_id: int | None = None
) -> list[SameAccount]:
    """Own accounts that are the same account at the bank: they have the same bookings,
    whether they came from files, Finanzguru or bank connections."""
    db.flush()
    with_holdings = set(
        db.scalars(select(Holding.account_id).where(Holding.user_id == user_id).distinct())
    )
    accounts = [
        a
        for a in db.scalars(
            select(Account)
            .where(Account.user_id == user_id, Account.type.in_(OWN_ACCOUNT_TYPES))
            .order_by(Account.id)
        )
        if a.id not in with_holdings
    ]
    different = _different_accounts(db, user_id)
    # A bank lists each account once: two of one connection are two accounts.
    siblings = [{v for v in (c.account_map or {}).values() if v} for c in _connections(db, user_id)]
    cache: dict[int, list[Booking]] = {}

    def bookings(a: Account) -> list[Booking]:
        if a.id not in cache:
            cache[a.id] = _bookings(db, user_id, a.id)
        return cache[a.id]

    found: list[SameAccount] = []
    for i, x in enumerate(accounts):
        for y in accounts[i + 1 :]:
            if x.currency != y.currency or frozenset((x.id, y.id)) in different:
                continue
            if x.iban and y.iban and x.iban != y.iban:
                continue
            if any(x.id in s and y.id in s for s in siblings):
                continue
            bx, by = bookings(x), bookings(y)
            if any(b.other_id == y.id for b in bx):
                continue  # money moves between them: two accounts
            if _listed_apart(x, y, bx, by):
                continue
            o = _compare(bx, by)
            if o.possible:
                found.append(SameAccount(x, y, o.matched, o.smaller, o.sure))
    # An account resembling two others that don't resemble each other: let the user choose.
    like: dict[int, set[int]] = defaultdict(set)
    for s in found:
        like[s.keep.id].add(s.drop.id)
        like[s.drop.id].add(s.keep.id)
    for s in found:
        one, two = s.keep.id, s.drop.id
        s.sure = s.sure and like[one] - {two} == like[two] - {one}
    if account_id is None:
        return found
    return [s for s in found if account_id in (s.keep.id, s.drop.id)]


def dismiss_accounts(db: Session, user_id: int, one: int, two: int) -> None:
    """Remember that two accounts are different ones."""
    user = db.get(User, user_id)
    assert user is not None
    pairs = _different_accounts(db, user_id) | {frozenset((one, two))}
    user.settings = {
        **(user.settings or {}),
        DISMISSED_ACCOUNTS: sorted(sorted(p) for p in pairs),
    }
    db.flush()


def _hash(account_id: int, fingerprint: str, n: int) -> str:
    # Must equal importers.base.content_hashes.
    key = json.dumps([f"acct:{account_id}", fingerprint, n])
    return hashlib.sha256(key.encode()).hexdigest()


def _move_raw_records(db: Session, src: Account, dst: Account) -> list[tuple[int, int]]:
    """Move the statements' raw records, so later imports recognise them in the new account.

    A record's hash includes its account, so it is computed anew. Returns transactions
    (dst's, src's) that the very same record belongs to: the same file imported into both."""
    there = db.scalars(select(RawRecord).where(RawRecord.account_id == dst.id))
    taken: dict[str, RawRecord] = {r.content_hash: r for r in there}
    twins: list[tuple[int, int]] = []
    for raw in db.scalars(
        select(RawRecord).where(RawRecord.account_id == src.id).order_by(RawRecord.id)
    ).all():
        p = raw.payload
        fp = Entry(
            booking_date=date.fromisoformat(p["booking_date"]),
            amount=Decimal(p["amount"]),
            counterparty_iban=p.get("counterparty_iban"),
            purpose=p.get("purpose") or "",
            end_to_end_id=p.get("end_to_end_id"),
            pending=bool(p.get("pending")),
        ).fingerprint()
        # The occurrence number (two equal coffees on one day) is part of the hash.
        n = next((i for i in range(100) if _hash(src.id, fp, i) == raw.content_hash), None)
        if n is None:  # recorded by a version with another fingerprint: it stays as it is
            raw.account_id = dst.id
            continue
        new = _hash(dst.id, fp, n)
        other = taken.get(new)
        if other is not None and other.source == raw.source:
            if other.transaction_id and raw.transaction_id:
                twins.append((other.transaction_id, raw.transaction_id))
            elif raw.transaction_id:
                other.transaction_id = raw.transaction_id
            db.delete(raw)
            continue
        while new in taken:  # the same text from another source
            n += 1
            new = _hash(dst.id, fp, n)
        raw.account_id, raw.content_hash = dst.id, new
        taken[new] = raw
    db.flush()
    return twins


def _first_day(db: Session, account_id: int) -> date | None:
    return db.scalar(select(func.min(Transaction.date)).where(ledger.touching(account_id)))


def _transfers_with(action: dict[str, Any], account_id: int) -> bool:
    return action.get("type") == transfers.ACTION and str(action.get("value")) == str(account_id)


def merge_accounts(
    db: Session, user_id: int, src: Account, dst: Account, *, actor: str = "duplicates"
) -> int:
    """Move everything from `src` into `dst`, delete `src` and merge the bookings both had.

    The balance stays that of the account with the bank connection (it matches the bank's);
    without one, the opening balance of the account that goes back further counts.
    Returns how many duplicate bookings were merged."""
    if src.id == dst.id:
        raise LedgerError("choose another account to merge into")
    if not (ledger.is_own(src) and ledger.is_own(dst)):
        raise LedgerError("only two of your own accounts can be merged")
    if src.currency != dst.currency:
        raise LedgerError("accounts in different currencies can't be merged")
    between = db.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(ledger.naming(src.id), ledger.naming(dst.id))
    )
    if between:
        raise LedgerError(
            f"{between} transfer{'s' if between != 1 else ''} between these accounts: "
            "they are two accounts, not one. Delete or change the transfers first."
        )
    db.flush()
    src_id, dst_id, src_name = src.id, dst.id, src.name
    connected = connected_ids(db, user_id)
    # Without an opening date it was never aligned with the bank (a first sync under way).
    synced = next((a for a in (dst, src) if a.id in connected and a.opening_date), None)
    bank_balance = (
        ledger.balances(db, user_id, [synced.id], include_pending=False)[synced.id]
        if synced is not None
        else None
    )
    first = {a.id: _first_day(db, a.id) for a in (src, dst)}
    if bank_balance is None and (first[src_id] or date.max) < (first[dst_id] or date.max):
        dst.opening_balance, dst.opening_date = src.opening_balance, src.opening_date

    # Pair the bookings while it is still known which account each came from.
    known_twice = [
        (p.a.group_id, p.b.group_id)
        for p in _list_pairs(dst_id, _bookings(db, user_id, src_id), _bookings(db, user_id, dst_id))
        if p.sure
    ]
    for t in db.scalars(select(Transaction).where(ledger.naming(src_id))).all():
        if t.source_id == src_id:
            t.source = dst
        if t.destination_id == src_id:
            t.destination = dst
    twins = _move_raw_records(db, src, dst)
    for b in db.scalars(select(ImportBatch).where(ImportBatch.account_id == src_id)):
        b.account_id = dst_id
    for g in db.scalars(select(PiggyBank).where(PiggyBank.account_id == src_id)):
        g.account_id = dst_id
    days = set(db.scalars(select(Holding.valuation_date).where(Holding.account_id == dst_id)))
    for h in db.scalars(select(Holding).where(Holding.account_id == src_id)).all():
        if h.valuation_date in days:
            db.delete(h)  # dst has its own snapshot of that day
        else:
            h.account_id = dst_id
    for c in _connections(db, user_id):
        if src_id in (c.account_map or {}).values():
            c.account_map = {k: dst_id if v == src_id else v for k, v in c.account_map.items()}
    for prof in db.scalars(select(ImportProfile).where(ImportProfile.user_id == user_id)):
        if prof.config.get("account_id") == src_id:
            prof.config = {**prof.config, "account_id": dst_id}
    for rule in db.scalars(select(Rule).where(Rule.user_id == user_id)):
        if any(t.get("field") == "account" and t.get("value") == src_name for t in rule.triggers):
            rule.triggers = [
                {**t, "value": dst.name}
                if t.get("field") == "account" and t.get("value") == src_name
                else t
                for t in rule.triggers
            ]
        if any(_transfers_with(a, src_id) for a in rule.actions):
            rule.actions = [
                {**a, "value": str(dst_id)} if _transfers_with(a, src_id) else a
                for a in rule.actions
            ]
    user = db.get(User, user_id)
    declined = (user.settings or {}).get(transfers.DISMISSED) or [] if user else []
    if user is not None and src_id in declined:
        user.settings = {
            **(user.settings or {}),
            transfers.DISMISSED: sorted({dst_id if i == src_id else i for i in declined}),
        }
    if synced is src and src.iban:
        dst.iban, dst.bic = src.iban, src.bic or dst.bic
    for f in ("iban", "bic", "account_number", "role", "group", "color", "icon"):
        if not getattr(dst, f):
            setattr(dst, f, getattr(src, f))
    if src.notes and src.notes not in (dst.notes or ""):
        dst.notes = f"{dst.notes}\n{src.notes}".strip()
    dst.active = dst.active or src.active
    db.flush()
    db.delete(src)
    db.flush()

    merged = 0
    done: set[int] = set()
    same_record = [
        (a.group_id, b.group_id)
        for one, two in twins
        if (a := db.get(Transaction, one)) and (b := db.get(Transaction, two))
    ]
    for one, two in [*same_record, *known_twice]:
        if one == two or {one, two} & done:
            continue
        try:
            merge_groups(db, user_id, one, two, actor=actor)
            done.update((one, two))
            merged += 1
        except LedgerError:
            continue  # edited since: left for the user
    merged += len(merge_certain(db, user_id, dst_id, actor=actor))
    if bank_balance is not None:
        ours = ledger.balances(db, user_id, [dst_id], include_pending=False)[dst_id]
        dst.opening_balance = Decimal(dst.opening_balance or 0) + bank_balance - ours
        start = _first_day(db, dst_id)
        dst.opening_date = start - timedelta(days=1) if start else dst.opening_date
    audit.record(
        db,
        user_id=user_id,
        actor=actor,
        action="merge",
        object_type="account",
        object_id=dst_id,
        before={"merged": src_name},
        after={"name": dst.name, "duplicates_merged": merged},
    )
    db.flush()
    return merged


def merge_same_accounts(
    db: Session, user_id: int, account_id: int | None = None, *, actor: str = "duplicates"
) -> list[tuple[str, Account, int]]:
    """Merge accounts that are certainly the same (only the given one, if any). Returns
    (name of the account that went, the one it went into, duplicate bookings merged)."""
    out: list[tuple[str, Account, int]] = []
    while True:  # each merge changes what the others are compared with
        s = next((s for s in find_same_accounts(db, user_id, account_id) if s.sure), None)
        if s is None:
            return out
        name, keep = s.drop.name, s.keep
        out.append((name, keep, merge_accounts(db, user_id, s.drop, keep, actor=actor)))
        if account_id is not None:
            account_id = keep.id


def absorb(db: Session, user_id: int, account: Account) -> Account:
    """If another account is certainly the same one, merge them and tell the user.
    Returns the account that is left."""
    from tallied.notify.events import emit

    for name, keep, merged in merge_same_accounts(db, user_id, account.id):
        emit(
            db,
            user_id,
            "account.merged",
            f"{name} merged into {keep.name}",
            f"Both were the same bank account. {merged} duplicate "
            f"transaction{'s were' if merged != 1 else ' was'} merged; "
            "categories, tags and notes are kept.",
            link=f"/accounts/{keep.id}",
            data={"account_id": keep.id, "duplicates": merged},
        )
        account = keep
    return account
