"""MT940 (SWIFT) statements, as exported by many German banks and returned by FinTS HKKAZ."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

import mt940

from tallied.importers.base import Entry, ImportErrorMessage, Statement


def _clean(v: Any) -> str | None:
    if v is None:
        return None
    s = " ".join(str(v).split())
    return s or None


# Some parsers (python-fints' HKKAZ path, old mt940 defaults) glue the ?31 account onto ?32.
_GLUED_IBAN = re.compile(r"^([A-Z]{2}\d{2}[A-Z0-9]{11,30}?)(?=[A-Z][a-z]|\s|$)")


def _split_name_iban(name: str | None, iban: str | None) -> tuple[str | None, str | None]:
    if name and not iban:
        m = _GLUED_IBAN.match(name)
        if m:
            return _clean(name[m.end() :]), m.group(1)
    return name, iban


_LINES = re.compile(r"^:61:.*?(?=^:(?!86:|NS:)\w+:|^-|\Z)", re.M | re.S)


def entries_from_transactions(txs, text: str = "") -> list[Entry]:
    """Convert parsed ``mt940`` transactions (from a file or FinTS HKKAZ) into entries.
    ``text`` is what they were parsed from, to keep each one's own lines."""
    lines = [m.group().replace("\r", "").strip() for m in _LINES.finditer(text)]
    entries: list[Entry] = []
    for i, t in enumerate(txs):
        d = t.data
        amount = d.get("amount")
        if amount is None:
            continue
        booking: date = d.get("entry_date") or d.get("date")
        purpose = _clean(d.get("purpose")) or _clean(d.get("transaction_details")) or ""
        mandate = _clean(d.get("additional_position_reference"))
        name, iban = _split_name_iban(
            _clean(d.get("applicant_name")),
            _clean(d.get("applicant_iban") or d.get("gvc_applicant_iban")),
        )
        entries.append(
            Entry(
                booking_date=booking,
                value_date=d.get("date"),
                amount=Decimal(amount.amount),
                currency=amount.currency or "EUR",
                counterparty_name=name,
                counterparty_iban=iban,
                counterparty_bic=_clean(d.get("applicant_bin") or d.get("gvc_applicant_bin")),
                purpose=purpose,
                booking_text=_clean(d.get("posting_text")),
                end_to_end_id=_clean(d.get("end_to_end_reference")),
                mandate_id=mandate,
                creditor_id=_clean(d.get("applicant_creditor_id")),
                bank_reference=_clean(d.get("bank_reference")),
                extra={
                    "transaction_code": _clean(d.get("transaction_code")),
                    "purpose_code": _clean(d.get("purpose_code")),
                },
                original={"mt940": lines[i]}
                if len(lines) == len(txs)
                else {k: v for k, v in d.items() if v is not None},
            )
        )
    return entries


def parse_mt940(data: bytes | str) -> Statement:
    text = data.decode("latin-1") if isinstance(data, bytes) else data
    if ":20:" not in text and ":61:" not in text:
        raise ImportErrorMessage("this doesn't look like an MT940 file")
    txs = mt940.models.Transactions(
        processors={
            "post_transaction_details": [mt940.processors.transaction_details_post_processor]
        }
    )
    txs.parse(text)
    entries = entries_from_transactions(txs, text)
    acct = _clean(txs.data.get("account_identification"))
    iban = acct if acct and acct[:2].isalpha() and len(acct) > 15 else None
    closing = txs.data.get("final_closing_balance")
    return Statement(
        entries=entries,
        account_iban=iban,
        account_number=None if iban else acct,
        closing_balance=Decimal(closing.amount.amount) if closing is not None else None,
        closing_date=closing.date if closing is not None else None,
    )
