"""accounts and bookings that were imported with "no currency" (XXX) get a real one

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-26 09:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE users SET currency = 'EUR' WHERE currency = 'XXX'")
    # The currency most of the account's own bookings are in, else the user's main one.
    op.execute(
        """
        UPDATE accounts a SET currency = coalesce(
            (
                SELECT t.currency FROM transactions t
                WHERE t.currency <> 'XXX' AND (
                    (t.source_id = a.id AND coalesce(t.side, 'source') = 'source')
                    OR (t.destination_id = a.id
                        AND coalesce(t.side, 'destination') = 'destination')
                )
                GROUP BY t.currency ORDER BY count(*) DESC, t.currency LIMIT 1
            ),
            (SELECT u.currency FROM users u WHERE u.id = a.user_id)
        )
        WHERE a.currency = 'XXX'
        """
    )
    # A booking without a currency is in that of the account it belongs to.
    op.execute(
        """
        UPDATE transactions t SET currency = a.currency
        FROM accounts s, accounts d, accounts a
        WHERE t.currency = 'XXX' AND s.id = t.source_id AND d.id = t.destination_id
            AND a.id = CASE
                WHEN t.side = 'destination' OR s.type NOT IN ('asset', 'liability', 'cash')
                THEN d.id ELSE s.id END
        """
    )


def downgrade() -> None:
    pass
