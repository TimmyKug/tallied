"""Events (things worth telling the user) and their delivery to ntfy/webhooks."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from tallied.config import get_settings
from tallied.db.models import Event, NotificationChannel, Transaction, TransactionType, User
from tallied.domain.currencies import Total, for_user

log = logging.getLogger(__name__)

EVENT_TYPES = {
    "transaction.new": "New transaction",
    "transaction.salary": "Salary received",
    "transaction.double": "Possibly charged twice",
    "account.merged": "Duplicate account merged",
    "budget.warning": "Budget almost used up",
    "budget.exceeded": "Budget exceeded",
    "subscription.detected": "New subscription detected",
    "subscription.price_change": "Subscription price changed",
    "subscription.missed": "Expected payment missing",
    "subscription.deadline": "Cancellation deadline approaching",
    "forecast.low_balance": "Balance forecast below minimum",
    "bank.sync_failed": "Bank sync failed",
    "bank.sca_due": "Bank approval needed soon",
    "bank.tan_required": "Bank approval needed now",
    "month.recap": "Monthly recap",
}


def fmt_money(amount: Decimal, currency: str = "EUR", locale: str = "en") -> str:
    q = f"{Decimal(amount):,.2f}"
    if locale.startswith("de"):
        q = q.replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{q} {'€' if currency == 'EUR' else currency}"
    return f"{'€' if currency == 'EUR' else currency + ' '}{q}"


def emit(
    db: Session,
    user_id: int,
    type: str,
    title: str,
    body: str = "",
    *,
    data: dict[str, Any] | None = None,
    link: str | None = None,
) -> Event:
    ev = Event(user_id=user_id, type=type, title=title, body=body, data=data or {}, link=link)
    db.add(ev)
    db.flush()
    from tallied.worker.queue import enqueue

    enqueue(db, "deliver_event", {"event_id": ev.id})
    return ev


def transactions_imported(db: Session, user_id: int, txs: Iterable[Transaction]) -> None:
    user = db.get(User, user_id)
    if user is None:
        return
    settings = user.settings or {}
    threshold = Decimal(str(settings.get("notify_min_amount") or "0"))
    txs = [t for t in txs if not t.pending]
    worthy = [t for t in txs if Decimal(t.amount) >= threshold]
    if len(worthy) > 5:
        spent = Total(for_user(db, user_id))
        for t in worthy:
            if t.type == TransactionType.WITHDRAWAL:
                spent.add(t.amount, t.currency, t.date)
        body = f"Spent {fmt_money(spent.value, user.currency, user.locale)}"
        if spent.unconverted:
            body += f", and more in {', '.join(spent.unconverted)}"
        emit(
            db,
            user_id,
            "transaction.new",
            f"{len(worthy)} new transactions",
            body,
            link="/transactions",
            data={"count": len(worthy)},
        )
        return
    for t in worthy:
        sign = (
            "−"
            if t.type == TransactionType.WITHDRAWAL
            else "+"
            if t.type == TransactionType.DEPOSIT
            else "⇄"
        )
        cp = t.destination if t.type == TransactionType.WITHDRAWAL else t.source
        is_salary = (
            t.type == TransactionType.DEPOSIT
            and t.category
            and t.category.name.lower()
            in (
                "salary",
                "gehalt",
                "lohn",
            )
        )
        emit(
            db,
            user_id,
            "transaction.salary" if is_salary else "transaction.new",
            f"{sign}{fmt_money(t.amount, t.currency, user.locale)} {cp.name}",
            t.description[:200],
            link=f"/transactions/{t.id}",
            data={"transaction_id": t.id, "amount": str(t.amount), "type": t.type.value},
        )


def double_charges(db: Session, user_id: int, txs: Iterable[Transaction]) -> None:
    from tallied.automation.doubles import find_double_charges

    user = db.get(User, user_id)
    if user is None:
        return
    for new, earlier in find_double_charges(db, user_id, txs):
        when = (
            "on the same day"
            if new.date == earlier.date
            else f"on {earlier.date:%d.%m.} and {new.date:%d.%m.}"
        )
        emit(
            db,
            user_id,
            "transaction.double",
            f"Charged twice? {fmt_money(new.amount, new.currency, user.locale)} "
            f"{new.destination.name}",
            f"Two payments of the same amount {when}. Worth a look if you expected one.",
            link=f"/transactions/{new.id}",
            data={"transaction_id": new.id, "earlier_id": earlier.id, "amount": str(new.amount)},
        )


def _ntfy(channel: NotificationChannel, ev: Event, base_url: str) -> None:
    """Publish via ntfy's JSON API (handles non-ASCII titles, unlike headers)."""
    cfg = channel.config
    server, _, topic = cfg["url"].rstrip("/").rpartition("/")
    payload: dict[str, Any] = {
        "topic": topic,
        "title": ev.title,
        "message": ev.body or ev.title,
        "tags": ["moneybag"],
    }
    if ev.link:
        payload["click"] = base_url.rstrip("/") + ev.link
    if cfg.get("priority"):
        payload["priority"] = int(cfg["priority"])
    headers = {"Authorization": f"Bearer {cfg['token']}"} if cfg.get("token") else {}
    r = httpx.post(server, json=payload, headers=headers, timeout=15)
    r.raise_for_status()


def _webhook(channel: NotificationChannel, ev: Event) -> None:
    body = json.dumps(
        {
            "id": ev.id,
            "type": ev.type,
            "title": ev.title,
            "body": ev.body,
            "data": ev.data,
            "link": ev.link,
            "created_at": ev.created_at.isoformat(),
        }
    ).encode()
    headers = {"Content-Type": "application/json"}
    if channel.config.get("secret"):
        sig = hmac.new(channel.config["secret"].encode(), body, hashlib.sha256).hexdigest()
        headers["X-Tallied-Signature"] = f"sha256={sig}"
    r = httpx.post(channel.config["url"], content=body, headers=headers, timeout=15)
    r.raise_for_status()


def deliver(db: Session, event_id: int) -> None:
    ev = db.get(Event, event_id)
    if ev is None or ev.delivered_at is not None:
        return
    channels = db.scalars(
        select(NotificationChannel).where(
            NotificationChannel.user_id == ev.user_id, NotificationChannel.enabled.is_(True)
        )
    ).all()
    base_url = get_settings().base_url
    errors: list[str] = []
    for ch in channels:
        if ch.events and ev.type not in ch.events:
            continue
        try:
            if ch.kind == "ntfy":
                _ntfy(ch, ev, base_url)
            elif ch.kind == "webhook":
                _webhook(ch, ev)
        except httpx.HTTPError as e:
            log.warning("delivery of event %s to %s failed: %s", ev.id, ch.name, e)
            errors.append(f"{ch.name}: {e}")
    if errors and len(errors) == len([c for c in channels if not c.events or ev.type in c.events]):
        raise RuntimeError("; ".join(errors))
    ev.delivered_at = datetime.now(UTC)
