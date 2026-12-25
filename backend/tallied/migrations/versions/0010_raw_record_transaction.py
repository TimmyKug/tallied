"""index raw records by transaction, to show where a transaction came from

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-25 10:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(op.f("ix_raw_records_transaction_id"), "raw_records", ["transaction_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_raw_records_transaction_id"), table_name="raw_records")
