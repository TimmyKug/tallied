"""Splitwise's group export (Export as spreadsheet): a CSV with a column per person.

A person's cell is what they get back (+) or owe (-) because of the row: what they paid less
their share. Who paid follows from it only when a single person gets something back.
"""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from tallied.importers.base import ImportErrorMessage
from tallied.importers.csv_import import decode, named_cells
from tallied.importers.shared import (
    EXPENSE,
    SETTLEMENT,
    SharedEntry,
    SharedFile,
    by_currency,
)

_HEADERS = (
    ["date", "description", "category", "cost", "currency"],
    ["datum", "beschreibung", "kategorie", "kosten", "währung"],
)
_PAYMENT = {"payment", "zahlung"}


def _rows(data: bytes) -> list[list[str]]:
    text, _enc = decode(data)
    return [
        [c.strip() for c in r]
        for r in csv.reader(io.StringIO(text, newline=""))
        if any(c.strip() for c in r)
    ]


def is_splitwise(data: bytes) -> bool:
    try:
        text, _enc = decode(data.lstrip().split(b"\n", 1)[0])
    except ImportErrorMessage:
        return False
    header = [h.strip().lower() for h in next(csv.reader([text.strip()]), [])]
    return header[:5] in _HEADERS and len(header) >= 7  # a group has at least two people


def _title(filename: str | None) -> str:
    """ "rome-trip_2026-05-01_export.csv" → "rome trip"."""
    stem = re.sub(r"\.\w+$", "", filename or "")
    stem = re.sub(r"[_\s-]*(\d{4}-\d{2}-\d{2}.*|export.*)$", "", stem)
    return re.sub(r"[_\s-]+", " ", stem).strip()[:150] or "Splitwise"


def _number(raw: str) -> Decimal:
    try:
        value = Decimal(raw or "0")
    except InvalidOperation as e:
        raise ValueError(f"unreadable amount {raw!r}") from e
    if not value.is_finite():
        raise ValueError(f"unreadable amount {raw!r}")
    return value


def parse_splitwise(data: bytes, filename: str | None = None) -> SharedFile:
    rows = _rows(data)
    if not rows or [h.lower() for h in rows[0][:5]] not in _HEADERS:
        raise ImportErrorMessage("not a Splitwise export")
    people = rows[0][5:]
    while people and not people[-1]:
        people.pop()
    if len(set(people)) < len(people) or "" in people:
        raise ImportErrorMessage("two people in this group have the same name")
    entries: list[SharedEntry] = []
    errors: list[str] = []
    for n, r in enumerate(rows[1:], start=2):
        if len(r) < 5 or not r[3]:
            continue  # the "Total balance" row
        try:
            day = date.fromisoformat(r[0][:10])
            cost = abs(_number(r[3]))
            cells = [_number(c) for c in r[5 : 5 + len(people)]]
        except ValueError as e:
            errors.append(f"row {n}: {e}")
            continue
        net = {p: v for p, v in zip(people, cells, strict=False) if v}
        if not net:
            continue
        creditors = [p for p, v in net.items() if v > 0]
        paid = {creditors[0]: cost} if len(creditors) == 1 else None
        payment = r[2].lower() in _PAYMENT and sorted(net.values()) == [-cost, cost]
        entries.append(
            SharedEntry(
                ref=json.dumps([r[0], r[1], r[3], r[4], *map(str, cells)]),
                day=day,
                title=r[1],
                currency=r[4].upper()[:3] or "EUR",
                cost=cost,
                net=net,
                paid=paid,
                kind=SETTLEMENT if payment else EXPENSE,
                category="" if payment else r[2],
                original=named_cells(rows[0], r),
            )
        )
    title = _title(filename)
    # The file doesn't name the group; its members tell it apart.
    key = "|".join(sorted(people))
    return SharedFile("splitwise", title, people, by_currency(key, title, entries), errors)
