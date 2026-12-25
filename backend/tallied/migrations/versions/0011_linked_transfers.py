"""a transfer both accounts' statements list is two linked bookings, one per account

Transfers joined into one booking until now are separated again, from the bank data kept
for both. Balances stay the same; that is checked at the end.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-25 12:00:00
"""

from collections.abc import Sequence
from datetime import date
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The tables as they are at this version; the models move on.
_meta = sa.MetaData()
_tx = sa.Table(
    "transactions",
    _meta,
    sa.Column("id", sa.Integer, primary_key=True),
    *(sa.Column(c, sa.Integer) for c in ("user_id", "group_id", "source_id", "destination_id")),
    sa.Column("order", sa.Integer),
    # An enum in the database: compared and copied as text.
    sa.Column("type", sa.String),
    *(sa.Column(c, sa.Date) for c in ("date", "value_date")),
    sa.Column("amount", sa.Numeric(20, 4)),
    *(
        sa.Column(c, sa.String)
        for c in (
            "currency",
            "description",
            "notes",
            "external_id",
            "end_to_end_id",
            "mandate_id",
            "creditor_id",
            "counterparty_iban",
            "counterparty_name",
            "side",
        )
    ),
    *(sa.Column(c, sa.Boolean) for c in ("pending", "reviewed")),
    *(sa.Column(c, JSONB) for c in ("provenance", "extra")),
    sa.Column("linked_id", sa.Integer),
)
_group = sa.Table(
    "transaction_groups",
    _meta,
    sa.Column("id", sa.Integer, primary_key=True),
    *(sa.Column(c, sa.Integer) for c in ("user_id", "import_batch_id")),
    sa.Column("created_by", sa.String),
)
_raw = sa.Table(
    "raw_records",
    _meta,
    sa.Column("id", sa.Integer, primary_key=True),
    *(sa.Column(c, sa.Integer) for c in ("account_id", "batch_id", "transaction_id")),
    sa.Column("source", sa.String),
    sa.Column("payload", JSONB),
)

_BALANCES = sa.text(
    """
    SELECT account_id, sum(amount) FROM (
        SELECT destination_id AS account_id, amount FROM transactions
        WHERE side IS NULL OR side = 'destination'
        UNION ALL
        SELECT source_id, -amount FROM transactions WHERE side IS NULL OR side = 'source'
    ) AS moves GROUP BY account_id HAVING sum(amount) <> 0
    """
)


def _balances(db: sa.Connection) -> dict[int, Any]:
    return {account_id: total for account_id, total in db.execute(_BALANCES)}


def upgrade() -> None:
    op.add_column("transactions", sa.Column("side", sa.String(length=16), nullable=True))
    op.add_column("transactions", sa.Column("linked_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_transactions_linked_id_transactions"),
        "transactions",
        "transactions",
        ["linked_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_tx_linked", "transactions", ["linked_id"])

    db = op.get_bind()
    before = _balances(db)
    _separate(db)
    if _balances(db) != before:
        raise RuntimeError("separating transfers would change a balance; nothing was changed")


def _separate(db: sa.Connection) -> None:
    # Firefly keeps a transfer as one entry for both accounts: there is no second booking.
    listed = (
        sa.select(_raw.c.id)
        .where(_raw.c.transaction_id == _tx.c.id, _raw.c.source != "firefly")
        .correlate(_tx)
    )
    joined = db.execute(
        sa.select(_tx).where(
            sa.cast(_tx.c.type, sa.String) == "transfer",
            sa.exists(listed.where(_raw.c.account_id == _tx.c.source_id)),
            sa.exists(listed.where(_raw.c.account_id == _tx.c.destination_id)),
        )
    ).all()
    for tx in joined:
        raws = db.execute(
            sa.select(_raw).where(_raw.c.transaction_id == tx.id).order_by(_raw.c.id)
        ).all()
        own = {
            side: [r for r in raws if r.account_id == account_id and r.source != "firefly"]
            for side, account_id in (("source", tx.source_id), ("destination", tx.destination_id))
        }

        def fits(r: Any, tx: Any = tx) -> tuple:
            """The record the booking shows: its day, its text, else the one that came first."""
            text = (r.payload.get("purpose") or "").strip()[:1000]
            same_day = r.payload.get("booking_date") == tx.date.isoformat()
            return (not same_day, text != tx.description, r.id)

        def best(side: str, own: Any = own, fits: Any = fits) -> tuple:
            return min(fits(r) for r in own[side])

        home = min(own, key=best)
        away = "destination" if home == "source" else "source"
        booked = [r for r in own[away] if not r.payload.get("pending")]
        raw = (booked or own[away])[-1]
        p = raw.payload
        text = (p.get("purpose") or "").strip() or p.get("booking_text")
        text = text or p.get("counterparty_name") or tx.description
        extra = {"booking_text": p.get("booking_text"), **(p.get("extra") or {})}
        extra = {k: v for k, v in extra.items() if v}
        kept = dict(tx.extra or {})
        # The mark that a side came out of an opening balance goes with that side's booking.
        if kept.get("from_opening_balance") == away:
            extra["from_opening_balance"] = kept.pop("from_opening_balance")
        chosen = (tx.provenance or {}).get("accounts")
        e2e = p.get("end_to_end_id")
        iban = (p.get("counterparty_iban") or "").replace(" ", "").upper()
        group_id = db.scalar(
            sa.insert(_group)
            .values(
                user_id=tx.user_id,
                import_batch_id=raw.batch_id,
                created_by=f"import:{raw.source}",
            )
            .returning(_group.c.id)
        )
        # Copied in the database, for the columns not listed here (type, currency, amount).
        new_id = db.scalar(
            sa.insert(_tx)
            .values(
                user_id=tx.user_id,
                group_id=group_id,
                source_id=tx.source_id,
                destination_id=tx.destination_id,
                order=0,
                type=sa.select(_tx.c.type).where(_tx.c.id == tx.id).scalar_subquery(),
                date=date.fromisoformat(p["booking_date"]) if p.get("booking_date") else tx.date,
                value_date=date.fromisoformat(p["value_date"]) if p.get("value_date") else None,
                amount=tx.amount,
                currency=tx.currency,
                description=text[:1000],
                notes=p.get("notes") or "",
                external_id=(p.get("bank_reference") or "")[:200] or None,
                end_to_end_id=e2e[:64] if e2e and e2e != "NOTPROVIDED" else None,
                mandate_id=(p.get("mandate_id") or "")[:64] or None,
                creditor_id=(p.get("creditor_id") or "")[:64] or None,
                counterparty_iban=iban if 15 <= len(iban) <= 34 else None,
                counterparty_name=(p.get("counterparty_name") or "")[:300] or None,
                side=away,
                linked_id=tx.id,
                pending=tx.pending and not booked,
                reviewed=tx.reviewed,
                provenance={"accounts": chosen} if chosen else {},
                extra=extra,
            )
            .returning(_tx.c.id)
        )
        db.execute(
            sa.update(_tx).where(_tx.c.id == tx.id).values(side=home, linked_id=new_id, extra=kept)
        )
        account_id = tx.destination_id if away == "destination" else tx.source_id
        db.execute(
            sa.update(_raw)
            .where(_raw.c.transaction_id == tx.id, _raw.c.account_id == account_id)
            .values(transaction_id=new_id)
        )


def downgrade() -> None:
    db = op.get_bind()
    # One booking for both accounts again: the one that was there first.
    db.execute(
        sa.text(
            """
            UPDATE raw_records r SET transaction_id = t.linked_id FROM transactions t
            WHERE r.transaction_id = t.id AND t.linked_id < t.id
            """
        )
    )
    db.execute(
        sa.text(
            """
            DELETE FROM transaction_groups WHERE id IN
            (SELECT group_id FROM transactions WHERE linked_id < id)
            """
        )
    )
    op.drop_index("ix_tx_linked", table_name="transactions")
    op.drop_constraint(
        op.f("fk_transactions_linked_id_transactions"), "transactions", type_="foreignkey"
    )
    op.drop_column("transactions", "linked_id")
    op.drop_column("transactions", "side")
