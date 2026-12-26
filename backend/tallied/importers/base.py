"""Common model every importer produces: statements with entries.

Amounts are signed from the perspective of *your* account: negative = money out.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any


def json_safe(value: Any) -> Any:
    """Original data as PostgreSQL's JSON can hold it: no dates or decimals, no NUL."""
    return json.loads(json.dumps(value, default=str).replace("\\u0000", ""))


@dataclass
class EntryPart:
    """One part of a booking the source had already split. Amount signed like the entry's."""

    amount: Decimal
    description: str = ""
    category_hint: str | None = None
    tags: list[str] = field(default_factory=list)
    notes: str = ""


@dataclass
class Entry:
    booking_date: date
    amount: Decimal
    currency: str = "EUR"
    value_date: date | None = None
    counterparty_name: str | None = None
    counterparty_iban: str | None = None
    counterparty_bic: str | None = None
    purpose: str = ""
    booking_text: str | None = None
    end_to_end_id: str | None = None
    mandate_id: str | None = None
    creditor_id: str | None = None
    bank_reference: str | None = None
    pending: bool = False
    category_hint: str | None = None
    # Your own account on the other side, when the importer knows it without an IBAN
    # (e.g. Finanzguru transfers between two accounts in the same file).
    transfer_account_id: int | None = None
    # Not a transfer even though the counterparty IBAN is an own account: that account's
    # statement is in the same import and has no matching booking (Finanzguru exports).
    transfer_blocked: bool = False
    # The other own account already has this transfer from its bank sync: link to it if it is
    # known as one, but never book it there a second time (Firefly III exports).
    transfer_covered: bool = False
    # Tags and a note the source already has (e.g. Finanzguru). Not part of the fingerprint:
    # re-importing the same file finds the booking and adds them to it.
    tags: list[str] = field(default_factory=list)
    notes: str = ""
    # How the source divided this booking (they add up to `amount`). Not part of the
    # fingerprint either: the booking is the same one, split or not.
    parts: list[EntryPart] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)
    # What the source sent for this booking, untouched (camt XML, MT940 lines, the API's
    # answer, the file's row), to look things up in. Not part of the fingerprint.
    original: Any = None

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["original"] = json_safe(self.original)
        for k, v in d.items():
            if isinstance(v, Decimal | date):
                d[k] = str(v) if isinstance(v, Decimal) else v.isoformat()
        d["parts"] = [{**p, "amount": str(p["amount"])} for p in d["parts"]]
        return d

    def fingerprint(self) -> str:
        """Stable identity of a booking, used to recognise it in overlapping imports."""
        purpose = re.sub(r"\s+", " ", (self.purpose or "").lower()).strip()[:140]
        parts = [
            self.booking_date.isoformat(),
            f"{Decimal(self.amount):.2f}",
            (self.counterparty_iban or "").replace(" ", "").upper(),
            purpose,
            self.end_to_end_id if self.end_to_end_id not in (None, "", "NOTPROVIDED") else "",
        ]
        # A pending booking and its later booked version are different records: the booked
        # one must get through deduplication so it can replace the pending one.
        if self.pending:
            parts.append("pending")
        return "|".join(parts)


@dataclass
class Statement:
    entries: list[Entry]
    account_iban: str | None = None
    account_number: str | None = None
    currency: str | None = None
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None
    closing_date: date | None = None


def content_hashes(account_key: str, entries: list[Entry]) -> list[str]:
    """Hash per entry; identical bookings within one statement get an occurrence counter,
    so two equal coffees on the same day stay two transactions, and re-importing the same
    statement produces the same hashes again."""
    seen: dict[str, int] = {}
    out = []
    for e in entries:
        fp = e.fingerprint()
        n = seen.get(fp, 0)
        seen[fp] = n + 1
        out.append(hashlib.sha256(json.dumps([account_key, fp, n]).encode()).hexdigest())
    return out


class ImportErrorMessage(ValueError):
    """A problem with the file the user should see."""


MAX_UNZIPPED = 200 * 1024 * 1024


def open_zip(data: bytes):
    """Open an uploaded ZIP after checking it can't unpack to more than MAX_UNZIPPED.

    zipfile never returns more than a member's declared size, so checking the declared
    sizes is enough to defuse zip bombs.
    """
    import io
    import zipfile

    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ImportErrorMessage("this ZIP file is damaged") from e
    if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
        z.close()
        raise ImportErrorMessage("this ZIP file unpacks to more than 200 MB")
    return z
