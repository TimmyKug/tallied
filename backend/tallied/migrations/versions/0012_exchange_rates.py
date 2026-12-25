"""exchange rates, a currency per savings goal, subscriptions in that of their payments

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-25 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "exchange_rates",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("rates", JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("day", name=op.f("pk_exchange_rates")),
    )
    op.add_column("piggy_banks", sa.Column("currency", sa.String(length=3), nullable=True))
    op.execute("UPDATE piggy_banks p SET currency = u.currency FROM users u WHERE u.id = p.user_id")
    op.alter_column("piggy_banks", "currency", nullable=False)
    # Detected ones were always said to be in euros.
    op.execute(
        """
        UPDATE subscriptions s SET currency = t.currency
        FROM (
            SELECT DISTINCT ON (subscription_id) subscription_id, currency FROM transactions
            WHERE subscription_id IS NOT NULL ORDER BY subscription_id, date DESC, id DESC
        ) t
        WHERE t.subscription_id = s.id AND s.currency <> t.currency
        """
    )


def downgrade() -> None:
    op.drop_column("piggy_banks", "currency")
    op.drop_table("exchange_rates")
