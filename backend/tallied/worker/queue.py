"""A tiny Postgres-backed job queue (SELECT ... FOR UPDATE SKIP LOCKED). No Redis needed."""

from __future__ import annotations

import logging
import time
import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from tallied.db import get_sessionmaker
from tallied.db.models import Job

log = logging.getLogger(__name__)

Handler = Callable[[Session, dict[str, Any]], None]
HANDLERS: dict[str, Handler] = {}
MAX_ATTEMPTS = 5


def handler(kind: str) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        HANDLERS[kind] = fn
        return fn

    return deco


def enqueue(
    db: Session,
    kind: str,
    payload: dict[str, Any] | None = None,
    *,
    run_at: datetime | None = None,
    unique_key: str | None = None,
    once: bool = False,
) -> Job | None:
    """Queue a job. With `unique_key`, skip if one with that key is pending/running
    (or ever existed, with `once=True`, e.g. for daily jobs keyed by date)."""
    if unique_key:
        stmt = select(Job.id).where(Job.unique_key == unique_key)
        if not once:
            stmt = stmt.where(Job.status.in_(("pending", "running")))
        if db.scalar(stmt.limit(1)):
            return None
    job = Job(
        kind=kind,
        payload=payload or {},
        run_at=run_at or datetime.now(UTC),
        unique_key=unique_key,
    )
    db.add(job)
    db.flush()
    return job


def _claim(db: Session) -> Job | None:
    job = db.scalar(
        select(Job)
        .where(Job.status == "pending", Job.run_at <= datetime.now(UTC))
        .order_by(Job.run_at, Job.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job:
        job.status = "running"
        job.attempts += 1
        db.commit()
    return job


def run_one() -> bool:
    """Run the next due job. Returns False when the queue is empty."""
    maker = get_sessionmaker()
    with maker() as db:
        job = _claim(db)
        if job is None:
            return False
        job_id, kind, payload, attempts = job.id, job.kind, dict(job.payload), job.attempts
    with maker() as db:
        try:
            fn = HANDLERS.get(kind)
            if fn is None:
                raise RuntimeError(f"no handler for job kind {kind!r}")
            fn(db, payload)
            db.commit()
            status, error, retry_at = "done", None, None
        except Exception as e:
            db.rollback()
            log.exception("job %s (%s) failed", job_id, kind)
            error = f"{e}\n{traceback.format_exc(limit=5)}"
            if attempts < MAX_ATTEMPTS:
                status, retry_at = "pending", datetime.now(UTC) + timedelta(minutes=2**attempts)
            else:
                status, retry_at = "failed", None
    with maker() as db:
        job = db.get(Job, job_id)
        assert job is not None
        job.status, job.last_error = status, error
        if retry_at:
            job.run_at = retry_at
        if status in ("done", "failed"):
            job.finished_at = datetime.now(UTC)
        db.commit()
    return True


def cleanup(db: Session, keep_days: int = 14) -> None:
    db.execute(
        text(
            "DELETE FROM jobs WHERE status = 'done'"
            " AND finished_at < now() - make_interval(days => :d)"
        ),
        {"d": keep_days},
    )


def run_forever(poll_seconds: float = 2.0, stop: Callable[[], bool] = lambda: False) -> None:
    from tallied.worker import schedule, tasks  # noqa: F401 - registers handlers

    log.info("worker started with handlers: %s", ", ".join(sorted(HANDLERS)))
    last_tick = 0.0
    while not stop():
        if time.monotonic() - last_tick > 60:
            schedule.tick()
            last_tick = time.monotonic()
        if not run_one():
            time.sleep(poll_seconds)
