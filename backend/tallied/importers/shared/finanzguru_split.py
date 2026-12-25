"""Finanzguru Split: the personal data download (JSON, "DSGVO-Self-Service").

The app has no other export. The file has who paid and each share, but only of entries added
from the user's own devices: what the others added is missing, so a group that doesn't end at
zero is probably incomplete. The other members are just IDs, so bookings name the group.

Shares are rounded to cents one by one and may miss the amount by a few. What the others owe is
taken as it is, and the payer bears the difference, so that a group always adds up to zero.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from tallied.importers.base import ImportErrorMessage
from tallied.importers.shared import (
    EXPENSE,
    INCOME,
    SETTLEMENT,
    SharedEntry,
    SharedFile,
    SharedGroup,
    by_currency,
)

_CENT = Decimal("0.01")
_LISTS = ("transactions", "groups", "memberships")
ME = "me"  # member IDs differ per group


def is_finanzguru_split(data: bytes) -> bool:
    if not data.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"{"):
        return False
    try:
        d = json.loads(data)
    except ValueError:
        return False
    return all(isinstance(d.get(k), list) for k in _LISTS)


def _amount(value: Any) -> Decimal:
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError(f"unreadable amount {value!r}")
    return amount.quantize(_CENT)


def _entry(t: dict[str, Any], own: set[str]) -> SharedEntry:
    def name(member: str) -> str:
        return ME if member in own else member

    total = _amount(t["amountInGroupCurrency"]["amount"])
    cost, payer = abs(total), name(t["doneByMemberId"])
    if t.get("settlementId"):
        kind = SETTLEMENT
    else:
        kind = INCOME if total > 0 else EXPENSE
    shares: dict[str, Decimal] = {}
    for s in t["splits"]:
        who = name(s["memberId"])
        shares[who] = shares.get(who, Decimal(0)) + abs(_amount(s["amount"]))
    if abs(sum(shares.values(), Decimal(0)) - cost) > _CENT * max(len(shares), 1):
        raise ValueError("the shares don't add up to the amount")
    sign = -1 if kind == INCOME else 1
    net = {p: -sign * v for p, v in shares.items() if p != payer and v}
    net[payer] = sign * min(-sign * sum(net.values(), Decimal(0)), cost)
    content = [t["date"], str(total), t.get("description"), sorted(map(str, net.items()))]
    return SharedEntry(
        # The download has no time of the last change.
        ref=f"{t['id']}:{hashlib.sha256(json.dumps(content).encode()).hexdigest()[:16]}",
        day=date.fromisoformat(t["date"][:10]),
        title=(t.get("description") or ("Settled up" if kind == SETTLEMENT else "")).strip(),
        currency=t["amountInGroupCurrency"]["currency"].upper()[:3],
        cost=cost,
        net={p: v for p, v in net.items() if v},
        paid={payer: cost},
        kind=kind,
    )


def parse_finanzguru_split(data: bytes) -> SharedFile:
    try:
        d = json.loads(data)
        own = {m["id"] for m in d["memberships"]}
        names = {g["id"]: (g.get("name") or "").strip() for g in d["groups"]}
        rows = d["transactions"]
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise ImportErrorMessage("not a Finanzguru Split download") from e
    entries: dict[str, list[SharedEntry]] = {}
    errors: list[str] = []
    for n, t in enumerate(rows, start=1):
        try:
            entries.setdefault(t["groupId"], []).append(_entry(t, own))
        except (KeyError, TypeError, ValueError, AttributeError, InvalidOperation) as e:
            what = t.get("description") if isinstance(t, dict) else None
            errors.append(f"entry {n} ({what or 'no description'}): could not be read ({e})")
    groups: list[SharedGroup] = []
    for gid, es in entries.items():
        for g in by_currency(gid, names.get(gid) or "Finanzguru Split", es):
            g.anonymous = True
            groups.append(g)
    return SharedFile("finanzgurusplit", "Finanzguru Split", [ME], groups, errors, complete=False)
