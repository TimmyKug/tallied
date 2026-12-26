"""Depot holdings: dated snapshots of securities, and the market value they give an account.

A depot's ledger balance is what went in and out (purchases, sales), which says little
about what it is worth. Once an account has a holdings snapshot, its value is the market
value of the latest snapshot on or before the day asked about; before the first snapshot
the ledger balance is used. Snapshots come from FinTS (HKWPD) or are entered by hand.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from tallied.db.models import Account, Holding
from tallied.domain import ledger

_ISIN_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")


class HoldingError(ValueError):
    """Invalid holdings input (shown to the user as a 422)."""


@dataclass
class Position:
    name: str
    quantity: Decimal
    market_value: Decimal
    isin: str = ""
    price: Decimal | None = None
    currency: str = "EUR"
    acquisition_price: Decimal | None = None


def valid_isin(isin: str) -> bool:
    """ISO 6166 check: two letters, nine alphanumerics, one check digit (Luhn)."""
    if len(isin) != 12 or not isin[:2].isalpha() or not isin[-1].isdigit():
        return False
    if not set(isin) <= _ISIN_CHARS:
        return False
    digits = "".join(str(int(c, 36)) for c in isin)
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def replace_snapshot(
    db: Session,
    account: Account,
    positions: list[Position],
    valuation_date: date,
    source: str,
) -> list[Holding]:
    """Store `positions` as the account's snapshot for `valuation_date` (replacing that day)."""
    seen: set[tuple[str, str]] = set()
    for p in positions:
        p.isin = (p.isin or "").strip().upper()
        p.name = ledger.normalize_name(p.name or "")[:200]
        if not p.name and not p.isin:
            raise HoldingError("every position needs a name or an ISIN")
        if p.isin and not valid_isin(p.isin):
            raise HoldingError(f"{p.isin} is not a valid ISIN")
        if p.quantity < 0 or not p.market_value.is_finite():
            raise HoldingError(f"{p.name or p.isin}: quantity and value must be numbers ≥ 0")
        p.name = p.name or p.isin
        key = (p.isin, p.name)
        if key in seen:
            raise HoldingError(f"{p.name} is listed twice")
        seen.add(key)
    db.execute(
        delete(Holding).where(
            Holding.account_id == account.id, Holding.valuation_date == valuation_date
        )
    )
    rows = [
        Holding(
            user_id=account.user_id,
            account_id=account.id,
            valuation_date=valuation_date,
            isin=p.isin,
            name=p.name,
            quantity=p.quantity,
            price=p.price,
            market_value=p.market_value.quantize(Decimal("0.0001")),
            currency=(p.currency or "EUR").upper()[:3],
            acquisition_price=p.acquisition_price,
            source=source,
        )
        for p in positions
    ]
    db.add_all(rows)
    db.flush()
    return rows


def from_fints(holdings: list[Any], today: date) -> tuple[list[Position], date]:
    """Positions from python-fints ``Holding`` tuples, and the snapshot's valuation date."""
    positions = []
    dates = []
    for h in holdings:
        pieces = _dec(getattr(h, "pieces", None)) or Decimal(0)
        price = _dec(getattr(h, "market_value", None))
        total = _dec(getattr(h, "total_value", None))
        if total is None:
            total = (price or Decimal(0)) * pieces
        currency = getattr(h, "value_symbol", None)
        quoted_in_currency = isinstance(currency, str) and len(currency) == 3
        positions.append(
            Position(
                name=str(getattr(h, "name", "") or "").strip(),
                isin=str(getattr(h, "ISIN", "") or "").strip(),
                quantity=pieces,
                # MT535 quotes bonds in % of nominal; only the total is in money then.
                price=price if quoted_in_currency else None,
                market_value=total,
                currency=str(currency) if quoted_in_currency else "EUR",
                acquisition_price=(
                    _dec(getattr(h, "acquisitionprice", None)) if quoted_in_currency else None
                ),
            )
        )
        d = getattr(h, "valuation_date", None)
        if isinstance(d, date):
            dates.append(d)
    valued = max(dates) if dates else today
    return positions, min(valued, today)


def latest(db: Session, account_id: int, at: date | None = None) -> list[Holding]:
    """The account's newest snapshot on or before `at` (empty if there is none)."""
    conds = [Holding.account_id == account_id]
    if at:
        conds.append(Holding.valuation_date <= at)
    day = db.scalar(select(func.max(Holding.valuation_date)).where(*conds))
    if day is None:
        return []
    return list(
        db.scalars(
            select(Holding)
            .where(Holding.account_id == account_id, Holding.valuation_date == day)
            .order_by(Holding.market_value.desc(), Holding.name)
        )
    )


def market_values(
    db: Session, user_id: int, account_ids: list[int] | None = None, at: date | None = None
) -> dict[int, tuple[Decimal, date]]:
    """Per account with holdings: (market value of the latest snapshot, its date)."""
    conds = [Holding.user_id == user_id]
    if account_ids is not None:
        if not account_ids:
            return {}
        conds.append(Holding.account_id.in_(account_ids))
    if at:
        conds.append(Holding.valuation_date <= at)
    newest = (
        select(Holding.account_id, func.max(Holding.valuation_date).label("day"))
        .where(*conds)
        .group_by(Holding.account_id)
        .subquery()
    )
    rows = db.execute(
        select(Holding.account_id, newest.c.day, func.sum(Holding.market_value))
        .join(
            newest,
            (Holding.account_id == newest.c.account_id) & (Holding.valuation_date == newest.c.day),
        )
        .group_by(Holding.account_id, newest.c.day)
    ).all()
    return {aid: (Decimal(total), day) for aid, day, total in rows}


def values(
    db: Session,
    user_id: int,
    account_ids: list[int] | None = None,
    at: date | None = None,
    unconverted: set[str] | None = None,
) -> dict[int, Decimal]:
    """Like ``ledger.balances``, but depots with holdings count at market value."""
    bal = ledger.balances(db, user_id, account_ids, at=at, unconverted=unconverted)
    for aid, (value, _day) in market_values(db, user_id, list(bal), at=at).items():
        bal[aid] = value
    return bal


def history(db: Session, account_id: int, limit: int = 120) -> list[dict[str, str]]:
    """Total market value per snapshot date, oldest first."""
    rows = db.execute(
        select(Holding.valuation_date, func.sum(Holding.market_value))
        .where(Holding.account_id == account_id)
        .group_by(Holding.valuation_date)
        .order_by(Holding.valuation_date.desc())
        .limit(limit)
    ).all()
    return [{"date": d.isoformat(), "value": str(v)} for d, v in reversed(rows)]
