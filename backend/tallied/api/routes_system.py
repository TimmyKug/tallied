"""Instance metadata, events (in-app notifications), notification channels, audit log, jobs."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from tallied import __version__, audit
from tallied.api.deps import Caller, require, require_session_or_admin
from tallied.api.schemas import AuditOut, ChannelIn, ChannelOut, EventOut
from tallied.config import get_settings
from tallied.db import get_db
from tallied.db.models import AuditLog, Event, Job, NotificationChannel, User
from tallied.notify import events as notify
from tallied.security import SCOPES

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/meta")
def meta(db: Session = Depends(get_db)):
    """Public facts about this instance (no login needed): used by the login screen."""
    from tallied.importers.fints.sync import fints_enabled
    from tallied.integrations import paperless

    s = get_settings()
    return {
        "name": "Tallied",
        "version": __version__,
        "fints_enabled": fints_enabled(),
        "paperless_enabled": paperless.enabled(),
        "signup_open": s.allow_signup and not db.scalar(select(func.count()).select_from(User)),
        "scopes": SCOPES,
        "event_types": notify.EVENT_TYPES,
    }


# --- events -----------------------------------------------------------------------------------


@router.get("/events", response_model=list[EventOut])
def list_events(
    unread: bool = False,
    limit: int = 50,
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    q = select(Event).where(Event.user_id == caller.user.id)
    if unread:
        q = q.where(Event.read_at.is_(None))
    return db.scalars(
        q.order_by(Event.created_at.desc(), Event.id.desc()).limit(min(limit, 500))
    ).all()


@router.get("/events/unread-count")
def unread_count(caller: Caller = Depends(require("read")), db: Session = Depends(get_db)):
    n = db.scalar(
        select(func.count(Event.id)).where(Event.user_id == caller.user.id, Event.read_at.is_(None))
    )
    return {"count": n or 0}


@router.post("/events/read")
def mark_read(
    ids: list[int] | None = None,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    """Mark events read: the given IDs, or all of them."""
    q = update(Event).where(Event.user_id == caller.user.id, Event.read_at.is_(None))
    if ids:
        q = q.where(Event.id.in_(ids))
    res = db.execute(q.values(read_at=datetime.now(UTC)))
    db.commit()
    return {"marked": res.rowcount}  # type: ignore[attr-defined]


# --- notification channels --------------------------------------------------------------------


def _channel(db: Session, caller: Caller, cid: int) -> NotificationChannel:
    ch = db.get(NotificationChannel, cid)
    if not ch or ch.user_id != caller.user.id:
        raise HTTPException(404, "channel not found")
    return ch


def _check_events(names: list[str]) -> None:
    unknown = [n for n in names if n not in notify.EVENT_TYPES]
    if unknown:
        raise HTTPException(422, f"unknown event types: {', '.join(unknown)}")


@router.get("/channels", response_model=list[ChannelOut])
def list_channels(
    caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)
):
    return db.scalars(
        select(NotificationChannel)
        .where(NotificationChannel.user_id == caller.user.id)
        .order_by(NotificationChannel.id)
    ).all()


@router.post("/channels", response_model=ChannelOut, status_code=201)
def create_channel(
    body: ChannelIn,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    _check_events(body.events)
    ch = NotificationChannel(user_id=caller.user.id, **body.model_dump())
    db.add(ch)
    db.flush()
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="create",
        object_type="channel",
        object_id=ch.id,
        after={"kind": ch.kind, "name": ch.name},
    )
    db.commit()
    return ch


@router.put("/channels/{cid}", response_model=ChannelOut)
def update_channel(
    cid: int,
    body: ChannelIn,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    ch = _channel(db, caller, cid)
    _check_events(body.events)
    for k, v in body.model_dump().items():
        setattr(ch, k, v)
    db.commit()
    return ch


@router.delete("/channels/{cid}", status_code=204)
def delete_channel(
    cid: int, caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)
):
    ch = _channel(db, caller, cid)
    db.delete(ch)
    db.commit()


@router.post("/channels/{cid}/test")
def test_channel(
    cid: int, caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)
):
    """Send a test notification right away (not via the queue) and report the result."""
    ch = _channel(db, caller, cid)
    ev = Event(
        id=0,
        user_id=caller.user.id,
        type="test",
        title="Tallied test notification",
        body="If you can read this, notifications work.",
        data={},
        link="/settings",
    )
    try:
        if ch.kind == "ntfy":
            notify._ntfy(ch, ev, get_settings().base_url)
        else:
            notify._webhook(ch, ev)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"delivery failed: {e}") from e
    return {"ok": True}


# --- audit log and jobs -----------------------------------------------------------------------


@router.get("/audit", response_model=list[AuditOut])
def audit_log(
    object_type: str | None = None,
    object_id: int | None = None,
    limit: int = 100,
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    q = select(AuditLog).where(AuditLog.user_id == caller.user.id)
    if object_type:
        q = q.where(AuditLog.object_type == object_type)
    if object_id is not None:
        q = q.where(AuditLog.object_id == object_id)
    return db.scalars(q.order_by(AuditLog.id.desc()).limit(min(limit, 1000))).all()


@router.get("/jobs")
def jobs(caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)):
    """Background job overview (the queue is shared by all users of the instance)."""
    counts = dict(db.execute(select(Job.status, func.count(Job.id)).group_by(Job.status)).all())
    failed = db.scalars(select(Job).where(Job.status == "failed").order_by(Job.id.desc()).limit(20))
    return {
        "counts": counts,
        "recent_failures": [
            {
                "id": j.id,
                "kind": j.kind,
                "attempts": j.attempts,
                "error": (j.last_error or "")[:500],
                "finished_at": j.finished_at,
            }
            for j in failed
        ],
    }
