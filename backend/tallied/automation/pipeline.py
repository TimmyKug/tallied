"""What happens to every new transaction: rules → payee memory → classifier → known
merchants → events."""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from tallied.automation.memory import apply_memory
from tallied.automation.rules import run_rules
from tallied.db.models import Rule, Transaction


def active_rules(db: Session, user_id: int) -> list[Rule]:
    return list(
        db.scalars(
            select(Rule)
            .where(Rule.user_id == user_id, Rule.active.is_(True))
            .order_by(Rule.group, Rule.order, Rule.id)
        )
    )


def process_new(
    db: Session, user_id: int, transactions: Iterable[Transaction], *, notify: bool = True
) -> None:
    txs = list(transactions)
    if not txs:
        return
    rules = active_rules(db, user_id)
    for tx in txs:
        run_rules(db, rules, tx)
        apply_memory(tx)
    try:
        from tallied.automation.classifier import suggest_categories

        suggest_categories(db, user_id, [tx for tx in txs if tx.category_id is None])
    except ImportError:  # pragma: no cover - classifier is optional
        pass
    from tallied.automation.known import apply_known

    apply_known(db, user_id, txs)
    db.flush()
    if notify:
        from tallied.notify.events import double_charges, transactions_imported

        transactions_imported(db, user_id, txs)
        double_charges(db, user_id, txs)
