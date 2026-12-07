"""Payee memory: remember the category the owner chose for a counterparty."""

from sqlalchemy.orm import Session

from tallied.db.models import OWN_ACCOUNT_TYPES, Transaction


def counterparty_of(tx: Transaction):
    for acct in (tx.source, tx.destination):
        if acct.type not in OWN_ACCOUNT_TYPES:
            return acct
    return None


def remember_category(db: Session, tx: Transaction) -> None:
    cp = counterparty_of(tx)
    if cp is not None and tx.category_id:
        cp.default_category_id = tx.category_id


def apply_memory(tx: Transaction) -> bool:
    """Set the remembered category if nothing else categorised the transaction."""
    if tx.category_id or (tx.provenance or {}).get("category_id", {}).get("locked"):
        return False
    cp = counterparty_of(tx)
    if cp is None or not cp.default_category_id:
        return False
    tx.category_id = cp.default_category_id
    prov = dict(tx.provenance or {})
    prov["category_id"] = {"by": "memory", "locked": False}
    tx.provenance = prov
    return True
