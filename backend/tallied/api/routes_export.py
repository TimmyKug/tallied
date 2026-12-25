"""Exports: your data, in formats other tools read.

- `GET /api/export/transactions.csv?q=…`: transactions matching a search (all by default),
  one row per part of a split (parts share a `transaction` number), amounts signed from
  your side (negative = money out). Opens in
  Excel/LibreOffice (UTF-8 with BOM; `;` and decimal comma, or `,` and point with `sep=.`).
- `GET /api/export/tallied.json`: everything you entered or imported (accounts, categories,
  tags, rules, budgets, subscriptions, transactions, import profiles), for backups or moving
  elsewhere. Never includes PINs, bank client state, API tokens or notification secrets.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session, selectinload

from tallied import __version__
from tallied.api.deps import Caller, require
from tallied.db import get_db
from tallied.db.models import (
    OWN_ACCOUNT_TYPES,
    Account,
    BankConnection,
    BrokerConnection,
    Budget,
    Category,
    Holding,
    ImportProfile,
    NotificationChannel,
    OpenBankingConnection,
    PiggyBank,
    Rule,
    Subscription,
    Tag,
    Transaction,
    TransactionGroup,
)
from tallied.domain.search import SearchError, build_filter

router = APIRouter(prefix="/api/export", tags=["export"])

CSV_COLUMNS = [
    "date",
    "value_date",
    "account",
    "counterparty",
    "counterparty_iban",
    "amount",
    "currency",
    "type",
    "category",
    "tags",
    "description",
    "notes",
    "pending",
    "id",
    "transaction",
    "refund_of",
    "linked_to",
]


def _stamp() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


@router.get("/transactions.csv")
def transactions_csv(
    q: str = "",
    sep: str = ",",
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    if sep not in (",", "."):
        raise HTTPException(422, "sep (the decimal separator) must be ',' or '.'")
    try:
        cond = build_filter(q, caller.user.id)
    except (SearchError, ValueError) as e:
        raise HTTPException(422, str(e)) from e
    cats = {c.id: c for c in db.scalars(select(Category).where(Category.user_id == caller.user.id))}

    def cat_path(cid: int | None) -> str:
        c = cats.get(cid) if cid else None
        if c is None:
            return ""
        parent = cats.get(c.parent_id) if c.parent_id else None
        return f"{parent.name} / {c.name}" if parent else c.name

    # Built in full (a personal ledger is a few MB at most) so the DB session is only used
    # while the request is being handled.
    def rows() -> str:
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";" if sep == "," else ",", lineterminator="\r\n")
        buf.write("﻿")
        w.writerow(CSV_COLUMNS)
        stmt = (
            select(Transaction)
            .where(Transaction.user_id == caller.user.id, cond)
            .options(
                selectinload(Transaction.tags),
                selectinload(Transaction.source),
                selectinload(Transaction.destination),
            )
            .order_by(Transaction.date.desc(), Transaction.id.desc())
        )
        for tx in db.scalars(stmt):
            own_dst = tx.destination.type in OWN_ACCOUNT_TYPES
            own_src = tx.source.type in OWN_ACCOUNT_TYPES
            if own_src and own_dst and tx.side != "destination":  # transfer: from the paying side
                account, other, amount = tx.source, tx.destination, -tx.amount
            elif own_dst:
                account, other, amount = tx.destination, tx.source, tx.amount
            else:
                account, other, amount = tx.source, tx.destination, -tx.amount
            text = f"{amount:.2f}"
            w.writerow(
                [
                    tx.date.isoformat(),
                    tx.value_date.isoformat() if tx.value_date else "",
                    account.name,
                    other.name,
                    tx.counterparty_iban or "",
                    text.replace(".", ",") if sep == "," else text,
                    tx.currency,
                    tx.type.value,
                    cat_path(tx.category_id),
                    ", ".join(t.name for t in tx.tags),
                    tx.description,
                    tx.notes,
                    "yes" if tx.pending else "",
                    tx.id,
                    tx.group_id,
                    tx.refund_of_id or "",
                    tx.linked_id or "",
                ]
            )
        return buf.getvalue()

    return Response(
        rows(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="tallied-{_stamp()}.csv"'},
    )


# Columns never exported, whatever the table.
_SECRET = {
    "pin_encrypted",
    "client_state",
    "session_state",
    "auth_state",
    "password_hash",
    "token_hash",
    "user_id",
}


def _value(v: Any) -> Any:
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, datetime | date):
        return v.isoformat()
    if isinstance(v, Enum):
        return v.value
    if isinstance(v, bytes):
        return None
    return v


def _row(obj: Any) -> dict[str, Any]:
    return {
        a.key: _value(getattr(obj, a.key))
        for a in inspect(obj).mapper.column_attrs
        if a.key not in _SECRET
    }


@router.get("/tallied.json")
def export_json(caller: Caller = Depends(require("read")), db: Session = Depends(get_db)):
    uid = caller.user.id

    def all_of(model: Any) -> list[dict[str, Any]]:
        return [
            _row(o)
            for o in db.scalars(select(model).where(model.user_id == uid).order_by(model.id))
        ]

    txs = db.scalars(
        select(Transaction)
        .where(Transaction.user_id == uid)
        .options(selectinload(Transaction.tags))
        .order_by(Transaction.id)
    ).all()
    channels = [
        {**r, "config": {k: v for k, v in (r.get("config") or {}).items() if k == "url"}}
        for r in all_of(NotificationChannel)
    ]
    data = {
        "format": "tallied-export",
        "version": 1,
        "app_version": __version__,
        "exported_at": datetime.now(UTC).isoformat(),
        "user": {"username": caller.user.username, "currency": caller.user.currency},
        "accounts": all_of(Account),
        "categories": all_of(Category),
        "tags": all_of(Tag),
        "budgets": all_of(Budget),
        "subscriptions": all_of(Subscription),
        "piggy_banks": all_of(PiggyBank),
        "holdings": all_of(Holding),
        "rules": all_of(Rule),
        "import_profiles": all_of(ImportProfile),
        # Login names only for the owner, not for API tokens (assistants, scripts).
        "bank_connections": [
            r
            if caller.is_user
            else {k: v for k, v in r.items() if k not in ("login", "customer_id")}
            for r in all_of(BankConnection)
        ],
        "broker_connections": [
            r if caller.is_user else {k: v for k, v in r.items() if k != "login"}
            for r in all_of(BrokerConnection)
        ],
        "open_banking_connections": all_of(OpenBankingConnection),
        "notification_channels": channels,
        "transaction_groups": all_of(TransactionGroup),
        "transactions": [{**_row(t), "tags": [tag.id for tag in t.tags]} for t in txs],
    }
    return Response(
        json.dumps(data, ensure_ascii=False, indent=1),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="tallied-{_stamp()}.json"'},
    )
