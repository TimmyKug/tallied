"""Totals across currencies: everything is converted into one currency before it is added up.

Rates are stored per day as units per euro (`ExchangeRate`), for every currency the source
lists, and are fetched by the worker (`tallied.rates`). A currency without any rate is never
guessed or added as it is: `Total` leaves it out and names it, and whoever shows the total
says so.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, union
from sqlalchemy.orm import Session

from tallied.db.models import (
    OWN_ACCOUNT_TYPES,
    Account,
    Budget,
    ExchangeRate,
    Subscription,
    Transaction,
    User,
)

BASE = "EUR"  # what the stored rates are based on
CENT = Decimal("0.01")


class Rates:
    """Converts into `main`. A day's rate is the last one known by then; for days before the
    first known rate, that first one."""

    def __init__(self, db: Session, main: str):
        self._db = db
        self.main = main
        self._series: dict[str, tuple[list[date], list[Decimal]]] = {}

    def _load(self, currency: str) -> tuple[list[date], list[Decimal]]:
        if currency not in self._series:
            rate = ExchangeRate.rates[currency].as_string()
            rows = self._db.execute(
                select(ExchangeRate.day, rate).where(rate.is_not(None)).order_by(ExchangeRate.day)
            ).all()
            self._series[currency] = ([d for d, _ in rows], [Decimal(r) for _, r in rows])
        return self._series[currency]

    def _per_euro(self, currency: str, day: date) -> Decimal | None:
        if currency == BASE:
            return Decimal(1)
        days, rates = self._load(currency)
        if not days:
            return None
        return rates[max(bisect_right(days, day) - 1, 0)]

    def last_day(self, currency: str) -> date | None:
        days, _ = self._load(currency)
        return days[-1] if days else None

    def convert(
        self, amount: Decimal, currency: str, day: date, to: str | None = None
    ) -> Decimal | None:
        """None if there is no rate for one of the two currencies."""
        to = to or self.main
        if currency == to:
            return amount
        have, want = self._per_euro(currency, day), self._per_euro(to, day)
        if not have or not want:
            return None
        return amount * want / have


def for_user(db: Session, user_id: int) -> Rates:
    return Rates(db, db.scalar(select(User.currency).where(User.id == user_id)) or BASE)


@dataclass
class Total:
    """A sum in one currency (`to`, else the user's main one)."""

    rates: Rates
    to: str | None = None
    _sum: Decimal = Decimal(0)
    _converted: bool = False
    _missing: set[str] = field(default_factory=set)

    def add(self, amount: Decimal, currency: str, day: date) -> None:
        if not amount:
            return
        value = self.rates.convert(amount, currency, day, self.to)
        if value is None:
            self._missing.add(currency)
            return
        self._converted = self._converted or value is not amount
        self._sum += value

    @property
    def value(self) -> Decimal:
        return self._sum.quantize(CENT) if self._converted else self._sum

    @property
    def unconverted(self) -> list[str]:
        """Currencies left out of the sum, as there is no rate for them."""
        return sorted(self._missing)


def _used(user_id: int) -> Any:
    return union(
        select(Account.currency).where(
            Account.user_id == user_id, Account.type.in_(OWN_ACCOUNT_TYPES)
        ),
        *(
            select(model.currency).where(model.user_id == user_id)
            for model in (Transaction, Budget, Subscription)
        ),
    )


def rates_needed(db: Session) -> bool:
    """Whether anybody here has money in a currency other than their main one."""
    return any(
        set(db.scalars(_used(user_id))) - {main}
        for user_id, main in db.execute(select(User.id, User.currency))
    )


def overview(db: Session, user_id: int, today: date) -> dict[str, Any]:
    """The user's currencies: today's rates into the main one, and what can't be converted."""
    rates = for_user(db, user_id)
    foreign = sorted(set(db.scalars(_used(user_id))) - {rates.main})
    found = {c: rates.convert(Decimal(1), c, today) for c in foreign}
    days = [
        d
        for c in {rates.main, *(c for c, r in found.items() if r)} - {BASE}
        if (d := rates.last_day(c))
    ]
    # An account's balance adds up its bookings as they are, so one with bookings in another
    # currency shows a wrong balance: usually an account made in the wrong currency.
    own = Account.id.in_([Transaction.source_id, Transaction.destination_id])
    side = func.coalesce(Transaction.side, "")
    mixed = db.execute(
        select(Account.id, Account.name, Account.currency, Transaction.currency)
        .join(Transaction, own)
        .where(
            Account.user_id == user_id,
            Account.type.in_(OWN_ACCOUNT_TYPES),
            Account.active.is_(True),
            Transaction.currency != Account.currency,
            (side == "")
            | ((side == "source") & (Account.id == Transaction.source_id))
            | ((side == "destination") & (Account.id == Transaction.destination_id)),
        )
        .distinct()
        .order_by(Account.name, Transaction.currency)
    ).all()
    accounts: dict[int, dict[str, Any]] = {}
    for account_id, name, currency, booked in mixed:
        accounts.setdefault(
            account_id, {"id": account_id, "name": name, "currency": currency, "bookings": []}
        )["bookings"].append(booked)
    return {
        "main": rates.main,
        "rates": {c: str(r) for c, r in found.items() if r},
        "as_of": min(days).isoformat() if days else None,
        "unconverted": [c for c, r in found.items() if not r],
        "mismatched_accounts": list(accounts.values()),
    }
