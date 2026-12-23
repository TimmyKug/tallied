"""refund links; the text of a split transaction isn't limited to 300 characters

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-23 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("transactions", sa.Column("refund_of_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_transactions_refund_of_id_transactions"),
        "transactions",
        "transactions",
        ["refund_of_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_tx_refund_of", "transactions", ["refund_of_id"])
    op.create_index("ix_tx_group", "transactions", ["group_id"])
    op.alter_column("transaction_groups", "title", type_=sa.Text(), existing_nullable=True)


def downgrade() -> None:
    op.alter_column(
        "transaction_groups",
        "title",
        type_=sa.String(length=300),
        existing_nullable=True,
        postgresql_using="left(title, 300)",
    )
    op.drop_index("ix_tx_group", table_name="transactions")
    op.drop_index("ix_tx_refund_of", table_name="transactions")
    op.drop_constraint(
        op.f("fk_transactions_refund_of_id_transactions"), "transactions", type_="foreignkey"
    )
    op.drop_column("transactions", "refund_of_id")
