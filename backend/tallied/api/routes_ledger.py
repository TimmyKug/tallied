"""Accounts, categories, tags and transactions."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from tallied import audit
from tallied.api.deps import Caller, require
from tallied.api.schemas import (
    AccountIn,
    AccountOut,
    AccountUpdate,
    BulkUpdate,
    CategoryIn,
    CategoryOut,
    CategoryUpdate,
    GroupIn,
    GroupOut,
    HoldingsIn,
    HoldingsOut,
    ImportFileOut,
    LinkIn,
    OriginOut,
    PartsIn,
    RawOut,
    SplitOut,
    SplitUpdate,
    TagIn,
    TagOut,
    TransactionPage,
)
from tallied.automation import transfers
from tallied.db import get_db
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
from tallied.domain import duplicates, holdings, ledger
from tallied.domain.currencies import Rates, Total
from tallied.domain.currency_codes import CURRENCIES
from tallied.domain.ledger import LedgerError, SplitSpec
from tallied.domain.origins import origin
from tallied.domain.search import SearchError, build_filter

router = APIRouter(prefix="/api", tags=["ledger"])


def _422(e: Exception) -> HTTPException:
    return HTTPException(422, str(e))


@router.get("/currencies")
def list_currencies(_: Caller = Depends(require("read"))) -> list[dict[str, str]]:
    """The currencies to choose from."""
    return [{"code": code, "name": name} for code, name in CURRENCIES.items()]


# --- accounts --------------------------------------------------------------------------------


def _account_out(
    acct: Account, balance: Decimal | None, valued_at: date | None = None
) -> AccountOut:
    out = AccountOut.model_validate(acct)
    out.balance = balance
    out.valued_at = valued_at
    return out


@router.get("/accounts", response_model=list[AccountOut])
def list_accounts(
    type: list[AccountType] | None = Query(None),
    include_inactive: bool = False,
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    stmt = select(Account).where(Account.user_id == caller.user.id)
    if type:
        stmt = stmt.where(Account.type.in_(type))
    if not include_inactive:
        stmt = stmt.where(Account.active.is_(True))
    accounts = db.scalars(stmt.order_by(Account.type, Account.name)).all()
    own = [a.id for a in accounts if a.type in OWN_ACCOUNT_TYPES]
    bal = holdings.values(db, caller.user.id, own)
    valued = holdings.market_values(db, caller.user.id, own)
    return [
        _account_out(a, bal.get(a.id), valued[a.id][1] if a.id in valued else None)
        for a in accounts
    ]


@router.post("/accounts", response_model=AccountOut, status_code=201)
def create_account(
    body: AccountIn,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    values = {**body.model_dump(), "currency": body.currency or caller.user.currency}
    acct = Account(user_id=caller.user.id, **values, aliases=[])
    acct.iban = ledger.normalize_iban(acct.iban)
    db.add(acct)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(409, "an account with this name already exists") from e
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="create",
        object_type="account",
        object_id=acct.id,
        after=values,
    )
    db.commit()
    bal = holdings.values(db, caller.user.id, [acct.id]).get(acct.id)
    return _account_out(acct, bal)


def _get_account(db: Session, caller: Caller, account_id: int) -> Account:
    acct = db.get(Account, account_id)
    if not acct or acct.user_id != caller.user.id:
        raise HTTPException(404, "account not found")
    return acct


@router.get("/accounts/{account_id}", response_model=AccountOut)
def get_account(
    account_id: int, caller: Caller = Depends(require("read")), db: Session = Depends(get_db)
):
    acct = _get_account(db, caller, account_id)
    valued = holdings.market_values(db, caller.user.id, [acct.id]).get(acct.id)
    return _account_out(
        acct,
        holdings.values(db, caller.user.id, [acct.id]).get(acct.id),
        valued[1] if valued else None,
    )


@router.patch("/accounts/{account_id}", response_model=AccountOut)
def update_account(
    account_id: int,
    body: AccountUpdate,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    acct = _get_account(db, caller, account_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("currency") is None:
        changes.pop("currency", None)
    before = {k: getattr(acct, k) for k in changes}
    if "currency" in changes:
        ledger.change_currency(db, acct, changes["currency"])
    for k, v in changes.items():
        setattr(acct, k, ledger.normalize_iban(v) if k == "iban" else v)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="update",
        object_type="account",
        object_id=acct.id,
        before=before,
        after=changes,
    )
    try:
        db.commit()
    except IntegrityError as e:
        raise HTTPException(409, "an account with this name already exists") from e
    return _account_out(acct, holdings.values(db, caller.user.id, [acct.id]).get(acct.id))


@router.delete("/accounts/{account_id}", status_code=204)
def delete_account(
    account_id: int,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    acct = _get_account(db, caller, account_id)
    used = db.scalar(select(func.count()).where(ledger.touching(acct.id)))
    if used:
        raise HTTPException(
            409, f"account has {used} transactions; deactivate it or merge it instead"
        )
    # Other accounts' own bookings of transfers with it: ordinary payments from now on.
    for tx in db.scalars(select(Transaction).where(ledger.naming(acct.id))).all():
        transfers.to_payment(db, tx)
    db.flush()
    db.delete(acct)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="delete",
        object_type="account",
        object_id=account_id,
        before={"name": acct.name},
    )
    db.commit()


@router.post("/accounts/{account_id}/reset")
def reset_account(
    account_id: int,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    """Empty an account: delete all its transactions, forget its imported rows so the same
    files can be imported again, and clear its opening balance. A transfer stays in the other
    account if that has its own booking of it. The account itself stays."""
    from sqlalchemy import delete, update

    acct = _get_account(db, caller, account_id)
    if acct.type not in OWN_ACCOUNT_TYPES:
        raise HTTPException(422, "only your own accounts can be reset")
    group_ids = set(
        db.scalars(
            select(Transaction.group_id).where(
                Transaction.user_id == caller.user.id, ledger.touching(acct.id)
            )
        )
    )
    groups = (
        db.scalars(select(TransactionGroup).where(TransactionGroup.id.in_(group_ids))).all()
        if group_ids
        else []
    )
    for g in groups:
        db.delete(g)
    db.flush()
    db.execute(delete(RawRecord).where(RawRecord.account_id == acct.id))
    # Rows other accounts imported that pointed at the deleted bookings are retried next time.
    db.execute(
        delete(RawRecord).where(
            RawRecord.user_id == caller.user.id, RawRecord.transaction_id.is_(None)
        )
    )
    db.execute(
        update(ImportBatch)
        .where(ImportBatch.account_id == acct.id, ImportBatch.status != "undone")
        .values(status="undone")
    )
    before = {"opening_balance": str(acct.opening_balance), "opening_date": acct.opening_date}
    acct.opening_balance = Decimal(0)
    acct.opening_date = None
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="reset",
        object_type="account",
        object_id=acct.id,
        before={**before, "deleted_groups": len(groups)},
    )
    db.commit()
    return {"deleted": len(groups)}


@router.post("/accounts/{account_id}/merge-into/{target_id}", response_model=AccountOut)
def merge_account(
    account_id: int,
    target_id: int,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    """Merge a counterparty into another (e.g. "REWE 1234" into "REWE"), or one of your own
    accounts into another that is the same account at the bank: its transactions move over
    and those both had are merged."""
    src, dst = _get_account(db, caller, account_id), _get_account(db, caller, target_id)
    if src.type in OWN_ACCOUNT_TYPES and dst.type in OWN_ACCOUNT_TYPES:
        try:
            duplicates.merge_accounts(db, caller.user.id, src, dst, actor=caller.actor)
        except LedgerError as e:
            raise _422(e) from e
        db.commit()
        return _account_out(dst, holdings.values(db, caller.user.id, [dst.id]).get(dst.id))
    if src.type != dst.type or src.type in OWN_ACCOUNT_TYPES or src.id == dst.id:
        raise HTTPException(
            422, "only accounts of the same kind can be merged: two payees or two of your own"
        )
    db.query(Transaction).filter(Transaction.source_id == src.id).update(
        {Transaction.source_id: dst.id}
    )
    db.query(Transaction).filter(Transaction.destination_id == src.id).update(
        {Transaction.destination_id: dst.id}
    )
    dst.aliases = sorted(str(a) for a in {*(dst.aliases or []), src.name, *(src.aliases or [])})
    if not dst.iban and src.iban:
        dst.iban = src.iban
    db.delete(src)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="merge",
        object_type="account",
        object_id=dst.id,
        before={"merged": src.name},
    )
    db.commit()
    return _account_out(dst, None)


@router.get("/accounts/{account_id}/history")
def account_history(
    account_id: int,
    start: date | None = None,
    end: date | None = None,
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    """Daily balance of an own account between start and end (for charts).

    Defaults to the last year; never starts before the account's first transaction."""
    from datetime import timedelta

    acct = _get_account(db, caller, account_id)
    if acct.type not in OWN_ACCOUNT_TYPES:
        raise HTTPException(422, "history is only available for your own accounts")
    end = end or date.today()
    start = start or end - timedelta(days=365)
    first = db.scalar(select(func.min(Transaction.date)).where(ledger.touching(acct.id)))
    if first and start < first - timedelta(days=1):
        start = first - timedelta(days=1)
    if (end - start).days > 3660:
        raise HTTPException(422, "at most 10 years at a time")

    opening = ledger.balances(db, caller.user.id, [acct.id], at=start - timedelta(days=1))[acct.id]
    deltas = ledger.daily_changes(db, acct, start, end)
    out, bal, day = [], opening, start
    while day <= end:
        bal += deltas.get(day, Decimal(0))
        out.append({"date": day.isoformat(), "balance": str(bal)})
        day += timedelta(days=1)
    return out


def _holdings_out(db: Session, acct: Account) -> HoldingsOut:
    rows = holdings.latest(db, acct.id)
    return HoldingsOut(
        account_id=acct.id,
        valuation_date=rows[0].valuation_date if rows else None,
        total=sum((r.market_value for r in rows), Decimal(0)),
        positions=rows,  # type: ignore[arg-type]
        history=holdings.history(db, acct.id),
    )


@router.get("/accounts/{account_id}/holdings", response_model=HoldingsOut)
def get_holdings(
    account_id: int, caller: Caller = Depends(require("read")), db: Session = Depends(get_db)
):
    """The depot's latest holdings snapshot and its value over time."""
    acct = _get_account(db, caller, account_id)
    return _holdings_out(db, acct)


@router.put("/accounts/{account_id}/holdings", response_model=HoldingsOut)
def put_holdings(
    account_id: int,
    body: HoldingsIn,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    """Enter holdings by hand (replaces that day's snapshot). An empty list clears the day."""
    acct = _get_account(db, caller, account_id)
    if acct.type not in OWN_ACCOUNT_TYPES:
        raise HTTPException(422, "holdings belong to one of your own accounts")
    day = body.valuation_date or date.today()
    if day > date.today():
        raise HTTPException(422, "the valuation date can't be in the future")
    positions = [holdings.Position(**p.model_dump()) for p in body.positions]
    try:
        holdings.replace_snapshot(db, acct, positions, day, source="manual")
    except holdings.HoldingError as e:
        raise HTTPException(422, str(e)) from e
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="update",
        object_type="holdings",
        object_id=acct.id,
        after={"valuation_date": day.isoformat(), "positions": len(positions)},
    )
    db.commit()
    return _holdings_out(db, acct)


# --- categories, tags ------------------------------------------------------------------------


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(caller: Caller = Depends(require("read")), db: Session = Depends(get_db)):
    return db.scalars(
        select(Category).where(Category.user_id == caller.user.id).order_by(Category.name)
    ).all()


@router.post("/categories", response_model=CategoryOut, status_code=201)
def create_category(
    body: CategoryIn,
    caller: Caller = Depends(require("write:annotations")),
    db: Session = Depends(get_db),
):
    cat = Category(user_id=caller.user.id, **body.model_dump())
    db.add(cat)
    try:
        db.commit()
    except IntegrityError as e:
        raise HTTPException(409, "category exists") from e
    return cat


@router.patch("/categories/{category_id}", response_model=CategoryOut)
def update_category(
    category_id: int,
    body: CategoryUpdate,
    caller: Caller = Depends(require("write:annotations")),
    db: Session = Depends(get_db),
):
    cat = db.get(Category, category_id)
    if not cat or cat.user_id != caller.user.id:
        raise HTTPException(404, "category not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(cat, k, v)
    if cat.parent_id == cat.id:
        raise HTTPException(422, "a category can't be its own parent")
    db.commit()
    return cat


@router.delete("/categories/{category_id}", status_code=204)
def delete_category(
    category_id: int,
    caller: Caller = Depends(require("write:annotations")),
    db: Session = Depends(get_db),
):
    cat = db.get(Category, category_id)
    if not cat or cat.user_id != caller.user.id:
        raise HTTPException(404, "category not found")
    db.delete(cat)
    db.commit()


@router.get("/tags", response_model=list[TagOut])
def list_tags(caller: Caller = Depends(require("read")), db: Session = Depends(get_db)):
    return db.scalars(select(Tag).where(Tag.user_id == caller.user.id).order_by(Tag.name)).all()


@router.post("/tags", response_model=TagOut, status_code=201)
def create_tag(
    body: TagIn,
    caller: Caller = Depends(require("write:annotations")),
    db: Session = Depends(get_db),
):
    tag = Tag(user_id=caller.user.id, **body.model_dump())
    db.add(tag)
    try:
        db.commit()
    except IntegrityError as e:
        raise HTTPException(409, "tag exists") from e
    return tag


@router.delete("/tags/{tag_id}", status_code=204)
def delete_tag(
    tag_id: int,
    caller: Caller = Depends(require("write:annotations")),
    db: Session = Depends(get_db),
):
    tag = db.get(Tag, tag_id)
    if not tag or tag.user_id != caller.user.id:
        raise HTTPException(404, "tag not found")
    db.delete(tag)
    db.commit()


# --- transactions ----------------------------------------------------------------------------

_SPLIT_LOAD = ledger.split_load()


@router.get("/transactions", response_model=TransactionPage)
def list_transactions(
    q: str = "",
    account_id: int | None = None,
    limit: int = Query(50, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    try:
        cond = build_filter(q, caller.user.id)
    except (SearchError, ValueError) as e:
        raise _422(e) from e
    base = [Transaction.user_id == caller.user.id, cond]
    if account_id is not None:
        base.append(ledger.touching(account_id))
    total = db.scalar(select(func.count()).select_from(Transaction).where(*base)) or 0
    whole = db.scalar(select(func.count(Transaction.group_id.distinct())).where(*base)) or 0
    own = [account_id] if account_id is not None else ledger.own_account_ids(db, caller.user.id)
    signed = ledger.signed_amount_for(own) if own else None
    rows = (
        db.execute(
            select(
                Transaction.currency,
                Transaction.date,
                func.sum(func.greatest(signed, 0)),
                func.sum(func.least(signed, 0)),
            )
            .where(*base)
            .group_by(Transaction.currency, Transaction.date)
        ).all()
        if signed is not None
        else []
    )
    found = {r[0] for r in rows}
    currency = found.pop() if len(found) == 1 else caller.user.currency
    rates = Rates(db, currency)
    sum_in, sum_out = Total(rates), Total(rates)
    for booked_in, day, plus, minus in rows:
        sum_in.add(Decimal(plus), booked_in, day)
        sum_out.add(-Decimal(minus), booked_in, day)
    items = db.scalars(
        select(Transaction)
        .where(*base)
        .options(*_SPLIT_LOAD)
        # Parts of one transaction stay together, in their own order.
        .order_by(
            Transaction.date.desc(), Transaction.group_id.desc(), Transaction.order, Transaction.id
        )
        .limit(limit)
        .offset(offset)
    ).all()
    return TransactionPage(
        items=items,  # pyright: ignore[reportArgumentType] - validated from ORM objects
        total=total,
        transactions=whole,
        sum_in=sum_in.value,
        sum_out=sum_out.value,
        currency=currency,
        unconverted=sorted({*sum_in.unconverted, *sum_out.unconverted}),
    )


def _spec(s: Any) -> SplitSpec:
    return SplitSpec(**s.model_dump())


@router.post("/transactions", response_model=GroupOut, status_code=201)
def create_transaction(
    body: GroupIn,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    from tallied.automation.pipeline import process_new

    try:
        group = ledger.create_group(
            db,
            caller.user.id,
            [_spec(s) for s in body.splits],
            title=body.title,
            created_by="user" if caller.acts_as_owner else caller.actor,
            lock_fields=caller.acts_as_owner,
        )
    except LedgerError as e:
        raise _422(e) from e
    process_new(db, caller.user.id, group.splits, notify=False)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="create",
        object_type="transaction_group",
        object_id=group.id,
        after=body.model_dump(),
    )
    db.commit()
    return ledger.load_group(db, caller.user.id, group.id)


@router.get("/transactions/{split_id}", response_model=GroupOut)
def get_transaction(
    split_id: int, caller: Caller = Depends(require("read")), db: Session = Depends(get_db)
):
    tx = db.get(Transaction, split_id)
    if not tx or tx.user_id != caller.user.id:
        raise HTTPException(404, "transaction not found")
    return ledger.load_group(db, caller.user.id, tx.group_id)


@router.get("/transactions/{split_id}/similar")
def similar_uncategorized(
    split_id: int, caller: Caller = Depends(require("read")), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Other uncategorised transactions with the same payee, to file them in one go."""
    from tallied.automation.memory import counterparty_of

    tx = db.get(Transaction, split_id)
    if not tx or tx.user_id != caller.user.id:
        raise HTTPException(404, "transaction not found")
    cp = counterparty_of(tx)
    if cp is None:
        return {"payee": None, "ids": []}
    rows = db.scalars(
        select(Transaction)
        .where(
            Transaction.user_id == caller.user.id,
            Transaction.id != tx.id,
            Transaction.category_id.is_(None),
            ledger.not_a_refund(),
            (Transaction.source_id == cp.id) | (Transaction.destination_id == cp.id),
        )
        .order_by(Transaction.date.desc())
        .limit(1000)
    ).all()
    ids = [r.id for r in rows if not (r.provenance or {}).get("category_id", {}).get("locked")]
    return {"payee": cp.name, "ids": ids}


@router.get("/transactions/{split_id}/refund-candidates", response_model=list[SplitOut])
def refund_candidates(
    split_id: int,
    q: str = "",
    limit: int = Query(20, ge=1, le=100),
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    """What this part could be linked to: for an expense, money that came in and fits what is
    left of it; for money that came in, expenses it fits into. Same amount first, then the
    nearest date."""
    tx = db.get(Transaction, split_id)
    if not tx or tx.user_id != caller.user.id:
        raise HTTPException(404, "transaction not found")
    try:
        conds = [Transaction.user_id == caller.user.id, build_filter(q, caller.user.id)]
    except (SearchError, ValueError) as e:
        raise _422(e) from e
    conds.append(Transaction.currency == tx.currency)
    if tx.type == TransactionType.WITHDRAWAL:
        room = Decimal(tx.amount) - tx.refunded
        conds += [
            Transaction.type == TransactionType.DEPOSIT,
            Transaction.refund_of_id.is_(None),
            Transaction.amount <= room,
        ]
    elif tx.type == TransactionType.DEPOSIT:
        room = Decimal(tx.amount)
        conds += [
            Transaction.type == TransactionType.WITHDRAWAL,
            ledger.net_amount() >= room,
        ]
    else:
        return []
    return db.scalars(
        select(Transaction)
        .where(*conds)
        .options(*_SPLIT_LOAD)
        .order_by(
            (Transaction.amount == room).desc(),
            func.abs(Transaction.date - tx.date),
            Transaction.id.desc(),
        )
        .limit(limit)
    ).all()


@router.get("/transactions/{split_id}/raw", response_model=list[RawOut])
def raw_data(
    split_id: int,
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    """The original data of the whole transaction, as banks and files listed it, oldest
    first. Empty if no import lists it."""
    tx = _own_transaction(db, caller, split_id)
    raws = db.scalars(
        select(RawRecord)
        .where(
            RawRecord.user_id == caller.user.id,
            RawRecord.transaction_id.in_([t.id for t in tx.group.splits]),
        )
        .options(joinedload(RawRecord.batch).joinedload(ImportBatch.file))
        .order_by(RawRecord.id)
    )
    return [
        RawOut(
            origin=OriginOut.model_validate(
                origin(r.source, r.batch.filename if r.batch else None, r.received_at)
            ),
            pending=bool(r.payload.get("pending")),
            original=r.payload.get("original"),
            fields={
                k: v
                for k, v in r.payload.items()
                if k != "original" and v not in (None, "", [], {}, False)
            },
            file=ImportFileOut(batch_id=r.batch.id, size=r.batch.file.size)
            if r.batch and r.batch.file
            else None,
        )
        for r in raws
    ]


@router.get("/transactions/{split_id}/link-candidates", response_model=list[SplitOut])
def link_candidates(
    split_id: int,
    q: str = "",
    limit: int = Query(20, ge=1, le=100),
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    """What could be the other side of this transfer: money that arrived in another of your
    accounts, or left one. Same amount first, then the nearest date."""
    tx = _own_transaction(db, caller, split_id)
    try:
        conds = [Transaction.user_id == caller.user.id, build_filter(q, caller.user.id)]
    except (SearchError, ValueError) as e:
        raise _422(e) from e
    return db.scalars(
        select(Transaction)
        .where(*conds, *transfers.candidates(tx))
        .options(*_SPLIT_LOAD)
        .order_by(
            and_(Transaction.amount == tx.amount, Transaction.currency == tx.currency).desc(),
            func.abs(Transaction.date - tx.date),
            Transaction.id.desc(),
        )
        .limit(limit)
    ).all()


@router.put("/transactions/{split_id}/link", response_model=GroupOut)
def link_transactions(
    split_id: int,
    body: LinkIn,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    """Make two transactions the two sides of one transfer. Both stay, each in its account."""
    tx, other = _own_transaction(db, caller, split_id), _own_transaction(db, caller, body.other_id)
    try:
        transfers.link(db, tx, other, "user" if caller.acts_as_owner else caller.actor)
    except LedgerError as e:
        raise _422(e) from e
    _audit_link(db, caller, "link", tx, other.id)
    db.commit()
    return ledger.load_group(db, caller.user.id, tx.group_id)


@router.delete("/transactions/{split_id}/link", response_model=GroupOut)
def unlink_transactions(
    split_id: int,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    """Undo a link: the two become ordinary spending and income, and stay that way."""
    tx = _own_transaction(db, caller, split_id)
    other_id = tx.linked_id
    try:
        transfers.unlink(db, tx, "user" if caller.acts_as_owner else caller.actor)
    except LedgerError as e:
        raise _422(e) from e
    _audit_link(db, caller, "unlink", tx, other_id)
    db.commit()
    return ledger.load_group(db, caller.user.id, tx.group_id)


def _own_transaction(db: Session, caller: Caller, split_id: int) -> Transaction:
    tx = db.get(Transaction, split_id)
    if not tx or tx.user_id != caller.user.id:
        raise HTTPException(404, "transaction not found")
    return tx


def _audit_link(
    db: Session, caller: Caller, action: str, tx: Transaction, other_id: int | None
) -> None:
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action=action,
        object_type="transaction",
        object_id=tx.id,
        after={"other": other_id},
    )


ANNOTATION_FIELDS = {"description", "category_id", "budget_id", "tags", "notes", "reviewed"}
LEDGER_FIELDS = {"date", "amount", "source_id", "destination_id", "pending"}


def _set_field(tx: Transaction, field: str, value: Any, caller: Caller) -> bool:
    """Set an annotation field honouring locks. Returns True if changed."""
    prov = dict(tx.provenance or {})
    lock = prov.get(field, {})
    if lock.get("locked") and not caller.acts_as_owner:
        raise HTTPException(409, f"{field} was set by the owner and is locked")
    current = [t.name for t in tx.tags] if field == "tags" else getattr(tx, field)
    if field == "tags":
        if sorted(current) == sorted(value):
            return False
    elif current == value:
        return False
    if field != "tags":
        setattr(tx, field, value)
    owner = caller.acts_as_owner
    prov[field] = {"by": "user" if owner else caller.actor, "locked": owner}
    tx.provenance = prov
    return True


def _annotate(db: Session, tx: Transaction, data: dict[str, Any], caller: Caller) -> None:
    """Set the given description, notes, category, budget and tags (resolves category_name)."""
    if data.get("category_name"):
        data["category_id"] = ledger.get_or_create_category(
            db, caller.user.id, data["category_name"]
        ).id
    if data.get("clear_category"):
        data["category_id"] = None
    if data.get("category_id") is not None:
        cat = db.get(Category, data["category_id"])
        if not cat or cat.user_id != caller.user.id:
            raise LedgerError("category not found")
    for f in ("description", "notes", "reviewed"):
        if data.get(f) is not None:
            _set_field(tx, f, data[f], caller)
    for f in ("category_id", "budget_id"):
        if f in data:
            _set_field(tx, f, data[f], caller)
    if data.get("tags") is not None and _set_field(tx, "tags", data["tags"], caller):
        tx.tags = ledger.get_or_create_tags(db, caller.user.id, data["tags"])


@router.put("/transactions/{split_id}/split", response_model=GroupOut)
def split_transaction(
    split_id: int,
    body: PartsIn,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    """Divide a transaction into parts with their own category, tags and notes.

    The parts replace the current ones and must add up to the transaction's amount, which
    stays as the bank booked it. Send one part to undo a split."""
    tx = db.get(Transaction, split_id)
    if not tx or tx.user_id != caller.user.id:
        raise HTTPException(404, "transaction not found")
    db.execute(
        select(TransactionGroup.id).where(TransactionGroup.id == tx.group_id).with_for_update()
    )
    group = ledger.load_group(db, caller.user.id, tx.group_id)
    if group is None:
        raise HTTPException(404, "transaction not found")
    before = GroupOut.model_validate(group).model_dump(mode="json")
    try:
        parts = ledger.split_group(db, group, [(p.id, p.amount) for p in body.parts])
        for part, given in zip(parts, body.parts, strict=True):
            data = given.model_dump(exclude_unset=True, exclude={"id", "amount"})
            if data.get("category_id") is None and data.get("category_name"):
                data.pop("category_id", None)
            _annotate(db, part, data, caller)
            # Re-importing a file with its own split must not undo this one.
            part.provenance = {
                **(part.provenance or {}),
                "split": {
                    "by": "user" if caller.acts_as_owner else caller.actor,
                    "locked": caller.acts_as_owner,
                },
            }
    except LedgerError as e:
        raise _422(e) from e
    db.flush()
    after = GroupOut.model_validate(ledger.load_group(db, caller.user.id, group.id))
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="split",
        object_type="transaction_group",
        object_id=group.id,
        before=before,
        after=after.model_dump(mode="json"),
    )
    db.commit()
    return after


@router.patch("/transactions/{split_id}", response_model=GroupOut)
def update_transaction(
    split_id: int,
    body: SplitUpdate,
    caller: Caller = Depends(require("write:annotations")),
    db: Session = Depends(get_db),
):
    tx = db.scalar(select(Transaction).where(Transaction.id == split_id).options(*_SPLIT_LOAD))
    if not tx or tx.user_id != caller.user.id:
        raise HTTPException(404, "transaction not found")
    data = body.model_dump(exclude_unset=True)
    if (set(data) & LEDGER_FIELDS or "source_name" in data or "destination_name" in data) and (
        not caller.allows("write:transactions")
    ):
        raise HTTPException(403, "changing amount, date or accounts needs write:transactions")
    before = audit.jsonable(
        {
            k: ([t.name for t in tx.tags] if k == "tags" else getattr(tx, k, None))
            for k in data
            if k
            not in ("unlock", "category_name", "clear_category", "source_name", "destination_name")
        }
    )
    try:
        for f in data.get("unlock") or []:
            if caller.acts_as_owner and f in (tx.provenance or {}):
                prov = dict(tx.provenance)
                prov[f] = {**prov[f], "locked": False}
                tx.provenance = prov
        _annotate(db, tx, data, caller)
        # Ledger fields (owner or write:transactions only). They belong to the whole
        # transaction: its parts share them, and only a new split divides the amount.
        whole = list(tx.group.splits)
        if data.get("amount") is not None and data["amount"] != tx.amount:
            if len(whole) > 1:
                raise LedgerError("this transaction is split; change the split instead")
            tx.amount = data["amount"]
        for f in ("date", "pending"):
            if data.get(f) is not None:
                for part in whole:
                    setattr(part, f, data[f])
        if "refund_of_id" in data:
            if data["refund_of_id"] is not None:
                expense = db.get(Transaction, data["refund_of_id"])
                if not expense or expense.user_id != caller.user.id:
                    raise LedgerError("expense not found")
            _set_field(tx, "refund_of_id", data["refund_of_id"], caller)
        if any(
            k in data for k in ("source_id", "destination_id", "source_name", "destination_name")
        ):
            src = (
                ledger.get_account(db, caller.user.id, data["source_id"])
                if data.get("source_id")
                else ledger.get_or_create_counterparty(
                    db, caller.user.id, AccountType.REVENUE, data["source_name"]
                )
                if data.get("source_name")
                else tx.source
            )
            dst = (
                ledger.get_account(db, caller.user.id, data["destination_id"])
                if data.get("destination_id")
                else ledger.get_or_create_counterparty(
                    db, caller.user.id, AccountType.EXPENSE, data["destination_name"]
                )
                if data.get("destination_name")
                else tx.destination
            )
            new_type = ledger.infer_type(src, dst)
            if (src.id, dst.id) != (tx.source_id, tx.destination_id) and tx.side:
                # Not that transfer any more; the other account keeps its own booking.
                if tx.linked_id and (other := db.get(Transaction, tx.linked_id)):
                    other.linked_id = None
                tx.side = tx.linked_id = None
            if len(whole) > 1 and new_type != tx.type:
                raise LedgerError("only income and expenses can be split; undo the split first")
            for part in whole:
                part.type = new_type
                part.source, part.destination = src, dst
                if caller.acts_as_owner:
                    # Rules must not turn it back into a transfer (or into another one).
                    part.provenance = {
                        **(part.provenance or {}),
                        transfers.FIELD: {"by": "user", "locked": True},
                    }
        db.flush()
        for part in whole:
            ledger.check_refunds(db, part)
    except LedgerError as e:
        raise _422(e) from e
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="update",
        object_type="transaction",
        object_id=tx.id,
        before=before,
        after=audit.jsonable({k: v for k, v in data.items() if k != "unlock"}),
    )
    db.commit()
    # A part's category says what that part was for, not what the payee usually is.
    if caller.acts_as_owner and data.get("category_id") and len(whole) == 1:
        from tallied.automation.memory import remember_category

        remember_category(db, tx)
        db.commit()
    return ledger.load_group(db, caller.user.id, tx.group_id)


@router.delete("/transactions/{split_id}", status_code=204)
def delete_transaction(
    split_id: int,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    """Deletes the whole transaction group the split belongs to."""
    tx = db.get(Transaction, split_id)
    if not tx or tx.user_id != caller.user.id:
        raise HTTPException(404, "transaction not found")
    group = db.get(TransactionGroup, tx.group_id)
    snapshot = GroupOut.model_validate(ledger.load_group(db, caller.user.id, tx.group_id))
    db.delete(group)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="delete",
        object_type="transaction_group",
        object_id=tx.group_id,
        before=snapshot.model_dump(mode="json"),
    )
    db.commit()


@router.post("/transactions/bulk", response_model=list[SplitOut])
def bulk_update(
    body: BulkUpdate,
    caller: Caller = Depends(require("write:annotations")),
    db: Session = Depends(get_db),
):
    txs = db.scalars(
        select(Transaction)
        .where(Transaction.user_id == caller.user.id, Transaction.id.in_(body.ids))
        .options(*_SPLIT_LOAD)
    ).all()
    category_id = body.category_id
    if body.category_name:
        category_id = ledger.get_or_create_category(db, caller.user.id, body.category_name).id
    add = ledger.get_or_create_tags(db, caller.user.id, body.add_tags)
    remove = {t.lower() for t in body.remove_tags}
    skipped = 0
    for tx in txs:
        try:
            if category_id is not None:
                _set_field(tx, "category_id", category_id, caller)
            if body.budget_id is not None:
                _set_field(tx, "budget_id", body.budget_id, caller)
            if body.reviewed is not None:
                _set_field(tx, "reviewed", body.reviewed, caller)
            if add or remove:
                names = [t.name for t in tx.tags if t.name.lower() not in remove]
                names += [t.name for t in add if t.name not in names]
                if _set_field(tx, "tags", names, caller):
                    tx.tags = [t for t in tx.tags if t.name.lower() not in remove] + [
                        t for t in add if t not in tx.tags
                    ]
        except HTTPException:
            skipped += 1
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="bulk_update",
        object_type="transaction",
        object_id=None,
        after={**body.model_dump(mode="json"), "skipped_locked": skipped},
    )
    db.commit()
    return txs
