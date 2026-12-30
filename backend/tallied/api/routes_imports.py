"""File imports (CSV, camt, MT940), import history, CSV profiles, FinTS bank connections and
broker connections (Trade Republic)."""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, NamedTuple
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, joinedload

from tallied import audit
from tallied.api.deps import Caller, require, require_session_or_admin
from tallied.automation import transfers
from tallied.db import get_db
from tallied.db.models import (
    OWN_ACCOUNT_TYPES,
    Account,
    AccountType,
    BankConnection,
    BrokerConnection,
    ImportBatch,
    ImportFile,
    ImportProfile,
    RawRecord,
    Transaction,
    TransactionGroup,
)
from tallied.domain import duplicates, ledger
from tallied.domain.currency_codes import stated
from tallied.importers.base import Entry, ImportErrorMessage
from tallied.importers.camt import parse_camt
from tallied.importers.csv_import import (
    is_xlsx,
    known_source,
    parse_csv,
    sniff,
    statement_iban,
    xlsx_to_csv,
)
from tallied.importers.finanzguru import FinanzguruFile, is_finanzguru, parse_finanzguru
from tallied.importers.firefly import FireflyAccount, FireflyFile, is_firefly, parse_firefly
from tallied.importers.mt940_import import parse_mt940
from tallied.importers.pipeline import ImportStats, import_entries
from tallied.importers.shared import SOURCES, SharedFile
from tallied.importers.shared.booking import import_group, undo_records
from tallied.importers.shared.splitwise import is_splitwise, parse_splitwise
from tallied.importers.shared.tricount import fetch_registry, parse_registry

router = APIRouter(prefix="/api", tags=["imports"])

MAX_UPLOAD = 25 * 1024 * 1024


class Upload(NamedTuple):
    filename: str | None
    raw: bytes  # exactly what was uploaded
    data: bytes  # what the importers read: an Excel file turned into CSV, else the same


async def _read(file: UploadFile) -> Upload:
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "file too large (max 25 MB)")
    if not data:
        raise HTTPException(400, "the file is empty")
    if is_xlsx(data):
        try:
            return Upload(file.filename, data, xlsx_to_csv(data))
        except ImportErrorMessage as e:
            raise HTTPException(400, str(e)) from e
    return Upload(file.filename, data, data)


def _keep_file(db: Session, user_id: int, upload: Upload | None, batch_ids: list[int]) -> None:
    """Store the uploaded file with the imports it became, in their transaction."""
    if upload is None:
        return
    digest = hashlib.sha256(upload.raw).hexdigest()
    db.execute(
        insert(ImportFile)
        .values(user_id=user_id, sha256=digest, size=len(upload.raw), data=upload.raw)
        .on_conflict_do_nothing(constraint="uq_import_file_hash")
    )
    file_id = db.scalar(
        select(ImportFile.id).where(ImportFile.user_id == user_id, ImportFile.sha256 == digest)
    )
    db.execute(update(ImportBatch).where(ImportBatch.id.in_(batch_ids)).values(file_id=file_id))


def detect_format(data: bytes, filename: str | None = None) -> str:
    head = data[:4096].lstrip()
    name = (filename or "").lower()
    if data[:2] == b"PK" or head.startswith(b"<?xml") or b"<Document" in head:
        return "camt"
    if name.endswith((".sta", ".mt940", ".940")) or (b":20:" in head and b":61:" in data):
        return "mt940"
    return "csv"


def _entries(
    data: bytes, fmt: str, config: dict[str, Any] | None
) -> tuple[list[Entry], list[str], str | None]:
    """Parse a file. Returns entries, row errors and the statement's IBAN (if any)."""
    try:
        if fmt == "camt":
            statements = parse_camt(data)
            entries = [e for s in statements for e in s.entries]
            iban = next((s.account_iban for s in statements if s.account_iban), None)
            return entries, [], iban
        if fmt == "mt940":
            st = parse_mt940(data)
            return st.entries, [], st.account_iban
        if fmt == "csv":
            cfg = config or sniff(data)["config"]
            entries, errors = parse_csv(data, cfg)
            return entries, errors, statement_iban(data, cfg)
    except ImportErrorMessage as e:
        raise HTTPException(422, str(e)) from e
    raise HTTPException(422, f"unknown format {fmt!r}")


def _entry_preview(e: Entry) -> dict[str, Any]:
    return {
        "date": e.booking_date.isoformat(),
        "amount": str(e.amount),
        "currency": e.currency or None,  # None: the account's
        "counterparty": e.counterparty_name,
        "description": (e.purpose or e.booking_text or "")[:200],
        "pending": e.pending,
    }


def _account(db: Session, caller: Caller, account_id: int) -> Account:
    acct = db.get(Account, account_id)
    if not acct or acct.user_id != caller.user.id or acct.type not in OWN_ACCOUNT_TYPES:
        raise HTTPException(404, "account not found")
    return acct


# --- file imports -----------------------------------------------------------------------------


def _parse_fg(data: bytes) -> FinanzguruFile:
    try:
        return parse_finanzguru(data)
    except ImportErrorMessage as e:
        raise HTTPException(422, str(e)) from e


def _match_own(
    db: Session, user_id: int, iban: str | None, name: str, key: str | None = None
) -> Account | None:
    """An own account for a Finanzguru account: by IBAN, by the Finanzguru ID remembered
    from an earlier import, then by name."""
    acct = ledger.find_own_account_by_iban(db, user_id, iban) if iban else None
    if acct is None and key:
        acct = db.scalar(
            select(Account).where(
                Account.user_id == user_id,
                Account.type.in_(OWN_ACCOUNT_TYPES),
                Account.account_number == key[:64],
            )
        )
    if acct is None:
        acct = db.scalar(
            select(Account).where(
                Account.user_id == user_id,
                Account.type.in_(OWN_ACCOUNT_TYPES),
                Account.name == name,
            )
        )
    return acct


def _detect_finanzguru(
    db: Session, caller: Caller, data: bytes, filename: str | None
) -> dict[str, Any]:
    fg = _parse_fg(data)
    entries = sorted(fg.entries, key=lambda e: e.booking_date, reverse=True)
    accounts = []
    for a in fg.accounts:
        match = _match_own(db, caller.user.id, a.iban, a.name, a.key)
        accounts.append(
            {
                "key": a.key,
                "name": a.name,
                "iban_last4": a.iban[-4:] if a.iban else None,
                "count": len(a.entries),
                "first_date": min(e.booking_date for e in a.entries),
                "last_date": max(e.booking_date for e in a.entries),
                "account_id": match.id if match else None,
            }
        )
    return {
        "format": "finanzguru",
        "source": "Finanzguru",
        "filename": filename,
        "count": len(entries),
        "errors": fg.errors[:20],
        "split_parts_skipped": fg.split_parts_skipped,
        "split_bookings": fg.split_bookings,
        "preview": [_entry_preview(e) for e in entries[:20]],
        "accounts": accounts,
        "account_id": None,
        "iban_last4": None,
        "first_date": min((e.booking_date for e in entries), default=None),
        "last_date": max((e.booking_date for e in entries), default=None),
    }


def _parse_ff(data: bytes) -> FireflyFile:
    try:
        return parse_firefly(data)
    except ImportErrorMessage as e:
        raise HTTPException(422, str(e)) from e


def _match_firefly(db: Session, user_id: int, a: FireflyAccount) -> Account | None:
    """The Tallied account for a Firefly account: the one it went into last time, then by
    IBAN, then by name."""
    batches = db.scalars(
        select(ImportBatch)
        .where(
            ImportBatch.user_id == user_id,
            ImportBatch.importer == "firefly",
            ImportBatch.status != "undone",
        )
        .order_by(ImportBatch.id.desc())
    )
    for b in batches:
        if (b.stats or {}).get("source_account") == a.key and b.account_id:
            acct = db.get(Account, b.account_id)
            if acct is not None and acct.type in OWN_ACCOUNT_TYPES:
                return acct
    acct = ledger.find_own_account_by_iban(db, user_id, a.iban) if a.iban else None
    if acct is not None:
        return acct
    types = (AccountType.LIABILITY,) if a.liability else (AccountType.ASSET, AccountType.CASH)
    return db.scalar(
        select(Account).where(
            Account.user_id == user_id, Account.type.in_(types), Account.name == a.name[:200]
        )
    )


_LIVE_SOURCES = ("fints", "enablebanking", "traderepublic")


def _synced_from(db: Session, user_id: int) -> dict[int, date]:
    """Per own account: the day of the first booking its bank connection fetched."""
    live = or_(*(TransactionGroup.created_by.like(f"import:{s}%") for s in _LIVE_SOURCES))
    out: dict[int, date] = {}
    for side in (Transaction.source_id, Transaction.destination_id):
        rows = db.execute(
            select(side, func.min(Transaction.date))
            .join(TransactionGroup, TransactionGroup.id == Transaction.group_id)
            # The account the bank reported it for, not the far side of a transfer.
            .join(RawRecord, RawRecord.transaction_id == Transaction.id)
            .where(Transaction.user_id == user_id, live, RawRecord.account_id == side)
            .group_by(side)
        )
        for account_id, first in rows:
            out[account_id] = min(out.get(account_id, first), first)
    return out


def _detect_firefly(
    db: Session, caller: Caller, data: bytes, filename: str | None
) -> dict[str, Any]:
    ff = _parse_ff(data)
    accounts = []
    for a in ff.accounts:
        match = _match_firefly(db, caller.user.id, a)
        days = [e.booking_date for e in a.entries] or [a.opening_date]
        accounts.append(
            {
                "key": a.key,
                "name": a.name,
                "iban_last4": a.iban[-4:] if a.iban else None,
                "count": len(a.entries),
                "first_date": min(d for d in days if d),
                "last_date": max(d for d in days if d),
                "account_id": match.id if match else None,
            }
        )
    # A transfer is in both accounts' lists; show it once.
    incoming = {id(t.into) for t in ff.transfers}
    entries = [e for a in ff.accounts for e in a.entries if id(e) not in incoming]
    entries.sort(key=lambda e: e.booking_date, reverse=True)
    return {
        "format": "firefly",
        "source": "Firefly III",
        "filename": filename,
        "count": len(entries),
        "errors": ff.errors[:20],
        "split_bookings": ff.split_bookings,
        "preview": [_entry_preview(e) for e in entries[:20]],
        "accounts": accounts,
        "synced_from": _synced_from(db, caller.user.id),
        "account_id": None,
        "iban_last4": None,
        "first_date": min((e.booking_date for e in entries), default=None),
        "last_date": max((e.booking_date for e in entries), default=None),
    }


def _parse_shared(data: bytes | None, filename: str | None, link: str | None) -> SharedFile:
    try:
        if link:
            return parse_registry(fetch_registry(link))
        return parse_splitwise(data or b"", filename)
    except ImportErrorMessage as e:
        raise HTTPException(422, str(e)) from e


def _shared_before(
    db: Session, user_id: int, source: str
) -> dict[str, tuple[Account, dict[str, Any]]]:
    """Per group: the account it went into last time, and that import's stats."""
    out: dict[str, tuple[Account, dict[str, Any]]] = {}
    for b in db.scalars(
        select(ImportBatch)
        .where(ImportBatch.user_id == user_id, ImportBatch.importer == source)
        .order_by(ImportBatch.id)
    ):
        acct = db.get(Account, b.account_id) if b.account_id else None
        stats = b.stats or {}
        if acct is not None and stats.get("source_account"):
            out[stats["source_account"]] = (acct, stats)
    return out


def _detect_shared(db: Session, caller: Caller, sf: SharedFile, me: str | None) -> dict[str, Any]:
    before = _shared_before(db, caller.user.id, sf.source)
    if me not in sf.people:
        last = {before[g.key][1].get("me") for g in sf.groups if g.key in before}
        name = (caller.user.name or "").casefold()
        named = [
            p
            for p in sf.people
            if name and (p.casefold() == name or p.casefold().split()[0] == name.split()[0])
        ]
        me = next(
            (p for p in sf.people if p in last),
            sf.people[0]
            if len(sf.people) == 1
            else named[0]
            if len(named) == 1 or len(sf.people) == 1
            else None,
        )
    rows = [(g, e) for g in sf.groups for e in g.entries if me is None or e.net.get(me)]
    rows.sort(key=lambda r: r[1].day, reverse=True)
    days = [e.day for _, e in rows]
    accounts = []
    for g in sf.groups:
        mine = [e.day for x, e in rows if x is g]
        if not mine:
            continue
        accounts.append(
            {
                "key": g.key,
                "name": g.name,
                "iban_last4": None,
                "count": len(mine),
                "first_date": min(mine),
                "last_date": max(mine),
                "account_id": before[g.key][0].id if g.key in before else None,
                "balance": str(g.balance(me)) if me else None,
                "currency": g.currency,
            }
        )
    return {
        "format": sf.source,
        "source": SOURCES[sf.source],
        "filename": sf.title,
        "count": len(rows),
        "errors": sf.errors[:20],
        "preview": [
            {
                "date": e.day.isoformat(),
                "amount": str(e.net[me] if me else -e.cost),
                "currency": e.currency,
                "counterparty": e.payer or None,
                "description": e.title[:200],
                "pending": False,
            }
            for g, e in rows[:20]
        ],
        "accounts": accounts,
        "people": sf.people,
        "me": me,
        "account_id": None,
        "iban_last4": None,
        "first_date": min(days, default=None),
        "last_date": max(days, default=None),
    }


def _new_group_account(db: Session, user_id: int, name: str, currency: str) -> Account:
    taken = set(
        db.scalars(
            select(Account.name).where(
                Account.user_id == user_id, Account.type == AccountType.ASSET
            )
        )
    )
    free, n = name, 2
    while free in taken:
        free, n = f"{name} {n}", n + 1
    acct = Account(user_id=user_id, type=AccountType.ASSET, name=free, currency=currency)
    db.add(acct)
    db.flush()
    return acct


def _import_shared(
    db: Session,
    caller: Caller,
    sf: SharedFile,
    mapping: dict[str, Any],
    me: str | None,
    paid_from: int | None,
    rejected: list[tuple[str, int]],
    dry_run: bool,
    upload: Upload | None,
) -> dict[str, Any]:
    """Import groups of shared expenses, one account per currency. With dry_run nothing is
    kept: the same import runs and is rolled back, and `plan` tells what it would do.

    mapping: group key → Tallied account ID, "new" (create one) or "skip"."""
    uid = caller.user.id
    if me not in sf.people:
        raise HTTPException(422, "choose who you are in this group")
    chosen = [(g, mapping[g.key]) for g in sf.groups if mapping.get(g.key, "skip") != "skip"]
    if not chosen:
        raise HTTPException(422, "choose an account for at least one group")
    before = _shared_before(db, uid, sf.source)
    groups_only = {acct.id for s in SOURCES for acct, _ in _shared_before(db, uid, s).values()}
    cash = _account(db, caller, paid_from) if paid_from is not None else None
    targets: list[Account] = []
    for g, choice in chosen:
        if choice == "new":
            acct = before[g.key][0] if g.key in before else None
            acct = acct or _new_group_account(db, uid, g.name[:190], g.currency)
        else:
            try:
                acct = _account(db, caller, int(choice))
            except (TypeError, ValueError) as e:
                raise HTTPException(422, f"bad account choice for {g.name!r}") from e
            has_bank = db.scalar(
                select(RawRecord.id)
                .where(RawRecord.account_id == acct.id, RawRecord.source.not_in(SOURCES))
                .limit(1)
            )
            if acct.id not in groups_only and has_bank is not None:
                raise HTTPException(
                    422, f"{acct.name} has bank bookings; a group needs an account of its own"
                )
        if acct.currency != g.currency:
            raise HTTPException(422, f"{acct.name} is in {acct.currency}, not {g.currency}")
        targets.append(acct)
    if len({a.id for a in targets}) < len(targets):
        raise HTTPException(422, "two groups can't go into the same account")
    if cash is not None and cash.id in groups_only | {a.id for a in targets}:
        raise HTTPException(422, "choose the account you paid from, not a group's")
    totals: dict[str, Any] = {}
    batches, balances, plan = [], [], []
    for (g, _), acct in zip(chosen, targets, strict=True):
        try:
            batch, stats, steps = import_group(
                db,
                uid,
                acct,
                g,
                me,
                source=sf.source,
                filename=sf.title,
                paid_from=cash,
                rejected=rejected,
                notify=not dry_run,
            )
            plan += steps
        except (ImportErrorMessage, ledger.LedgerError) as e:
            db.rollback()
            raise HTTPException(422, str(e)) from e
        audit.record(
            db,
            user_id=uid,
            actor=caller.actor,
            action="import",
            object_type="import_batch",
            object_id=batch.id,
            before=None,
            after={"account_id": acct.id, "format": sf.source, **stats.as_dict()},
        )
        batches.append({"batch_id": batch.id, "account_id": acct.id, "account": acct.name})
        balances.append(
            {
                "account_id": acct.id,
                "account": acct.name,
                "currency": acct.currency,
                "app": str(g.balance(me)),
                "tallied": str(ledger.balances(db, uid, [acct.id])[acct.id]),
            }
        )
        for k, v in stats.as_dict().items():
            totals[k] = totals[k] + v if k in totals else v
    totals["errors"] = sf.errors + totals["errors"]
    if dry_run:
        db.rollback()
        return {"plan": plan, "group_balances": balances, **totals}
    _keep_file(db, uid, upload, [b["batch_id"] for b in batches])
    db.commit()
    return {
        "batch_id": batches[0]["batch_id"],
        "batches": batches,
        "group_balances": balances,
        **totals,
    }


@router.post("/imports/detect")
async def detect(
    file: UploadFile | None = File(None),
    format: str | None = Form(None),
    link: str | None = Form(None),
    me: str | None = Form(None),
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    """Look at a file: format, guessed CSV mapping, a preview and the matching account.

    `source` names the app or bank it was recognised as, or is null: then the user has to
    check the columns. format=csv skips recognition, for mapping the columns by hand.

    Instead of a file, `link` takes a Tricount sharing link. For shared expenses `me` is the
    user's name in the group; without it the answer suggests one, or null."""
    if link:
        sf = await run_in_threadpool(_parse_shared, None, None, link)
        return _detect_shared(db, caller, sf, me)
    if file is None:
        raise HTTPException(422, "a file or a link is required")
    data = (await _read(file)).data
    if format not in (None, "csv"):
        raise HTTPException(422, "only csv can be forced")
    if format is None and is_finanzguru(data):
        return _detect_finanzguru(db, caller, data, file.filename)
    if format is None and is_firefly(data):
        return _detect_firefly(db, caller, data, file.filename)
    if format is None and is_splitwise(data):
        return _detect_shared(db, caller, _parse_shared(data, file.filename, None), me)
    fmt = format or detect_format(data, file.filename)
    source = {"camt": "camt (ISO 20022)", "mt940": "MT940"}.get(fmt)
    out: dict[str, Any] = {"format": fmt, "filename": file.filename}
    config = None
    if fmt == "csv":
        try:
            sniffed = sniff(data)
        except ImportErrorMessage as e:
            raise HTTPException(422, str(e)) from e
        out.update(sniffed)
        config = sniffed["config"]
        source = known_source(sniffed["header"])
        # Previously used profile with the same header?
        header_key = "|".join(c.strip().lower() for c in sniffed["header"])
        for p in db.scalars(select(ImportProfile).where(ImportProfile.user_id == caller.user.id)):
            if p.config.get("header_key") == header_key:
                out["profile_id"] = p.id
                source = p.name
                config = {**config, **{k: v for k, v in p.config.items() if k != "header_key"}}
                out["config"] = config
                break
        out["header_key"] = header_key
    try:
        entries, errors, iban = _entries(data, fmt, config)
    except HTTPException as e:
        if fmt != "csv":
            raise
        entries, errors, iban = [], [str(e.detail)], None
    acct = ledger.find_own_account_by_iban(db, caller.user.id, iban) if iban else None
    out.update(
        # A name we can't read the rows for is no help: let the user map the columns.
        source=source if entries and format is None else None,
        count=len(entries),
        errors=errors[:20],
        preview=[_entry_preview(e) for e in entries[:20]],
        iban_last4=iban[-4:] if iban else None,
        account_id=acct.id if acct else None,
        first_date=min((e.booking_date for e in entries), default=None),
        last_date=max((e.booking_date for e in entries), default=None),
    )
    return out


@router.post("/imports/preview")
async def preview(
    file: UploadFile = File(...),
    format: str = Form("csv"),
    config: str = Form("{}"),
    caller: Caller = Depends(require("read")),
):
    """Parse with an explicit (CSV) config, without importing anything."""
    data = (await _read(file)).data
    try:
        cfg = json.loads(config) or None
    except json.JSONDecodeError as e:
        raise HTTPException(422, "config is not valid JSON") from e
    entries, errors, _iban = _entries(data, format, cfg)
    return {
        "count": len(entries),
        "errors": errors[:50],
        "preview": [_entry_preview(e) for e in entries[:50]],
    }


@router.post("/imports")
async def run_import(
    file: UploadFile | None = File(None),
    account_id: int | None = Form(None),
    format: str | None = Form(None),
    config: str = Form("{}"),
    save_profile: str | None = Form(None),
    accounts: str = Form("{}"),
    link: str | None = Form(None),
    me: str | None = Form(None),
    paid_from: int | None = Form(None),
    rejected: str = Form("[]"),
    dry_run: bool = Form(False),
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    """Import a file. For shared expenses (Splitwise, a Tricount `link`),
    dry_run answers with the plan and changes nothing, and `rejected` lists pairs of the plan's
    entry ID and the ID of a bank booking that doesn't belong to it."""
    if file is None and not link:
        raise HTTPException(422, "a file or a link is required")
    upload = await _read(file) if file is not None and not link else None
    data = upload.data if upload else b""
    filename = file.filename if file is not None else None
    if link or format in ("finanzguru", "firefly", *SOURCES):
        try:
            mapping = json.loads(accounts)
        except json.JSONDecodeError as e:
            raise HTTPException(422, "accounts is not valid JSON") from e
        if not isinstance(mapping, dict):
            raise HTTPException(422, "accounts must be an object")
        if link or format in SOURCES:
            try:
                pairs = [(str(entry), int(tx)) for entry, tx in json.loads(rejected)]
            except (TypeError, ValueError) as e:
                raise HTTPException(422, "rejected must be a list of pairs") from e
            sf = await run_in_threadpool(_parse_shared, data, filename, link)
            return _import_shared(db, caller, sf, mapping, me, paid_from, pairs, dry_run, upload)
        if dry_run:
            raise HTTPException(422, "only shared expenses can be tried out")
        run = _import_finanzguru if format == "finanzguru" else _import_firefly
        assert upload is not None  # there is no link here
        return run(db, caller, upload, mapping)
    if dry_run:
        raise HTTPException(422, "only shared expenses can be tried out")
    if account_id is None:
        raise HTTPException(422, "account_id is required")
    fmt = format or detect_format(data, filename)
    try:
        cfg = json.loads(config) or None
    except json.JSONDecodeError as e:
        raise HTTPException(422, "config is not valid JSON") from e
    acct = _account(db, caller, account_id)
    entries, errors, iban = _entries(data, fmt, cfg)
    if iban and acct.iban and ledger.normalize_iban(iban) != ledger.normalize_iban(acct.iban):
        raise HTTPException(
            409, f"this statement is for the account ending {iban[-4:]}, not {acct.name}"
        )
    if iban and not acct.iban:
        acct.iban = ledger.normalize_iban(iban)
    batch, stats = import_entries(
        db, caller.user.id, acct, entries, source=fmt, filename=filename, absorb=True
    )
    acct = ledger.get_account(db, caller.user.id, stats.account_id or acct.id)
    stats.errors = errors + stats.errors
    batch.stats = stats.as_dict()
    if fmt == "csv" and save_profile and cfg:
        header_key = cfg.get("header_key")
        profile = db.scalar(
            select(ImportProfile).where(
                ImportProfile.user_id == caller.user.id, ImportProfile.name == save_profile
            )
        )
        if profile is None:
            profile = ImportProfile(user_id=caller.user.id, name=save_profile, config={})
            db.add(profile)
        profile.config = {**cfg, "header_key": header_key, "account_id": acct.id}
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="import",
        object_type="import_batch",
        object_id=batch.id,
        before=None,
        after={"account_id": acct.id, "format": fmt, **stats.as_dict()},
    )
    _keep_file(db, caller.user.id, upload, [batch.id])
    db.commit()
    return {"batch_id": batch.id, **stats.as_dict()}


def _reconcile(db: Session, user_id: int, acct: Account, fg: Any) -> dict[str, Any]:
    """Use Finanzguru's running balance: set the opening balance (if nothing older is in the
    account), then compare Tallied's balance with Finanzguru's latest one."""
    out: dict[str, Any] = {"account_id": acct.id, "account": acct.name}
    rng = fg.balance_range()
    if rng is None:
        return out
    opening, closing, closing_date = rng
    first = min(e.booking_date for e in fg.entries)
    older = db.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(
            Transaction.user_id == user_id,
            Transaction.date < first,
            ledger.touching(acct.id),
        )
    )
    if not older and Decimal(acct.opening_balance or 0) != opening:
        out["opening_set"] = {"from": str(acct.opening_balance or 0), "to": str(opening)}
        acct.opening_balance = opening
        acct.opening_date = first - timedelta(days=1)
        db.flush()
    tallied = ledger.balances(db, user_id, [acct.id], at=closing_date)[acct.id]
    out.update(
        date=closing_date.isoformat(),
        finanzguru=str(closing),
        tallied=str(tallied),
        matches=tallied == closing,
    )
    return out


def _resolve_fg_account(db: Session, caller: Caller, a: Any, choice: Any) -> Account:
    if choice == "new":
        acct = _match_own(db, caller.user.id, a.iban, a.name, a.key)  # imported before
        if acct is None:
            acct = Account(
                user_id=caller.user.id,
                type=AccountType.ASSET,
                name=a.name[:200],
                currency=stated(a.entries[0].currency if a.entries else None)
                or caller.user.currency,
            )
            db.add(acct)
    else:
        try:
            acct = _account(db, caller, int(choice))
        except (TypeError, ValueError) as e:
            raise HTTPException(422, f"bad account choice for {a.name!r}") from e
    if a.iban and not acct.iban:
        acct.iban = a.iban
    elif not a.iban and not acct.account_number:
        acct.account_number = a.key[:64]  # recognise it next time
    db.flush()
    return acct


def _pair_fg_transfers(pairs: list[tuple[Any, Account]]) -> int:
    """Link both sides of transfers between accounts in the file, so they become transfers
    (left out of income/spending) even where Tallied knows no IBAN (Revolut, card accounts).

    A money-out row pairs with a money-in row of the same amount in another of the file's
    accounts within 4 days when Finanzguru flags it as a transfer, or when its counterparty
    IBAN is that account's. Neither row's counterparty IBAN may point at a different account
    (a PayPal credit funded from the bank names the bank, so it never pairs with a cash
    booking), and when equally close candidates sit in different accounts, nothing is paired
    rather than guessing.

    A row whose counterparty IBAN is another account of the file, on a day that account's
    rows cover, but that found no other side there, stays an ordinary booking: the other
    statement is right here and has no such booking, so none is invented.

    Returns how many flagged or own-IBAN rows found no other side."""
    iban_of = {acct.id: ledger.normalize_iban(acct.iban) or fg.iban for fg, acct in pairs}
    by_iban = {i: aid for aid, i in iban_of.items() if i}
    by_iban.update({fg.key: acct.id for fg, acct in pairs if fg.key not in by_iban})
    covers = {
        acct.id: (min(e.booking_date for e in fg.entries), max(e.booking_date for e in fg.entries))
        for fg, acct in pairs
        if fg.entries
    }

    def elsewhere(e: Any, other_id: int) -> bool:
        """e's counterparty IBAN names some account other than `other_id`."""
        cp = e.counterparty_iban
        if not cp:
            return False
        if iban_of.get(other_id):
            return cp != iban_of[other_id]
        return cp in by_iban and by_iban[cp] != other_id

    rows = [
        (acct, e)
        for fg, acct in pairs
        for e in fg.entries
        if e.extra.get("finanzguru_transfer") or (e.counterparty_iban in by_iban)
    ]
    incoming = [(acct, e) for acct, e in rows if e.amount > 0]
    used: set[int] = set()
    for acct, e in sorted((r for r in rows if r[1].amount < 0), key=lambda r: r[1].booking_date):
        cands = []
        for i, (acct2, e2) in enumerate(incoming):
            if i in used or acct2.id == acct.id or e2.amount != -e.amount:
                continue
            days = abs((e2.booking_date - e.booking_date).days)
            if days > 4 or elsewhere(e, acct2.id) or elsewhere(e2, acct.id):
                continue
            cands.append((days, i, acct2.id))
        if not cands:
            continue
        closest = min(c[0] for c in cands)
        best = [c for c in cands if c[0] == closest]
        if len({c[2] for c in best}) > 1:
            continue  # as close in two different accounts: don't guess
        used.add(best[0][1])
        acct2, e2 = incoming[best[0][1]]
        e.transfer_account_id, e2.transfer_account_id = acct2.id, acct.id

    unpaired = 0
    for acct, e in rows:
        if e.transfer_account_id is not None:
            continue
        target = by_iban.get(e.counterparty_iban) if e.counterparty_iban else None
        if target is not None and target != acct.id and target in covers:
            first, last = covers[target]
            if first <= e.booking_date <= last:
                e.transfer_blocked = True
        if e.transfer_blocked or e.extra.get("finanzguru_transfer"):
            unpaired += 1
    return unpaired


def _import_finanzguru(
    db: Session, caller: Caller, upload: Upload, mapping: dict[str, Any]
) -> dict[str, Any]:
    """Import each Finanzguru account into the Tallied account chosen for it.

    mapping: Finanzguru account key → Tallied account ID, "new" (create one) or "skip".
    """
    fg = _parse_fg(upload.data)
    pairs = [
        (a, _resolve_fg_account(db, caller, a, mapping[a.key]))
        for a in fg.accounts
        if mapping.get(a.key, "skip") != "skip"
    ]
    if not pairs:
        raise HTTPException(422, "choose an account for at least one Finanzguru account")
    unpaired = _pair_fg_transfers(pairs)
    totals, batches = _import_accounts(
        db, caller, [(acct, a.entries) for a, acct in pairs], "finanzguru", upload.filename
    )
    totals.errors = fg.errors + totals.errors
    # After all accounts (a transfer touches two of them): an account that a bank connection
    # already syncs under another name is the same one.
    left: list[tuple[Any, Account]] = []
    for (a, acct), b in zip(pairs, batches, strict=True):
        kept = duplicates.absorb(db, caller.user.id, acct)
        if kept is not acct:
            b.update(account_id=kept.id, account=kept.name)
        left.append((a, kept))
    pairs = left
    checks = [_reconcile(db, caller.user.id, acct, a) for a, acct in pairs]
    _keep_file(db, caller.user.id, upload, [b["batch_id"] for b in batches])
    db.commit()
    return {
        "batch_id": batches[0]["batch_id"],
        "batches": batches,
        "balances": checks,
        "transfers_unpaired": unpaired,
        **totals.as_dict(),
    }


def _import_accounts(
    db: Session,
    caller: Caller,
    pairs: list[tuple[Account, list[Entry]]],
    source: str,
    filename: str | None,
) -> tuple[ImportStats, list[dict[str, Any]]]:
    """Import a file with several accounts: one batch each, and the totals."""
    totals = ImportStats()
    batches: list[dict[str, Any]] = []
    for acct, entries in pairs:
        batch, stats = import_entries(
            db, caller.user.id, acct, entries, source=source, filename=filename
        )
        batch.stats = stats.as_dict()
        audit.record(
            db,
            user_id=caller.user.id,
            actor=caller.actor,
            action="import",
            object_type="import_batch",
            object_id=batch.id,
            before=None,
            after={"account_id": acct.id, "format": source, **stats.as_dict()},
        )
        batches.append({"batch_id": batch.id, "account_id": acct.id, "account": acct.name})
        for k in (
            "total",
            "created",
            "duplicates",
            "transfers_matched",
            "pending_replaced",
            "split",
            "annotated",
            "merged",
        ):
            setattr(totals, k, getattr(totals, k) + getattr(stats, k))
        totals.errors += [f"{acct.name}: {err}" for err in stats.errors]
    return totals, batches


def _resolve_firefly_account(
    db: Session, caller: Caller, a: FireflyAccount, choice: Any
) -> Account:
    if choice != "new":
        try:
            acct = _account(db, caller, int(choice))
        except (TypeError, ValueError) as e:
            raise HTTPException(422, f"bad account choice for {a.name!r}") from e
    else:
        acct = _match_firefly(db, caller.user.id, a)  # imported before
        if acct is None:
            acct = Account(
                user_id=caller.user.id,
                type=AccountType.LIABILITY if a.liability else AccountType.ASSET,
                name=a.name[:200],
                currency=stated(a.currency) or caller.user.currency,
            )
            db.add(acct)
    if a.iban and not acct.iban:
        acct.iban = a.iban
    db.flush()
    return acct


def _set_opening(acct: Account, opening: Decimal, day: date, how: str) -> dict[str, Any] | None:
    """Set the opening balance; returns what undoing the import needs, or None if unchanged."""
    before = Decimal(acct.opening_balance or 0)
    if before == opening:
        return None
    was = acct.opening_date
    acct.opening_balance, acct.opening_date = opening, day
    return {
        "from": str(before),
        "to": str(opening),
        "from_date": was.isoformat() if was else None,
        "how": how,
    }


def _openings(db: Session, user_id: int) -> dict[int, tuple[Decimal, date | None]]:
    """Opening balance and date of every own account."""
    return {
        i: (Decimal(balance or 0), day)
        for i, balance, day in db.execute(
            select(Account.id, Account.opening_balance, Account.opening_date).where(
                Account.user_id == user_id, Account.type.in_(OWN_ACCOUNT_TYPES)
            )
        )
    }


def _absorbed_opening(
    kept: Account,
    before: dict[int, tuple[Decimal, date | None]],
    merged: set[int],
    connected: set[int],
) -> dict[str, Any] | None:
    """What undoing the import needs, after accounts were merged into `kept`: the opening
    balance the bank's account had before, or else the one `kept` had."""
    bank = next((i for i in sorted(merged & connected) if before[i][1]), None)
    was, day = before[bank if bank is not None else kept.id]
    now = Decimal(kept.opening_balance or 0)
    if now == was:
        return None
    return {
        "from": str(was),
        "to": str(now),
        "from_date": day.isoformat() if day else None,
        "how": "keep" if bank is not None else "file",
    }


def _import_firefly(
    db: Session, caller: Caller, upload: Upload, mapping: dict[str, Any]
) -> dict[str, Any]:
    """Import each Firefly III account into the Tallied account chosen for it.

    mapping: Firefly account key → Tallied account ID, "new" (create one) or "skip".

    Where the bank connection of an account already fetched bookings, only older ones are
    imported: the two describe the same booking too differently to always recognise it.
    """
    uid = caller.user.id
    ff = _parse_ff(upload.data)
    pairs = [
        (a, _resolve_firefly_account(db, caller, a, mapping[a.key]))
        for a in ff.accounts
        if mapping.get(a.key, "skip") != "skip"
    ]
    if not pairs:
        raise HTTPException(422, "choose an account for at least one Firefly III account")
    if len({acct.id for _, acct in pairs}) < len(pairs):
        raise HTTPException(422, "two Firefly III accounts can't go into the same account")
    target = {a.key: acct for a, acct in pairs}
    synced = _synced_from(db, uid)

    def covered(acct: Account, e: Entry) -> bool:
        return acct.id in synced and e.booking_date >= synced[acct.id]

    for t in ff.transfers:
        src, dst = target.get(t.source), target.get(t.destination)
        for other, e in ((dst, t.out), (src, t.into)):
            if not t.same_money:
                e.transfer_blocked = True
            elif other is None:
                e.transfer_covered = True  # not imported: leave that account alone
            else:
                e.transfer_account_id = other.id
                e.transfer_covered = covered(other, e)

    todo = [(acct, [e for e in a.entries if not covered(acct, e)]) for a, acct in pairs]
    left_out = sum(len(a.entries) for a, _ in pairs) - sum(len(es) for _, es in todo)
    openings = _openings(db, uid)
    before = ledger.balances(db, uid, [acct.id for _, acct in pairs])
    totals, batches = _import_accounts(db, caller, todo, "firefly", upload.filename)
    totals.errors = ff.errors + totals.errors
    after = ledger.balances(db, uid, [acct.id for _, acct in pairs])

    # Transfers none of whose imported sides could be linked to the other account.
    done = {id(e) for _, es in todo for e in es}
    unpaired = 0
    for t in ff.transfers:
        sides = [e for e in (t.out, t.into) if id(e) in done]
        if sides and all(e.transfer_blocked or e.transfer_account_id is None for e in sides):
            unpaired += 1

    absorbed: set[int] = set()
    for (a, acct), info in zip(pairs, batches, strict=True):
        opening, acct_id = None, acct.id
        if acct.id in synced:
            # The bank's balance is right already; older bookings mustn't move it.
            if after[acct.id] != before[acct.id]:
                kept = Decimal(acct.opening_balance or 0) - (after[acct.id] - before[acct.id])
                first = min(e.booking_date for e in a.entries)
                day = min(first - timedelta(days=1), acct.opening_date or first)
                opening = _set_opening(acct, kept, day, "keep")
        elif a.opening is not None and a.opening_date is not None:
            older = db.scalar(
                select(func.count())
                .select_from(Transaction)
                .where(
                    Transaction.user_id == uid,
                    Transaction.date < a.opening_date,
                    ledger.touching(acct.id),
                )
            )
            if not older:
                opening = _set_opening(acct, a.opening, a.opening_date, "file")
        # An account that a bank connection already syncs under another name is the same one.
        connected = duplicates.connected_ids(db, uid)
        kept_acct = duplicates.absorb(db, uid, acct)
        gone = openings.keys() - _openings(db, uid).keys()
        if gone - absorbed:
            opening = _absorbed_opening(
                kept_acct, openings, {kept_acct.id, acct_id, *(gone - absorbed)}, connected
            )
            absorbed |= gone
            info.update(account_id=kept_acct.id, account=kept_acct.name)
        batch = db.get(ImportBatch, info["batch_id"])
        assert batch is not None
        # source_account: where this Firefly account goes next time.
        batch.stats = {**batch.stats, "source_account": a.key, "opening": opening}
        info["opening_set"] = opening
    _keep_file(db, uid, upload, [b["batch_id"] for b in batches])
    db.commit()
    return {
        "batch_id": batches[0]["batch_id"],
        "batches": batches,
        "transfers_unpaired": unpaired,
        "already_synced": left_out,
        **totals.as_dict(),
    }


@router.get("/imports")
def list_batches(
    limit: int = 50, caller: Caller = Depends(require("read")), db: Session = Depends(get_db)
):
    rows = db.scalars(
        select(ImportBatch)
        .where(ImportBatch.user_id == caller.user.id)
        .options(joinedload(ImportBatch.file))
        .order_by(ImportBatch.started_at.desc())
        .limit(min(limit, 500))
    ).all()
    return [
        {
            "id": b.id,
            "importer": b.importer,
            "account_id": b.account_id,
            "filename": b.filename,
            "started_at": b.started_at,
            "finished_at": b.finished_at,
            "status": b.status,
            "stats": b.stats,
            "error": b.error,
            # What was uploaded, at /imports/{id}/file; null if there is none.
            "file": {"id": b.file.id, "size": b.file.size} if b.file else None,
        }
        for b in rows
    ]


@router.get("/imports/{batch_id}/file")
def download_file(
    batch_id: int, caller: Caller = Depends(require("read")), db: Session = Depends(get_db)
):
    """The file this import was made from, exactly as it was uploaded. It stays after the
    import is undone."""
    batch = db.get(ImportBatch, batch_id)
    if not batch or batch.user_id != caller.user.id:
        raise HTTPException(404, "import not found")
    if batch.file is None:
        raise HTTPException(404, "the file of this import wasn't kept")
    name = quote(batch.filename or f"import-{batch.id}", safe="")
    return Response(
        batch.file.data,
        # Never the uploaded type: a browser must save it, not open it as part of Tallied.
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{name}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/imports/{batch_id}")
def undo_batch(
    batch_id: int,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    """Undo an import: delete the transactions it created and forget its raw records. A
    booking another import has too stays and belongs to that import from now on."""
    batch = db.get(ImportBatch, batch_id)
    if not batch or batch.user_id != caller.user.id:
        raise HTTPException(404, "import not found")
    if batch.importer in SOURCES:
        records = db.scalars(select(RawRecord).where(RawRecord.batch_id == batch.id)).all()
        deleted = undo_records(db, caller.user.id, list(records))
        db.flush()
        return _undone(db, caller, batch, deleted, 0)
    groups = db.scalars(
        select(TransactionGroup).where(TransactionGroup.import_batch_id == batch.id)
    ).all()
    deleted = 0
    for g in groups:
        other = db.scalar(
            select(RawRecord)
            .where(
                RawRecord.transaction_id.in_([t.id for t in g.splits]),
                RawRecord.batch_id.is_not(None),
                RawRecord.batch_id != batch.id,
            )
            .order_by(RawRecord.id)
            .limit(1)
        )
        if other is not None:
            g.import_batch_id, g.created_by = other.batch_id, f"import:{other.source}"
            continue
        for t in g.splits:
            transfers.detach(db, t)
        db.delete(g)
        deleted += 1
    db.execute(delete(RawRecord).where(RawRecord.batch_id == batch.id))
    opening = (batch.stats or {}).get("opening")
    acct = db.get(Account, batch.account_id) if batch.account_id else None
    if opening and acct is not None and batch.status != "undone":
        now, was, to = acct.opening_balance or 0, Decimal(opening["from"]), Decimal(opening["to"])
        if opening["how"] == "keep":
            acct.opening_balance = Decimal(now) - (to - was)
        elif Decimal(now) == to:  # not changed since
            acct.opening_balance = was
            d = opening["from_date"]
            acct.opening_date = date.fromisoformat(d) if d else None
    return _undone(db, caller, batch, deleted, len(groups) - deleted)


def _undone(
    db: Session, caller: Caller, batch: ImportBatch, deleted: int, kept: int
) -> dict[str, int]:
    batch.status = "undone"
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="undo_import",
        object_type="import_batch",
        object_id=batch.id,
        before=None,
        after={"deleted_groups": deleted, "kept_groups": kept},
    )
    db.commit()
    return {"deleted": deleted, "kept": kept}


# --- CSV profiles -----------------------------------------------------------------------------


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    config: dict[str, Any]


@router.get("/import-profiles")
def list_profiles(caller: Caller = Depends(require("read")), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(ImportProfile)
        .where(ImportProfile.user_id == caller.user.id)
        .order_by(ImportProfile.name)
    ).all()
    return [{"id": p.id, "name": p.name, "config": p.config} for p in rows]


@router.post("/import-profiles", status_code=201)
def create_profile(
    body: ProfileIn,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    p = ImportProfile(user_id=caller.user.id, name=body.name, config=body.config)
    db.add(p)
    db.commit()
    return {"id": p.id, "name": p.name, "config": p.config}


@router.delete("/import-profiles/{profile_id}", status_code=204)
def delete_profile(
    profile_id: int,
    caller: Caller = Depends(require("write:transactions")),
    db: Session = Depends(get_db),
):
    p = db.get(ImportProfile, profile_id)
    if not p or p.user_id != caller.user.id:
        raise HTTPException(404, "profile not found")
    db.delete(p)
    db.commit()


# --- bank connections (FinTS) -----------------------------------------------------------------
# Credentials: only the account owner (browser session or admin token) may touch these.


class BankConnectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    blz: str = Field(pattern=r"^\d{8}$")
    server_url: str = Field(pattern=r"^https://")
    login: str = Field(min_length=1, max_length=100)
    customer_id: str | None = None
    pin: str = Field(min_length=1, max_length=100)


class BankConnectionUpdate(BaseModel):
    name: str | None = None
    server_url: str | None = Field(None, pattern=r"^https://")
    login: str | None = None
    customer_id: str | None = None
    pin: str | None = None
    tan_mechanism: str | None = None
    tan_medium: str | None = None
    enabled: bool | None = None
    # IBAN → account ID, or null to ignore that account.
    account_map: dict[str, int | None] | None = None


class TanIn(BaseModel):
    token: str
    tan: str = ""


class SyncIn(BaseModel):
    # Fetch this many days of history instead of "since last sync".
    history_days: int | None = Field(None, ge=1, le=3650 * 2)


def _conn_out(c: BankConnection) -> dict[str, Any]:
    return {
        "id": c.id,
        "name": c.name,
        "blz": c.blz,
        "server_url": c.server_url,
        "login": c.login,
        "customer_id": c.customer_id,
        "has_pin": bool(c.pin_encrypted),
        "tan_mechanism": c.tan_mechanism,
        "tan_medium": c.tan_medium,
        "status": c.status,
        "status_message": c.status_message,
        "sca_valid_until": c.sca_valid_until,
        "last_sync_at": c.last_sync_at,
        "last_success_at": c.last_success_at,
        "account_map": c.account_map or {},
        "enabled": c.enabled,
    }


def _conn(db: Session, caller: Caller, cid: int) -> BankConnection:
    c = db.get(BankConnection, cid)
    if not c or c.user_id != caller.user.id:
        raise HTTPException(404, "bank connection not found")
    return c


def _fints():
    from tallied.importers.fints import sync

    if not sync.fints_enabled():
        raise HTTPException(
            503,
            "Bank sync needs a FinTS product ID (Settings → Banks) and the server's "
            "secret key; see docs/fints.md",
        )
    return sync


class ProductIdIn(BaseModel):
    product_id: str | None = Field(default=None, max_length=100)


def _product_out(v: str | None) -> dict[str, Any]:
    # Never sent back in full: the registration terms ask not to pass the ID on.
    return {"set": bool(v), "hint": f"…{v[-4:]}" if v else None, "length": len(v) if v else 0}


def _admin(caller: Caller) -> None:
    if not caller.user.is_admin:
        raise HTTPException(403, "only an admin may change the FinTS product ID")


@router.get("/fints/product-id")
def get_product_id(
    caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)
):
    from tallied.importers.fints import sync

    return _product_out(sync.product_id(db))


@router.put("/fints/product-id")
def put_product_id(
    body: ProductIdIn,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    """Save the FinTS product ID (empty removes it)."""
    from tallied.importers.fints import sync

    _admin(caller)
    value = (body.product_id or "").strip() or None
    try:
        sync.set_product_id(db, value, caller.user.id)
    except sync.FintsError as e:
        raise HTTPException(422, str(e)) from e
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="update" if value else "delete",
        object_type="fints_product_id",
        object_id=None,
        before=None,
        after={"set": bool(value)},
    )
    db.commit()
    return _product_out(sync.product_id(db))


@router.get("/bank-connections")
def list_connections(caller: Caller = Depends(require("read")), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(BankConnection)
        .where(BankConnection.user_id == caller.user.id)
        .order_by(BankConnection.id)
    ).all()
    return [_conn_out(c) for c in rows]


@router.post("/bank-connections", status_code=201)
def create_connection(
    body: BankConnectionIn,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    sync = _fints()
    # Adding the same login at the same bank again (e.g. after the bank refused the first try)
    # reuses that connection instead of piling up copies; copies that never synced go away.
    same = db.scalars(
        select(BankConnection)
        .where(
            BankConnection.user_id == caller.user.id,
            BankConnection.blz == body.blz,
            BankConnection.login == body.login,
        )
        .order_by(BankConnection.last_success_at.desc().nulls_last(), BankConnection.id)
    ).all()
    if same:
        from tallied.importers.fints.sync import cancel_pending

        c = same[0]
        for extra in same[1:]:
            if extra.last_success_at is None and not extra.account_map:
                cancel_pending(extra.id)
                db.delete(extra)
        c.name = body.name
        c.server_url = body.server_url
        c.customer_id = body.customer_id or None
        c.pin_encrypted = sync.encrypt_pin(body.pin)
        c.client_state = None
        if c.status == "error":
            c.status, c.status_message = "new", None
        db.commit()
        return _conn_out(c)
    c = BankConnection(
        user_id=caller.user.id,
        name=body.name,
        blz=body.blz,
        server_url=body.server_url,
        login=body.login,
        customer_id=body.customer_id or None,
        pin_encrypted=sync.encrypt_pin(body.pin),
        account_map={},
    )
    db.add(c)
    db.flush()
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="create",
        object_type="bank_connection",
        object_id=c.id,
        before=None,
        after={"name": c.name, "blz": c.blz},
    )
    db.commit()
    return _conn_out(c)


@router.patch("/bank-connections/{cid}")
def update_connection(
    cid: int,
    body: BankConnectionUpdate,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    c = _conn(db, caller, cid)
    data = body.model_dump(exclude_unset=True)
    if "pin" in data:
        pin = data.pop("pin")
        if pin:
            c.pin_encrypted = _fints().encrypt_pin(pin)
            if c.status == "error":
                c.status = "new"
    if "account_map" in data and data["account_map"] is not None:
        for _iban, aid in data["account_map"].items():
            if aid is not None:
                _account(db, caller, aid)
    if "login" in data or "customer_id" in data:
        c.client_state = None  # re-negotiate with the bank
    # A new TAN method keeps the state: it holds the bank's parameters and the methods this
    # login may use, which python-fints needs to use the method (make_client selects it).
    for k, v in data.items():
        setattr(c, k, v)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="update",
        object_type="bank_connection",
        object_id=c.id,
        before=None,
        after={k: v for k, v in data.items()},
    )
    db.commit()
    return _conn_out(c)


@router.delete("/bank-connections/{cid}", status_code=204)
def delete_connection(
    cid: int, caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)
):
    c = _conn(db, caller, cid)
    from tallied.importers.fints.sync import cancel_pending

    cancel_pending(c.id)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="delete",
        object_type="bank_connection",
        object_id=c.id,
        before={"name": c.name},
        after=None,
    )
    db.delete(c)
    db.commit()


def _fints_call(db: Session, fn, *args, **kwargs):
    sync = _fints()
    try:
        out = fn(*args, **kwargs)
    except sync.FintsError as e:
        db.commit()  # keep the recorded status
        raise HTTPException(502, str(e)) from e
    db.commit()
    return out


@router.get("/bank-connections/{cid}/tan-mechanisms")
def tan_mechanisms(
    cid: int, caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)
):
    c = _conn(db, caller, cid)
    return _fints_call(db, _fints().list_tan_mechanisms, db, c)


@router.get("/bank-connections/{cid}/tan-media")
def tan_media(
    cid: int, caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)
):
    c = _conn(db, caller, cid)
    return _fints_call(db, _fints().list_tan_media, db, c)


@router.post("/bank-connections/{cid}/sync")
def sync_now(
    cid: int,
    body: SyncIn | None = None,
    caller: Caller = Depends(require("sync:banks")),
    db: Session = Depends(get_db),
):
    """Sync now. Returns the result, or a TAN challenge to answer at ``…/tan``.

    A token with ``sync:banks`` syncs like the nightly worker: no TAN dialog; if the bank wants
    one, the owner gets the usual notification and the answer says ``tan_required``."""
    c = _conn(db, caller, cid)
    sync = _fints()
    if not caller.is_user:
        result = _fints_call(db, sync.sync_connection, db, c.id, interactive=False)
        db.commit()
        if result is None:
            db.refresh(c)
            return {"status": c.status, "connection_id": c.id, "message": c.status_message}
        return result.as_dict()
    if c.status == "tan_required":
        c.status = "ok" if c.last_success_at else "new"
    result = _fints_call(
        db,
        sync.sync_connection,
        db,
        c.id,
        interactive=True,
        history_days=body.history_days if body else None,
    )
    if result is None:
        raise HTTPException(409, "connection is disabled")
    return result.as_dict()


@router.post("/bank-connections/{cid}/tan")
def answer_tan(
    cid: int,
    body: TanIn,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    """Send a TAN, or poll an app approval (decoupled) by sending an empty TAN."""
    c = _conn(db, caller, cid)
    sync = _fints()
    return _fints_call(db, sync.submit_tan, db, c.id, body.token, body.tan).as_dict()


@router.delete("/bank-connections/{cid}/tan", status_code=204)
def cancel_tan(
    cid: int, caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)
):
    c = _conn(db, caller, cid)
    from tallied.importers.fints.sync import cancel_pending

    cancel_pending(c.id)
    if c.status == "tan_required":
        c.status = "ok" if c.last_success_at else "new"
    db.commit()


# --- broker connections (Trade Republic) -----------------------------------------------------


class BrokerConnectionIn(BaseModel):
    name: str = Field("Trade Republic", min_length=1, max_length=200)
    # International format, as Trade Republic's login wants it: +4915112345678.
    phone: str = Field(pattern=r"^\+\d{7,15}$")
    pin: str = Field(pattern=r"^\d{4}$")


class BrokerConnectionUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    phone: str | None = Field(None, pattern=r"^\+\d{7,15}$")
    pin: str | None = Field(None, pattern=r"^\d{4}$")
    enabled: bool | None = None
    # "cash" / "depot" → account ID, or null to ignore that side.
    account_map: dict[str, int | None] | None = None


class LoginIn(BaseModel):
    token: str
    code: str = Field("", max_length=12)


def _tr():
    from tallied.importers.traderepublic import sync

    if not sync.available():
        raise HTTPException(
            503,
            "Trade Republic sync isn't installed on this server (the `traderepublic` extra) "
            "or the server has no secret key; see docs/traderepublic.md",
        )
    return sync


def _broker_out(c: BrokerConnection) -> dict[str, Any]:
    phone = c.login or ""
    return {
        "id": c.id,
        "kind": c.kind,
        "name": c.name,
        # Enough to recognise the number, not to read it off a screen share.
        "phone_hint": f"{phone[:3]}…{phone[-3:]}" if len(phone) > 6 else phone,
        "has_pin": bool(c.pin_encrypted),
        "has_session": bool(c.session_state),
        "status": c.status,
        "status_message": c.status_message,
        "last_sync_at": c.last_sync_at,
        "last_success_at": c.last_success_at,
        "account_map": c.account_map or {},
        "enabled": c.enabled,
    }


def _broker(db: Session, caller: Caller, cid: int) -> BrokerConnection:
    c = db.get(BrokerConnection, cid)
    if not c or c.user_id != caller.user.id:
        raise HTTPException(404, "broker connection not found")
    return c


def _tr_call(db: Session, fn, *args, **kwargs):
    sync = _tr()
    try:
        out = fn(*args, **kwargs)
    except sync.TradeRepublicError as e:
        db.commit()  # keep the recorded status
        raise HTTPException(502, str(e)) from e
    db.commit()
    return out


@router.get("/broker-connections/available")
def brokers_available(caller: Caller = Depends(require("read"))):
    from tallied.importers.traderepublic import sync

    return {"traderepublic": sync.available()}


@router.get("/broker-connections")
def list_brokers(caller: Caller = Depends(require("read")), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(BrokerConnection)
        .where(BrokerConnection.user_id == caller.user.id)
        .order_by(BrokerConnection.id)
    ).all()
    return [_broker_out(c) for c in rows]


@router.post("/broker-connections", status_code=201)
def create_broker(
    body: BrokerConnectionIn,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    """Store the login. Nothing is sent to Trade Republic until the first sync."""
    sync = _tr()
    same = db.scalar(
        select(BrokerConnection).where(
            BrokerConnection.user_id == caller.user.id,
            BrokerConnection.kind == "traderepublic",
            BrokerConnection.login == body.phone,
        )
    )
    if same is not None:
        sync.cancel_pending(same.id)
        same.name = body.name
        same.pin_encrypted = sync.encrypt_pin(body.pin)
        same.session_state = None
        if same.status == "error":
            same.status, same.status_message = "new", None
        db.commit()
        return _broker_out(same)
    c = BrokerConnection(
        user_id=caller.user.id,
        kind="traderepublic",
        name=body.name,
        login=body.phone,
        pin_encrypted=sync.encrypt_pin(body.pin),
        account_map={},
    )
    db.add(c)
    db.flush()
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="create",
        object_type="broker_connection",
        object_id=c.id,
        before=None,
        after={"name": c.name, "kind": c.kind},
    )
    db.commit()
    return _broker_out(c)


@router.patch("/broker-connections/{cid}")
def update_broker(
    cid: int,
    body: BrokerConnectionUpdate,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    c = _broker(db, caller, cid)
    data = body.model_dump(exclude_unset=True)
    if data.get("pin") or data.get("phone"):
        sync = _tr()
        if data.get("pin"):
            c.pin_encrypted = sync.encrypt_pin(data["pin"])
        if data.get("phone"):
            c.login = data["phone"]
        c.session_state = None  # a new login starts a new session
        if c.status == "error":
            c.status, c.status_message = "new", None
    data.pop("pin", None)
    data.pop("phone", None)
    if data.get("account_map") is not None:
        for key, aid in data["account_map"].items():
            if key not in ("cash", "depot"):
                raise HTTPException(422, "account_map keys are 'cash' and 'depot'")
            if aid is not None:
                _account(db, caller, aid)
    elif "account_map" in data:
        data.pop("account_map")
    for k, v in data.items():
        setattr(c, k, v)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="update",
        object_type="broker_connection",
        object_id=c.id,
        before=None,
        after=dict(data),
    )
    db.commit()
    return _broker_out(c)


@router.delete("/broker-connections/{cid}", status_code=204)
def delete_broker(
    cid: int, caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)
):
    c = _broker(db, caller, cid)
    from tallied.importers.traderepublic.sync import cancel_pending

    cancel_pending(c.id)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="delete",
        object_type="broker_connection",
        object_id=c.id,
        before={"name": c.name},
        after=None,
    )
    db.delete(c)
    db.commit()


@router.post("/broker-connections/{cid}/sync")
def sync_broker(
    cid: int,
    body: SyncIn | None = None,
    caller: Caller = Depends(require("sync:banks")),
    db: Session = Depends(get_db),
):
    """Sync now. Returns the result, or a login to confirm at ``…/login``.

    A token with ``sync:banks`` syncs like the worker: if Trade Republic wants a new login,
    the owner gets the usual notification and the answer says ``login_required``."""
    c = _broker(db, caller, cid)
    sync = _tr()
    if not caller.is_user:
        result = _tr_call(db, sync.sync_connection, db, c.id, interactive=False)
        if result is None:
            db.refresh(c)
            return {"status": c.status, "connection_id": c.id, "message": c.status_message}
        return result.as_dict()
    result = _tr_call(
        db,
        sync.sync_connection,
        db,
        c.id,
        interactive=True,
        history_days=body.history_days if body else None,
    )
    if result is None:
        raise HTTPException(409, "connection is disabled")
    return result.as_dict()


@router.post("/broker-connections/{cid}/login")
def confirm_broker_login(
    cid: int,
    body: LoginIn,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    """Send the authenticator code, or poll the app confirmation with an empty code."""
    c = _broker(db, caller, cid)
    sync = _tr()
    result = _tr_call(db, sync.confirm_login, db, c.id, body.token, body.code)
    if result is None:
        db.refresh(c)
        return {"status": c.status, "connection_id": c.id, "message": c.status_message}
    return result.as_dict()


@router.delete("/broker-connections/{cid}/login", status_code=204)
def cancel_broker_login(
    cid: int, caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)
):
    c = _broker(db, caller, cid)
    from tallied.importers.traderepublic.sync import cancel_pending

    cancel_pending(c.id)
    if c.status == "login_required" and c.session_state:
        c.status = "ok" if c.last_success_at else "new"
    db.commit()
