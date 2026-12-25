"""Periodic work, checked once a minute by the worker: enqueue what's due."""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from tallied import rates
from tallied.config import get_settings
from tallied.db import get_sessionmaker
from tallied.db.models import BankConnection, BrokerConnection, OpenBankingConnection, User
from tallied.importers.enablebanking.sync import available as open_banking_available
from tallied.importers.fints.sync import fints_enabled
from tallied.importers.traderepublic.sync import available as brokers_available
from tallied.worker.queue import enqueue


def tick() -> None:
    settings = get_settings()
    now = datetime.now(UTC)
    with get_sessionmaker()() as db:
        if fints_enabled(db):
            interval = timedelta(minutes=settings.fints_sync_interval_minutes)
            for conn in db.scalars(
                select(BankConnection).where(
                    BankConnection.enabled.is_(True), BankConnection.status.in_(("ok", "error"))
                )
            ):
                if conn.last_sync_at is None or now - conn.last_sync_at >= interval:
                    enqueue(
                        db,
                        "fints_sync",
                        {"connection_id": conn.id},
                        unique_key=f"fints_sync:{conn.id}",
                    )
        if brokers_available():
            interval = timedelta(minutes=settings.fints_sync_interval_minutes)
            for broker in db.scalars(
                select(BrokerConnection).where(
                    BrokerConnection.enabled.is_(True),
                    BrokerConnection.status.in_(("ok", "error")),
                )
            ):
                if broker.last_sync_at is None or now - broker.last_sync_at >= interval:
                    enqueue(
                        db,
                        "broker_sync",
                        {"connection_id": broker.id},
                        unique_key=f"broker_sync:{broker.id}",
                    )
        if open_banking_available(db):
            interval = timedelta(minutes=settings.open_banking_sync_interval_minutes)
            for ob in db.scalars(
                select(OpenBankingConnection).where(
                    OpenBankingConnection.enabled.is_(True),
                    OpenBankingConnection.status.in_(("ok", "error")),
                )
            ):
                if ob.last_sync_at is None or now - ob.last_sync_at >= interval:
                    enqueue(
                        db,
                        "open_banking_sync",
                        {"connection_id": ob.id},
                        unique_key=f"open_banking_sync:{ob.id}",
                    )
        if rates.due(db, date.today()):
            # A failed job is retried by the queue; at most one new one per hour.
            enqueue(db, "exchange_rates", unique_key=f"exchange_rates:{now:%Y-%m-%dT%H}", once=True)
        day = now.strftime("%Y-%m-%d")
        for user_id in db.scalars(select(User.id)):
            enqueue(
                db,
                "daily_checks",
                {"user_id": user_id},
                unique_key=f"daily:{user_id}:{day}",
                once=True,
            )
            enqueue(
                db,
                "detect_subscriptions",
                {"user_id": user_id},
                unique_key=f"subs:{user_id}:{day}",
                once=True,
            )
        enqueue(db, "cleanup", unique_key=f"cleanup:{day}", once=True)
        db.commit()
