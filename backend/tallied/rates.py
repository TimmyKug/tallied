"""Fetches exchange rates, as units per euro, from a Frankfurter server (frankfurter.dev:
open source, no key, central banks' rates).

A request asks for all currencies over a fixed period, so it says nothing about this
instance's accounts, currencies or amounts. TALLIED_EXCHANGE_RATES_URL can name another
server, or be empty to turn this off.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

import httpx
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from tallied.config import get_settings
from tallied.db.models import ExchangeRate
from tallied.domain.currencies import BASE, rates_needed

log = logging.getLogger(__name__)

HISTORY_YEARS = 10
WEEK = timedelta(days=7)


def _get(client: httpx.Client, params: dict[str, str]) -> dict[date, dict[str, str]]:
    r = client.get("/rates", params={"base": BASE, **params})
    r.raise_for_status()
    # Rates stay the decimals they were sent as, never floats.
    out: dict[date, dict[str, str]] = defaultdict(dict)
    for row in r.json(parse_float=str, parse_int=str):
        try:
            rate = Decimal(row["rate"])
        except InvalidOperation:
            continue
        if rate.is_finite() and rate > 0:
            out[date.fromisoformat(row["date"])][row["quote"]] = str(rate)
    return out


def _store(db: Session, days: dict[date, dict[str, str]]) -> None:
    if not days:
        return
    stmt = insert(ExchangeRate).values([{"day": d, "rates": r} for d, r in days.items()])
    db.execute(
        stmt.on_conflict_do_update(index_elements=["day"], set_={"rates": stmt.excluded.rates})
    )
    db.commit()
    db.info.pop("rates", None)  # loaded before (currencies.shared)


def _missed(db: Session, today: date) -> list[tuple[date, date]]:
    """The time since the last rates, if the worker didn't get any for more than a week."""
    last = db.scalar(select(func.max(ExchangeRate.day)))
    return [(last + timedelta(days=1), today)] if last and today - last > WEEK else []


def _history(db: Session, today: date) -> list[tuple[date, date]]:
    """What is missing of a fixed number of years, newest year first."""
    first = db.scalar(select(func.min(ExchangeRate.day)))
    out = []
    start = date(today.year - HISTORY_YEARS, 1, 1)
    end = first - timedelta(days=1) if first else today
    while end - start > WEEK:
        year = date(end.year, 1, 1)
        out.append((year, end))
        end = year - timedelta(days=1)
    return out


def due(db: Session, today: date) -> bool:
    return (
        bool(get_settings().exchange_rates_url)
        and (db.get(ExchangeRate, today) is None or bool(_history(db, today)))
        and rates_needed(db)
    )


def update(db: Session, today: date) -> None:
    """Today's rates, then the years before; each year is kept once it is here."""
    if not due(db, today):
        return

    def fetch_weeks(client: httpx.Client, periods: list[tuple[date, date]]) -> None:
        for start, end in periods:
            weeks = _get(
                client, {"from": start.isoformat(), "to": end.isoformat(), "group": "week"}
            )
            # Weeks are named by their Monday, which can lie before `start`.
            _store(db, {max(d, start): r for d, r in weeks.items()})

    with httpx.Client(
        base_url=get_settings().exchange_rates_url,
        timeout=60,
        follow_redirects=True,
        headers={"User-Agent": "tallied"},
    ) as client:
        fetch_weeks(client, _missed(db, today))
        # Each currency comes with the day of its own latest rate; they are today's rates here.
        latest: dict[str, str] = {}
        for _, rates in sorted(_get(client, {}).items()):
            latest.update(rates)
        if not latest:
            raise RuntimeError("the exchange rate server sent no rates")
        _store(db, {today: latest})
        fetch_weeks(client, _history(db, today))
    log.info("exchange rates updated")
