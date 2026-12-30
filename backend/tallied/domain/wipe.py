"""Deleting a user's data: "start over" (keep the login) and deleting the account."""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from tallied.db import models as m


def wipe_user_data(db: Session, user_id: int) -> dict[str, int]:
    """Delete all of a user's finance data; the login, tokens and channels stay."""
    from tallied.importers.fints.sync import cancel_pending
    from tallied.importers.traderepublic.sync import cancel_pending as cancel_broker_login

    for cid in db.scalars(select(m.BankConnection.id).where(m.BankConnection.user_id == user_id)):
        cancel_pending(cid)
    for cid in db.scalars(
        select(m.BrokerConnection.id).where(m.BrokerConnection.user_id == user_id)
    ):
        cancel_broker_login(cid)
    _end_open_banking(db, user_id)
    counts: dict[str, int] = {}
    # Order matters: bookings before the accounts, categories, budgets… they point at.
    for model in (
        m.RawRecord,
        m.TransactionGroup,  # its transactions and their tag links go with it
        m.ImportBatch,
        m.ImportFile,
        m.ImportProfile,
        m.Holding,
        m.PiggyBank,
        m.Subscription,
        m.Budget,
        m.Rule,
        m.Tag,
        m.BankConnection,
        m.BrokerConnection,
        m.OpenBankingConnection,
        m.Event,
        m.Category,
        m.Account,
    ):
        res = db.execute(delete(model).where(model.user_id == user_id))
        counts[model.__tablename__] = res.rowcount  # type: ignore[attr-defined]
    return counts


def _end_open_banking(db: Session, user_id: int) -> None:
    """End the consents at the banks (best effort) before their connections go."""
    from tallied.importers.enablebanking.sync import end_session

    for conn in db.scalars(
        select(m.OpenBankingConnection).where(m.OpenBankingConnection.user_id == user_id)
    ):
        end_session(db, conn)


def delete_user(db: Session, user_id: int) -> None:
    """Delete the user and everything that belongs to them (sessions, tokens, channels, log)."""
    wipe_user_data(db, user_id)
    db.execute(delete(m.User).where(m.User.id == user_id))
