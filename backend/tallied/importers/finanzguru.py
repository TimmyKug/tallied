"""Finanzguru exports (Excel or CSV): every account you linked in Finanzguru, in one file.

The file has one row per booking with the account it belongs to ("Account number" /
"Referenzkonto"), so it is split into one statement per account; the user picks the Tallied
account for each. Finanzguru's own analysis carries over: its category (main / sub) as an
unlocked category suggestion, tags and the note as Tallied tags and note, contract and
transfer flag as raw data. Re-importing a file adds tags and notes to bookings already there.

Finanzguru sometimes puts its own IDs instead of IBANs in the account and counterparty
columns (e.g. for card or PayPal accounts); those are not treated as IBANs.

Split bookings: a booking split in Finanzguru appears as the original row plus parts that
point to it ("Parent booking ID"). The original is what the bank booked, so it becomes the
transaction and the parts divide it (category, tags and note each). Parts that don't add up
to it are left out. If the file has only the parts, the original is their sum.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from tallied.domain.ledger import normalize_iban
from tallied.importers.base import Entry, EntryPart, ImportErrorMessage
from tallied.importers.csv_import import decode, named_cells

# Field → header names (lower case). English as exported by the app; German best effort.
COLUMNS: dict[str, tuple[str, ...]] = {
    "date": ("booking date", "buchungstag", "buchungsdatum"),
    "account": ("account number", "referenzkonto"),
    "account_name": ("account name", "name referenzkonto"),
    "amount": ("amount", "betrag"),
    "balance": ("balance", "kontostand", "saldo"),
    "currency": ("currency", "waehrung", "währung"),
    "counterparty": ("counterparty", "beguenstigter/auftraggeber", "begünstigter/auftraggeber"),
    "iban": (
        "counterparty iban",
        "iban beguenstigter/auftraggeber",
        "iban begünstigter/auftraggeber",
    ),
    "purpose": ("purpose", "verwendungszweck"),
    "eref": ("e-ref", "eref"),
    "mandate": ("mandate reference", "mandatsreferenz"),
    "creditor": ("creditor id", "glaeubiger-id", "gläubiger-id", "gläubiger id"),
    "main_category": ("analysis main category", "analyse-hauptkategorie"),
    "sub_category": ("analysis sub category", "analyse-unterkategorie"),
    "contract": ("analysis contract", "analyse-vertrag"),
    "transfer": ("analysis transfer", "analyse-umbuchung"),
    "booking_type": ("analysis booking type", "analyse-umsatzart"),
    "booking_id": ("booking id", "buchungs-id", "buchungsid"),
    "parent_id": ("parent booking id", "eltern-buchungs-id", "übergeordnete buchungs-id"),
    "tags": ("tags",),
    "note": ("note", "notiz"),
}
REQUIRED = ("date", "account", "amount", "main_category")
_TRUE = {"true", "ja", "yes", "1", "wahr", "x"}
_DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%d.%m.%Y", "%d.%m.%y")
_SLASH = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})")


@dataclass
class FinanzguruAccount:
    key: str  # the "Account number" value: an IBAN or a Finanzguru ID
    name: str
    iban: str | None
    entries: list[Entry] = field(default_factory=list)
    # (date, amount, balance after the booking), in file order, for rows with a balance.
    points: list[tuple[date, Decimal, Decimal]] = field(default_factory=list)

    def balance_range(self) -> tuple[Decimal, Decimal, date] | None:
        """(balance before the first booking, balance after the last, date of the last),
        from Finanzguru's running balance. The export is newest first; within a day the
        file order is kept."""
        if not self.points:
            return None
        newest_first = self.points[0][0] >= self.points[-1][0]
        chrono = list(reversed(self.points)) if newest_first else list(self.points)
        chrono.sort(key=lambda p: p[0])  # stable: keeps the order within a day
        first, last = chrono[0], chrono[-1]
        return first[2] - first[1], last[2], last[0]


@dataclass
class FinanzguruFile:
    accounts: list[FinanzguruAccount]
    errors: list[str]
    split_parts_skipped: int = 0  # parts that don't add up to their original

    @property
    def split_bookings(self) -> int:
        return sum(1 for e in self.entries if e.parts)

    @property
    def entries(self) -> list[Entry]:
        return [e for a in self.accounts for e in a.entries]


def _norm(h: str) -> str:
    return re.sub(r"\s+", " ", h.strip().strip('"').strip("﻿").lower())


def _rows(data: bytes) -> list[list[str]]:
    text, _enc = decode(data)
    first = text.split("\n", 1)[0]
    delimiter = max((";", ",", "\t"), key=first.count)
    return [
        r for r in csv.reader(io.StringIO(text), delimiter=delimiter) if any(c.strip() for c in r)
    ]


def _columns(header: list[str]) -> dict[str, int]:
    names = [_norm(h) for h in header]
    cols: dict[str, int] = {}
    for fld, hints in COLUMNS.items():
        for i, n in enumerate(names):
            if n in hints and i not in cols.values():
                cols[fld] = i
                break
    return cols


def is_finanzguru(data: bytes) -> bool:
    try:
        rows = _rows(data[:65536])
    except ImportErrorMessage:
        return False
    return bool(rows) and all(f in _columns(rows[0]) for f in REQUIRED)


def _month_first(values: list[str]) -> bool:
    """Slash dates: the English app exports 12/6/26 (month first). Day first only if some
    date can't be month first (e.g. 25/12/26)."""
    for v in values:
        m = _SLASH.fullmatch(v.strip())
        if m and int(m.group(1)) > 12:
            return False
    return True


def _date(raw: str, month_first: bool = True) -> date:
    raw = raw.strip()
    try:  # 2026-12-02, or a timestamp like 2026-12-02 10:15:36.428000 (Excel cells)
        return datetime.fromisoformat(raw).date()
    except ValueError:
        pass
    raw = raw.split()[0] if raw else raw  # "12/2/26 10:15" → the date part
    m = _SLASH.fullmatch(raw)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        month, day = (a, b) if month_first else (b, a)
        try:
            return date(y + 2000 if y < 100 else y, month, day)
        except ValueError as e:
            raise ValueError(f"unreadable date {raw!r}") from e
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unreadable date {raw!r}")


def _amount(raw: str) -> Decimal:
    s = raw.strip().replace("€", "").replace(" ", "").replace(" ", "")
    if "," in s and ("." not in s or s.rfind(",") > s.rfind(".")):
        s = s.replace(".", "").replace(",", ".")  # 1.234,56
    else:
        s = s.replace(",", "")  # 1,234.56
    try:
        return Decimal(s)
    except InvalidOperation as e:
        raise ValueError(f"unreadable amount {raw!r}") from e


def parse_finanzguru(data: bytes) -> FinanzguruFile:
    rows = _rows(data)
    if not rows:
        raise ImportErrorMessage("the file is empty")
    cols = _columns(rows[0])
    missing = [f for f in REQUIRED if f not in cols]
    if missing:
        raise ImportErrorMessage(f"not a Finanzguru export (missing {', '.join(missing)})")

    def get(r: list[str], fld: str) -> str:
        i = cols.get(fld)
        return r[i].strip() if i is not None and i < len(r) else ""

    body = rows[1:]
    month_first = _month_first([get(r, "date") for r in body])
    ids = {get(r, "booking_id") for r in body} - {""}
    accounts: dict[str, FinanzguruAccount] = {}
    errors: list[str] = []

    def tags_of(r: list[str]) -> list[str]:
        return [t.strip() for t in re.split(r"[,;]", get(r, "tags")) if t.strip()]

    def category_of(r: list[str]) -> str | None:
        main, sub = get(r, "main_category"), get(r, "sub_category")
        return (f"{main} / {sub}" if sub else main) or None

    # Parts by the booking they divide, whether or not that booking is in the file.
    children: dict[str, list[list[str]]] = {}
    for r in body:
        parent = get(r, "parent_id")
        if parent and parent != get(r, "booking_id"):
            children.setdefault(parent, []).append(r)

    def parts_of(booking_id: str, total: Decimal | None) -> list[EntryPart]:
        """The booking's parts; empty unless they are a real split of `total` (if known)."""
        rows = children.get(booking_id, []) if booking_id else []
        try:
            parts = [
                EntryPart(
                    amount=_amount(get(r, "amount")),
                    description=get(r, "purpose"),
                    category_hint=category_of(r),
                    tags=tags_of(r),
                    notes=get(r, "note"),
                )
                for r in rows
            ]
        except ValueError:
            return []
        same_sign = all(p.amount > 0 for p in parts) or all(p.amount < 0 for p in parts)
        given = sum((p.amount for p in parts), Decimal(0))
        if len(parts) < 2 or not same_sign or (total is not None and given != total):
            return []
        return parts

    skipped = 0
    rebuilt: set[str] = set()
    for n, r in enumerate(body, start=2):
        parent = get(r, "parent_id")
        if parent in rebuilt:
            continue
        if parent and parent in ids and parent != get(r, "booking_id"):
            continue
        booking_id = get(r, "booking_id")
        whole: list[EntryPart] = []
        if parent and parent not in ids:
            # Only the parts are in the file: together they are the bank's booking.
            whole = parts_of(parent, None)
            if whole:
                rebuilt.add(parent)
                booking_id = parent
        key = get(r, "account")
        if not key:
            errors.append(f"row {n}: no account")
            continue
        try:
            booked = _date(get(r, "date"), month_first)
            amount = (
                sum((p.amount for p in whole), Decimal(0)) if whole else _amount(get(r, "amount"))
            )
        except ValueError as e:
            errors.append(f"row {n}: {e}")
            continue
        parts = whole or parts_of(booking_id, amount)
        if not parts:
            skipped += len(children.get(booking_id, [])) if booking_id else 0
        entry = Entry(
            booking_date=booked,
            amount=amount,
            currency=(get(r, "currency") or "EUR").upper()[:3],
            counterparty_name=get(r, "counterparty") or None,
            counterparty_iban=normalize_iban(get(r, "iban")),
            purpose=get(r, "purpose"),
            booking_text=get(r, "booking_type") or None,
            end_to_end_id=get(r, "eref") or None,
            mandate_id=get(r, "mandate") or None,
            creditor_id=get(r, "creditor") or None,
            bank_reference=f"finanzguru:{booking_id}" if booking_id else None,
            category_hint=category_of(r),
            # A rebuilt booking has none of its own: the tags and notes are the parts'.
            tags=[] if whole else tags_of(r),
            notes="" if whole else get(r, "note"),
            parts=parts,
            extra={
                k: v
                for k, v in {
                    "finanzguru_contract": get(r, "contract"),
                    "finanzguru_transfer": get(r, "transfer").lower() in _TRUE,
                }.items()
                if v
            },
        )
        mine = children.get(booking_id, []) if parts else []
        mine = mine if whole else [r, *mine]
        original = [named_cells(rows[0], x) for x in mine]
        entry.original = original[0] if len(original) == 1 else original
        acct = accounts.get(key)
        if acct is None:
            acct = accounts[key] = FinanzguruAccount(
                key=key, name=get(r, "account_name") or key, iban=normalize_iban(key)
            )
        acct.entries.append(entry)
        try:
            bal = get(r, "balance")
            if bal:
                acct.points.append((booked, amount, _amount(bal)))
        except ValueError:
            pass  # the balance is only a check; the booking itself is fine
    return FinanzguruFile(list(accounts.values()), errors, skipped)
