"""Possible duplicates: the same booking or the same bank account known twice."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from tallied.api.deps import Caller, require
from tallied.api.schemas import SplitOut
from tallied.db import get_db
from tallied.db.models import Account, Transaction
from tallied.domain import duplicates, ledger
from tallied.domain.ledger import LedgerError

router = APIRouter(prefix="/api/duplicates", tags=["duplicates"])

#: Pairs listed at once; the count is always complete.
LIMIT = 200


class AccountPair(BaseModel):
    keep_id: int
    keep: str
    drop_id: int
    drop: str
    matched: int
    overlap: int
    sure: bool


class TransactionPair(BaseModel):
    a: SplitOut
    b: SplitOut
    days: int
    sure: bool


class DuplicatesOut(BaseModel):
    count: int
    # How many "merge all" would merge without asking further.
    sure: int
    accounts: list[AccountPair]
    transactions: list[TransactionPair]


class PairsIn(BaseModel):
    """Pairs of transaction (split) IDs."""

    transactions: list[tuple[int, int]] = Field(min_length=1, max_length=1000)


class DismissIn(BaseModel):
    transactions: list[tuple[int, int]] = Field(default_factory=list, max_length=1000)
    accounts: list[tuple[int, int]] = Field(default_factory=list, max_length=100)


def _all_pairs(db: Session, user_id: int) -> list[duplicates.Pair]:
    """Every own account's pairs; one of two transfers shows up in two accounts."""
    out: dict[frozenset[int], duplicates.Pair] = {}
    for account_id in ledger.own_account_ids(db, user_id):
        for p in duplicates.find_pairs(db, user_id, account_id):
            key = frozenset((p.a.group_id, p.b.group_id))
            if key not in out or p.sure:
                out[key] = p
    return sorted(out.values(), key=lambda p: (p.a.day, p.a.group_id), reverse=True)


def _group_id(db: Session, caller: Caller, split_id: int) -> int:
    tx = db.get(Transaction, split_id)
    if not tx or tx.user_id != caller.user.id:
        raise HTTPException(404, "transaction not found")
    return tx.group_id


@router.get("", response_model=DuplicatesOut)
def list_duplicates(
    caller: Caller = Depends(require("read")), db: Session = Depends(get_db)
) -> Any:
    accounts = duplicates.find_same_accounts(db, caller.user.id)
    pairs = _all_pairs(db, caller.user.id)
    shown = pairs[:LIMIT]
    txs = {
        t.id: t
        for t in db.scalars(
            select(Transaction).where(
                Transaction.id.in_([i for p in shown for i in (p.a.tx_id, p.b.tx_id)])
            )
        )
    }
    return {
        "count": len(accounts) + len(pairs),
        "sure": sum(1 for x in [*accounts, *pairs] if x.sure),
        "accounts": [
            {
                "keep_id": s.keep.id,
                "keep": s.keep.name,
                "drop_id": s.drop.id,
                "drop": s.drop.name,
                "matched": s.matched,
                "overlap": s.overlap,
                "sure": s.sure,
            }
            for s in accounts
        ],
        "transactions": [
            {"a": txs[p.a.tx_id], "b": txs[p.b.tx_id], "days": p.days, "sure": p.sure}
            for p in shown
        ],
    }


@router.post("/merge")
def merge(
    body: PairsIn,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Merge pairs of transactions that are the same booking. The one that knows more is
    kept and gets the other's tags, notes, category and bank references."""
    kept: list[int] = []
    try:
        for one, two in body.transactions:
            a, b = _group_id(db, caller, one), _group_id(db, caller, two)
            group_id, _ = duplicates.merge_groups(db, caller.user.id, a, b, actor=caller.actor)
            group = ledger.load_group(db, caller.user.id, group_id)
            assert group is not None
            kept.append(group.splits[0].id)
    except LedgerError as e:
        raise HTTPException(422, str(e)) from e
    db.commit()
    return {"merged": len(kept), "kept": kept}


@router.post("/merge-certain")
def merge_certain(
    caller: Caller = Depends(require("write:transactions")), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Merge everything that is certainly a duplicate, as an import or bank sync does."""
    accounts = merged = 0
    uid = caller.user.id
    for s in duplicates.find_same_accounts(db, uid):
        if s.sure:
            merged += duplicates.merge_accounts(db, uid, s.drop, s.keep, actor=caller.actor)
            accounts += 1
    for account_id in ledger.own_account_ids(db, uid):
        merged += len(duplicates.merge_certain(db, uid, account_id, actor=caller.actor))
    db.commit()
    return {"accounts": accounts, "transactions": merged}


@router.post("/dismiss", status_code=204)
def dismiss(
    body: DismissIn,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
) -> None:
    """These are not duplicates: don't suggest or merge them again."""
    for one, two in body.transactions:
        a, b = _group_id(db, caller, one), _group_id(db, caller, two)
        duplicates.dismiss_groups(db, caller.user.id, a, b)
    for one, two in body.accounts:
        for i in (one, two):
            acct = db.get(Account, i)
            if acct is None or acct.user_id != caller.user.id:
                raise HTTPException(404, "account not found")
        duplicates.dismiss_accounts(db, caller.user.id, one, two)
    db.commit()
