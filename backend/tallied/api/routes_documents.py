"""Documents for a transaction, from Paperless-ngx (if configured).

Only the account owner's own session (or an admin token) may search: Paperless may hold far
more than money matters, and scoped API tokens (assistants) must not reach it through here.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from tallied.api.deps import Caller, require_session_or_admin
from tallied.db import get_db
from tallied.db.models import Transaction, TransactionType
from tallied.integrations import paperless

router = APIRouter(prefix="/api", tags=["documents"])


@router.get("/transactions/{split_id}/documents")
def transaction_documents(
    split_id: int,
    q: str | None = None,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    """Paperless documents that probably belong to this transaction (`q` overrides the search)."""
    if not paperless.enabled():
        raise HTTPException(404, "Paperless is not configured")
    tx = db.get(Transaction, split_id)
    if not tx or tx.user_id != caller.user.id:
        raise HTTPException(404, "transaction not found")
    payee = tx.source if tx.type == TransactionType.DEPOSIT else tx.destination
    query = (q or "").strip()[:200] or paperless.query_for(payee.name)
    try:
        docs = paperless.search(query, tx.date)
    except paperless.PaperlessError as e:
        raise HTTPException(502, str(e)) from e
    return {"query": query, "documents": docs}
