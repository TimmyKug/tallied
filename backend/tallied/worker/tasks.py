"""Job handlers."""

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from tallied.notify.events import deliver
from tallied.worker.queue import cleanup, handler


@handler("deliver_event")
def deliver_event(db: Session, payload: dict[str, Any]) -> None:
    deliver(db, int(payload["event_id"]))


@handler("cleanup")
def cleanup_jobs(db: Session, payload: dict[str, Any]) -> None:
    cleanup(db)


@handler("exchange_rates")
def exchange_rates(db: Session, payload: dict[str, Any]) -> None:
    from tallied import rates

    rates.update(db, date.today())


@handler("fints_sync")
def fints_sync(db: Session, payload: dict[str, Any]) -> None:
    from tallied.importers.fints.sync import sync_connection

    sync_connection(db, int(payload["connection_id"]), interactive=False)


@handler("broker_sync")
def broker_sync(db: Session, payload: dict[str, Any]) -> None:
    from tallied.importers.traderepublic.sync import sync_connection

    sync_connection(db, int(payload["connection_id"]), interactive=False)


@handler("open_banking_sync")
def open_banking_sync(db: Session, payload: dict[str, Any]) -> None:
    from tallied.importers.enablebanking.sync import sync_connection

    sync_connection(db, int(payload["connection_id"]), interactive=False)


@handler("detect_subscriptions")
def detect_subscriptions(db: Session, payload: dict[str, Any]) -> None:
    from tallied.automation.subscriptions import detect_and_store

    detect_and_store(db, int(payload["user_id"]))


@handler("daily_checks")
def daily_checks(db: Session, payload: dict[str, Any]) -> None:
    from tallied.automation.checks import run_daily_checks

    run_daily_checks(db, int(payload["user_id"]))
