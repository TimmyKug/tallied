"""Open banking connections (Enable Banking): the application, banks, consent and sync."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from tallied import audit
from tallied.api.deps import Caller, require, require_session_or_admin
from tallied.api.routes_imports import SyncIn, _account
from tallied.db import get_db
from tallied.db.models import OpenBankingConnection
from tallied.importers.enablebanking import sync

router = APIRouter(prefix="/api/open-banking", tags=["open banking"])


class AppIn(BaseModel):
    # Empty removes the application.
    app_id: str | None = Field(None, max_length=64)
    # PEM; may be left out to keep the stored key (e.g. when only the ID is corrected).
    private_key: str | None = Field(None, max_length=20000)


class ConnectionIn(BaseModel):
    aspsp_name: str = Field(min_length=1, max_length=200)
    aspsp_country: str = Field(pattern=r"^[A-Za-z]{2}$")
    name: str | None = Field(None, min_length=1, max_length=200)
    psu_type: str = Field("personal", pattern=r"^(personal|business)$")
    language: str | None = Field(None, pattern=r"^[a-z]{2}$")
    # Started in the phone app: the bank's page returns to the app afterwards.
    app: bool = False


class ConnectionUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    enabled: bool | None = None
    # Account key (from ``accounts``) → Tallied account ID, or null to ignore that account.
    account_map: dict[str, int | None] | None = None


class AuthorizeIn(BaseModel):
    language: str | None = Field(None, pattern=r"^[a-z]{2}$")
    # Started in the phone app: the bank's page returns to the app afterwards.
    app: bool = False


def _call(db: Session, fn, *args, **kwargs):
    try:
        out = fn(*args, **kwargs)
    except sync.OpenBankingUnavailable as e:
        db.commit()
        raise HTTPException(503, str(e)) from e
    except sync.OpenBankingError as e:
        db.commit()  # keep the recorded status
        raise HTTPException(502, str(e)) from e
    db.commit()
    return out


def _out(c: OpenBankingConnection) -> dict[str, Any]:
    mapping = c.account_map or {}
    accounts = []
    for a in c.session_accounts or []:
        iban = a.get("iban") or ""
        key = sync.account_key(a)
        accounts.append(
            {
                "key": key,
                "name": a.get("name"),
                "iban_last4": iban[-4:] or None,
                "currency": a.get("currency"),
                "account_id": mapping.get(key),
                "ignored": key in mapping and mapping[key] is None,
            }
        )
    return {
        "id": c.id,
        "provider": c.provider,
        "name": c.name,
        "aspsp_name": c.aspsp_name,
        "aspsp_country": c.aspsp_country,
        "psu_type": c.psu_type,
        "has_session": bool(c.session_state),
        "valid_until": c.valid_until,
        "status": c.status,
        "status_message": c.status_message,
        "last_sync_at": c.last_sync_at,
        "last_success_at": c.last_success_at,
        "accounts": accounts,
        "enabled": c.enabled,
    }


def _conn(db: Session, caller: Caller, cid: int) -> OpenBankingConnection:
    c = db.get(OpenBankingConnection, cid)
    if not c or c.user_id != caller.user.id:
        raise HTTPException(404, "connection not found")
    return c


# --- the application ----------------------------------------------------------------------------


@router.get("/app")
def get_app(caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)):
    return sync.app_status(db)


@router.put("/app")
def put_app(
    body: AppIn, caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)
):
    """Save the Enable Banking application (empty ID removes it). Admins only."""
    if not caller.user.is_admin:
        raise HTTPException(403, "only an admin may change the Enable Banking application")
    app_id = (body.app_id or "").strip() or None
    try:
        sync.set_app(db, app_id, body.private_key, caller.user.id)
    except sync.OpenBankingError as e:
        raise HTTPException(422, str(e)) from e
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="update" if app_id else "delete",
        object_type="enablebanking_app",
        object_id=None,
        before=None,
        after={"app_id": app_id},
    )
    db.commit()
    return sync.app_status(db)


@router.get("/banks")
def banks(country: str, caller: Caller = Depends(require("read")), db: Session = Depends(get_db)):
    if len(country) != 2 or not country.isalpha():
        raise HTTPException(422, "country is a two-letter code, e.g. DE")
    found = _call(db, sync.list_aspsps, db, country)
    return sorted(
        (sync.bank_summary(a) for a in found), key=lambda b: str(b.get("name") or "").lower()
    )


# --- connections --------------------------------------------------------------------------------


@router.get("/connections")
def list_connections(caller: Caller = Depends(require("read")), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(OpenBankingConnection)
        .where(OpenBankingConnection.user_id == caller.user.id)
        .order_by(OpenBankingConnection.id)
    ).all()
    return [_out(c) for c in rows]


@router.post("/connections", status_code=201)
def create_connection(
    body: ConnectionIn,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    """Add a bank and get the link to approve access there (``url``)."""
    country = body.aspsp_country.upper()
    same = db.scalar(
        select(OpenBankingConnection).where(
            OpenBankingConnection.user_id == caller.user.id,
            OpenBankingConnection.aspsp_name == body.aspsp_name,
            OpenBankingConnection.aspsp_country == country,
            OpenBankingConnection.psu_type == body.psu_type,
        )
    )
    c = same
    if c is None:
        c = OpenBankingConnection(
            user_id=caller.user.id,
            name=body.name or body.aspsp_name,
            aspsp_name=body.aspsp_name,
            aspsp_country=country,
            psu_type=body.psu_type,
            account_map={},
            session_accounts=[],
        )
        db.add(c)
        db.flush()
        audit.record(
            db,
            user_id=caller.user.id,
            actor=caller.actor,
            action="create",
            object_type="open_banking_connection",
            object_id=c.id,
            before=None,
            after={"name": c.name, "bank": f"{c.aspsp_name} ({c.aspsp_country})"},
        )
    elif body.name:
        c.name = body.name
    url = _call(db, sync.start_auth, db, c, body.language, app=body.app)
    return {"connection": _out(c), "url": url}


@router.post("/connections/{cid}/authorize")
def authorize(
    cid: int,
    body: AuthorizeIn | None = None,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    """A new link to approve (or renew) access at the bank."""
    c = _conn(db, caller, cid)
    url = _call(
        db, sync.start_auth, db, c, body.language if body else None, app=bool(body and body.app)
    )
    return {"url": url}


@router.get("/callback", include_in_schema=False)
def callback(
    state: str = "",
    code: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
):
    """Where the bank sends the browser back. The state (known only to the browser that
    started the approval) identifies the connection; no login is needed here, so it also
    works when the approval was opened from the phone app (which gets sent back to itself)."""
    base = sync.return_url(state) + "?"
    c = sync.connection_for_state(db, state)
    if c is None:
        return RedirectResponse(
            base + urlencode({"open_banking_error": "This approval link is no longer valid."}),
            status_code=303,
        )
    try:
        sync.finish_auth(db, c, code, error)
    except sync.OpenBankingError as e:
        db.commit()
        return RedirectResponse(
            base + urlencode({"open_banking": c.id, "open_banking_error": str(e)}),
            status_code=303,
        )
    db.commit()
    return RedirectResponse(
        base + urlencode({"open_banking": c.id, "open_banking_connected": 1}), status_code=303
    )


@router.patch("/connections/{cid}")
def update_connection(
    cid: int,
    body: ConnectionUpdate,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    c = _conn(db, caller, cid)
    data = body.model_dump(exclude_unset=True)
    if data.get("account_map") is not None:
        known = {a["key"] for a in _out(c)["accounts"]}
        for key, aid in data["account_map"].items():
            if key not in known:
                raise HTTPException(422, f"unknown account {key!r}")
            if aid is not None:
                _account(db, caller, aid)
        data["account_map"] = {**(c.account_map or {}), **data["account_map"]}
    elif "account_map" in data:
        data.pop("account_map")
    for k, v in data.items():
        setattr(c, k, v)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="update",
        object_type="open_banking_connection",
        object_id=c.id,
        before=None,
        after={k: v for k, v in data.items() if k != "account_map"},
    )
    db.commit()
    return _out(c)


@router.delete("/connections/{cid}", status_code=204)
def delete_connection(
    cid: int, caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)
):
    """Remove the connection and end the consent at the bank. Accounts and bookings stay."""
    c = _conn(db, caller, cid)
    sync.end_session(db, c)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="delete",
        object_type="open_banking_connection",
        object_id=c.id,
        before={"name": c.name},
        after=None,
    )
    db.delete(c)
    db.commit()


@router.post("/connections/{cid}/sync")
def sync_now(
    cid: int,
    request: Request,
    body: SyncIn | None = None,
    caller: Caller = Depends(require("sync:banks")),
    db: Session = Depends(get_db),
):
    """Sync now. From the app, the bank sees the user as present (no daily limit); a token
    with ``sync:banks`` syncs like the worker and gets the status back instead of errors."""
    c = _conn(db, caller, cid)
    if not caller.is_user:
        result = _call(db, sync.sync_connection, db, c.id, interactive=False)
        if result is None:
            db.refresh(c)
            return {"status": c.status, "connection_id": c.id, "message": c.status_message}
        return result.as_dict()
    result = _call(
        db,
        sync.sync_connection,
        db,
        c.id,
        interactive=True,
        history_days=body.history_days if body else None,
        request_headers=dict(request.headers),
        client_ip=request.client.host if request.client else None,
    )
    if result is None:
        raise HTTPException(409, "connection is disabled")
    return result.as_dict()
