"""Paperless-ngx: find the documents (invoice, receipt, contract) behind a transaction.

Read-only: Tallied only searches. The search uses the payee's name and a date window
around the booking (invoices usually come before the payment, receipts on the day).
Results are sorted by how close the document date is to the booking date.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

import httpx

from tallied.config import get_settings

#: Invoices arrive up to this many days before the payment ...
BEFORE_DAYS = 60
#: ... and receipts or confirmations a few days after.
AFTER_DAYS = 10

_LEGAL = {
    "gmbh", "ag", "kg", "se", "co", "ohg", "ug", "mbh", "eg", "ev", "e.v.", "gbr", "ltd",
    "inc", "llc", "bv", "sa", "sarl", "srl", "und", "and", "the", "der", "die", "das",
}  # fmt: skip
_WORD = re.compile(r"[^\W\d_][\w&'.-]{2,}", re.UNICODE)


class PaperlessError(RuntimeError):
    pass


def enabled() -> bool:
    s = get_settings()
    return bool(s.paperless_url and s.paperless_token)


def query_for(payee: str) -> str:
    """The distinctive words of a payee name ("REWE Markt GmbH" -> "REWE Markt")."""
    words = [w.strip(".-'") for w in _WORD.findall(payee)]
    words = [w for w in words if w.lower() not in _LEGAL and len(w) >= 3]
    return " ".join(words[:2])


def _get(path: str, params: dict[str, Any]) -> dict[str, Any]:
    s = get_settings()
    assert s.paperless_url and s.paperless_token
    try:
        r = httpx.get(
            s.paperless_url.rstrip("/") + path,
            params=params,
            headers={"Authorization": f"Token {s.paperless_token}", "Accept": "application/json"},
            timeout=10,
        )
    except httpx.HTTPError as e:
        raise PaperlessError(f"Paperless is not reachable ({type(e).__name__})") from e
    if r.status_code in (401, 403):
        raise PaperlessError("Paperless refused the token")
    if r.status_code >= 400:
        raise PaperlessError(f"Paperless answered {r.status_code}")
    return r.json()


def search(query: str, around: date, limit: int = 6) -> list[dict[str, Any]]:
    s = get_settings()
    if not query.strip():
        return []
    data = _get(
        "/api/documents/",
        {
            "query": query,
            "created__date__gte": (around - timedelta(days=BEFORE_DAYS)).isoformat(),
            "created__date__lte": (around + timedelta(days=AFTER_DAYS)).isoformat(),
            "page_size": 25,
            "truncate_content": "true",
        },
    )
    public = (s.paperless_public_url or s.paperless_url or "").rstrip("/")
    docs = []
    for d in data.get("results", []):
        created = str(d.get("created_date") or d.get("created") or "")[:10]
        try:
            distance = abs((date.fromisoformat(created) - around).days)
        except ValueError:
            distance = 9999
        docs.append(
            {
                "id": d["id"],
                "title": d.get("title") or f"Document {d['id']}",
                "created": created or None,
                "url": f"{public}/documents/{d['id']}/details",
                "_distance": distance,
            }
        )
    docs.sort(key=lambda x: x["_distance"])
    for d in docs:
        del d["_distance"]
    return docs[:limit]
