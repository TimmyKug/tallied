"""Shared expenses from apps that split costs in a group (Splitwise, Finanzguru Split,
Tricount).

A group becomes an own account that holds what the others owe you (or you owe them), so its
balance is the one the app shows. What you paid for the group is already in Tallied from your
bank and is never booked a second time; see `booking.py`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

EXPENSE = "expense"
INCOME = "income"  # money the group received, e.g. a deposit paid back
SETTLEMENT = "settlement"  # one member paying another back

#: Import sources whose accounts are groups, not places where money really is.
SOURCES = {
    "splitwise": "Splitwise",
    "finanzgurusplit": "Finanzguru Split",
    "tricount": "Tricount",
}


@dataclass
class SharedEntry:
    ref: str  # changes when the entry is edited in the app
    day: date
    title: str
    currency: str
    cost: Decimal
    net: dict[str, Decimal]  # what each person gets back (+) or owes (-) because of it
    # Who paid (for income: received) how much; None if the file doesn't say.
    paid: dict[str, Decimal] | None
    kind: str = EXPENSE
    category: str = ""

    @property
    def payer(self) -> str:
        """Whom to name as the other side of what you owe."""
        return ", ".join(self.paid or [p for p, v in self.net.items() if v > 0])


@dataclass
class SharedGroup:
    """The entries of one group in one currency."""

    key: str  # recognises the group next time
    name: str
    currency: str
    entries: list[SharedEntry] = field(default_factory=list)
    anonymous: bool = False  # the file gives only IDs for the other members

    def balance(self, me: str) -> Decimal:
        return sum((e.net.get(me, Decimal(0)) for e in self.entries), Decimal(0))

    def settle(self, me: str) -> None:
        """The user says nobody owes anything any more, but the file lacks what the others
        entered. What the group still seems to owe is then the user's share of that; one entry
        stands for it. When a later file differs, so does the entry, and the old one goes."""
        if (left := self.balance(me)) > 0:
            day = max(e.day for e in self.entries if e.net.get(me))
            title = f"{self.name}: your share of what others paid"
            self.entries.append(
                SharedEntry(f"settled:{day}", day, title, self.currency, left, {me: -left}, None)
            )


@dataclass
class SharedFile:
    source: str  # key of SOURCES
    title: str
    people: list[str]
    groups: list[SharedGroup]
    errors: list[str] = field(default_factory=list)
    # Whether everyone's entries are in it, so that the balances can be trusted.
    complete: bool = True


def by_currency(key: str, title: str, entries: list[SharedEntry]) -> list[SharedGroup]:
    groups: dict[str, SharedGroup] = {}
    for e in entries:
        groups.setdefault(
            e.currency, SharedGroup(f"{key}|{e.currency}", title, e.currency)
        ).entries.append(e)
    if len(groups) > 1:
        for g in groups.values():
            g.name = f"{title} ({g.currency})"
    return list(groups.values())
