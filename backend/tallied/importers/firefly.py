"""Firefly III exports: the transactions CSV (Export data, or the export command).

The file has one row per split ("journal"). Each names both sides, so a row belongs to one of
your accounts (asset, loan, debt, mortgage) or, for a transfer, to two. It is turned into one
statement per own account; the user picks the Tallied account for each.

Splits that share a group become one booking with parts. If a group pays into different own
accounts (a loan payment: principal to the loan, interest as an expense), each destination is
its own booking, because only one of them is a transfer.

Amounts are read without their sign: the sides say where the money went. Firefly prefixes
cells that a spreadsheet could run as a formula with "'", so expenses arrive as `'-42.10`.
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from tallied.domain.ledger import normalize_iban
from tallied.importers.base import Entry, EntryPart, ImportErrorMessage
from tallied.importers.csv_import import decode

REQUIRED = {
    "group_id",
    "journal_id",
    "type",
    "currency_code",
    "amount",
    "description",
    "date",
    "source_name",
    "source_type",
    "destination_name",
    "destination_type",
}
_LIABILITIES = {"loan", "debt", "mortgage", "credit card"}
_OWN = {"asset account", "default account"} | _LIABILITIES
_OPENING = {"opening balance", "liability credit"}
_ESCAPED = re.compile(r"^'(?=[=+\-@\t\r])")


@dataclass
class FireflyAccount:
    key: str
    name: str
    iban: str | None
    liability: bool = False
    entries: list[Entry] = field(default_factory=list)
    opening: Decimal | None = None
    opening_date: date | None = None
    opening_currency: str = "EUR"

    @property
    def currency(self) -> str:
        used = Counter(e.currency for e in self.entries).most_common(1)
        return used[0][0] if used else self.opening_currency


@dataclass
class FireflyTransfer:
    """Both sides of a transfer between two own accounts. They are only linked once the user
    has chosen where each account goes."""

    source: str  # account keys
    destination: str
    out: Entry
    into: Entry

    @property
    def same_money(self) -> bool:
        """False for a transfer between currencies: Tallied can't hold two amounts for one
        transfer, so its sides stay two bookings and both balances are right."""
        return self.out.currency == self.into.currency and self.out.amount == -self.into.amount


@dataclass
class FireflyFile:
    accounts: list[FireflyAccount]
    transfers: list[FireflyTransfer]
    errors: list[str]

    @property
    def split_bookings(self) -> int:
        return sum(1 for a in self.accounts for e in a.entries if e.parts)


@dataclass
class _Row:
    raw: dict[str, str]
    day: date
    amount: Decimal
    source: str | None  # own account keys
    destination: str | None


def _table(data: bytes) -> tuple[list[str], list[list[str]]]:
    text, _enc = decode(data)
    rows = csv.reader(io.StringIO(text, newline=""))
    header = [h.strip().lower() for h in next(rows, [])]
    return header, [r for r in rows if any(c.strip() for c in r)]


def is_firefly(data: bytes) -> bool:
    try:
        text, _enc = decode(data.split(b"\n", 1)[0])
    except ImportErrorMessage:
        return False
    header = next(csv.reader([text.strip()]), [])
    return {h.strip().lower() for h in header} >= REQUIRED


def _amount(raw: str) -> Decimal:
    try:
        value = abs(Decimal(raw))
    except InvalidOperation as e:
        raise ValueError(f"unreadable amount {raw!r}") from e
    if not value.is_finite():
        raise ValueError(f"unreadable amount {raw!r}")
    return value


def _day(raw: str) -> date:
    """The day as Firefly shows it: 2026-01-05T00:00:00+01:00 is 5 January, whatever UTC says."""
    try:
        return datetime.fromisoformat(raw).date()
    except ValueError as e:
        raise ValueError(f"unreadable date {raw!r}") from e


def _tags(raw: str) -> list[str]:
    return [t.strip() for t in raw.split(",") if t.strip()]


def parse_firefly(data: bytes) -> FireflyFile:
    header, body = _table(data)
    missing = sorted(REQUIRED - set(header))
    if missing:
        raise ImportErrorMessage(f"not a Firefly III export (missing {', '.join(missing)})")

    accounts: dict[str, FireflyAccount] = {}
    errors: list[str] = []

    def own(r: dict[str, str], side: str) -> str | None:
        """The key of the own account on this side, or None for a payee."""
        kind, name = r.get(f"{side}_type", "").lower(), r.get(f"{side}_name", "")
        if kind not in _OWN or not name:
            return None
        # Firefly allows a loan and an asset account with the same name.
        key = f"{name} (liability)" if kind in _LIABILITIES else name
        acct = accounts.setdefault(key, FireflyAccount(key, name, None, kind in _LIABILITIES))
        acct.iban = acct.iban or normalize_iban(r.get(f"{side}_iban", ""))
        return key

    groups: dict[tuple, list[_Row]] = {}
    for n, cells in enumerate(body, start=2):
        r = {h: _ESCAPED.sub("", c).strip() for h, c in zip(header, cells, strict=False)}
        try:
            row = _Row(r, _day(r.get("date", "")), _amount(r.get("amount", "")), None, None)
        except ValueError as e:
            errors.append(f"row {n}: {e}")
            continue
        row.source, row.destination = own(r, "source"), own(r, "destination")
        if row.source is None and row.destination is None:
            errors.append(f"row {n}: neither side is one of your accounts")
            continue
        if r["type"].lower() in _OPENING:
            key = row.destination or row.source
            assert key is not None
            acct = accounts[key]
            signed = row.amount if row.destination else -row.amount
            acct.opening = (acct.opening or Decimal(0)) + signed
            acct.opening_date = min(acct.opening_date or row.day, row.day)
            acct.opening_currency = r["currency_code"].upper()[:3] or "EUR"
            continue
        if row.source == row.destination or not row.amount:
            continue
        group = r["group_id"] or f"journal {r['journal_id']}"
        k = (group, row.day, row.source, row.destination, r["currency_code"])
        groups.setdefault(k, []).append(row)

    transfers: list[FireflyTransfer] = []
    for rows in groups.values():
        first = rows[0]
        if first.source and first.destination:
            t = _transfer(rows, accounts)
            accounts[t.source].entries.append(t.out)
            accounts[t.destination].entries.append(t.into)
            transfers.append(t)
        else:
            key = first.source or first.destination
            assert key is not None
            accounts[key].entries.append(_booking(rows))
    return FireflyFile([a for a in accounts.values() if a.entries or a.opening], transfers, errors)


def _common(rows: list[_Row]) -> dict:
    """What a booking takes from its rows, whichever side it is seen from."""
    r = rows[0].raw
    categories = {x.raw.get("category", "") for x in rows}
    notes = list(dict.fromkeys(x.raw.get("notes", "") for x in rows if x.raw.get("notes")))
    tags = dict.fromkeys(t for x in rows for t in _tags(x.raw.get("tags", "")))
    extra = {
        f"firefly_{k}": ", ".join(dict.fromkeys(x.raw[k] for x in rows if x.raw.get(k)))
        for k in ("budget", "bill")
    }
    return {
        "booking_date": rows[0].day,
        "purpose": (r.get("group_title") if len(rows) > 1 else "") or r["description"],
        "end_to_end_id": r.get("sepa_ct_id") or None,
        "mandate_id": r.get("sepa_db") or None,
        "creditor_id": r.get("sepa_ci") or None,
        "category_hint": (categories.pop() or None) if len(categories) == 1 else None,
        "tags": list(tags),
        "original": r if len(rows) == 1 else [x.raw for x in rows],
        "notes": "\n".join(notes),
        "extra": {k: v for k, v in extra.items() if v},
    }


def _reference(rows: list[_Row]) -> str:
    """Stable across exports. The creation time keeps two Firefly installations, which both
    count from 1, apart."""
    r = rows[0].raw
    return f"firefly:{r['journal_id']}:{r.get('created_at', '')}"


def _booking(rows: list[_Row]) -> Entry:
    first = rows[0]
    side = "destination" if first.source else "source"
    sign = -1 if first.source else 1
    parties = list(dict.fromkeys(x.raw[f"{side}_name"] for x in rows if x.raw[f"{side}_name"]))
    common = _common(rows)
    parts: list[EntryPart] = []
    if len(rows) > 1:
        parts = [
            EntryPart(
                amount=sign * x.amount,
                # One booking has one payee; a part paid to someone else says so.
                description=x.raw["description"]
                + (f" ({x.raw[f'{side}_name']})" if len(parties) > 1 else ""),
                category_hint=x.raw.get("category") or None,
                tags=_tags(x.raw.get("tags", "")),
                notes=x.raw.get("notes", ""),
            )
            for x in rows
        ]
        common.update(tags=[], notes="", category_hint=None)  # the parts carry them
    foreign = first.raw.get("foreign_amount")
    if foreign and len(rows) == 1:
        common["extra"]["firefly_foreign_amount"] = (
            f"{foreign.lstrip('-')} {first.raw.get('foreign_currency_code', '')}".strip()
        )
    return Entry(
        amount=sign * sum((x.amount for x in rows), Decimal(0)),
        currency=first.raw["currency_code"].upper()[:3] or "EUR",
        counterparty_name=parties[0] if parties else None,
        counterparty_iban=normalize_iban(first.raw.get(f"{side}_iban", "")),
        bank_reference=_reference(rows),
        parts=parts,
        **common,
    )


def _transfer(rows: list[_Row], accounts: dict[str, FireflyAccount]) -> FireflyTransfer:
    r = rows[0].raw
    source, destination = rows[0].source, rows[0].destination
    assert source is not None and destination is not None
    amount = sum((x.amount for x in rows), Decimal(0))
    currency = r["currency_code"].upper()[:3] or "EUR"
    into_amount, into_currency = amount, currency
    try:
        foreign = sum((_amount(x.raw.get("foreign_amount", "")) for x in rows), Decimal(0))
    except ValueError:
        foreign = Decimal(0)
    if foreign and r.get("foreign_currency_code"):
        into_amount, into_currency = foreign, r["foreign_currency_code"].upper()[:3]

    def side(value: Decimal, cur: str, other: str, suffix: str) -> Entry:
        return Entry(
            amount=value,
            currency=cur,
            counterparty_name=accounts[other].name,
            counterparty_iban=accounts[other].iban,
            bank_reference=_reference(rows) + suffix,
            **_common(rows),
        )

    return FireflyTransfer(
        source,
        destination,
        side(-amount, currency, destination, ""),
        side(into_amount, into_currency, source, ":in"),
    )
