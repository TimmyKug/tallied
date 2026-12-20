"""open banking connections (Enable Banking)

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-19 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _json() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "open_banking_connections",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("aspsp_name", sa.String(length=200), nullable=False),
        sa.Column("aspsp_country", sa.String(length=2), nullable=False),
        sa.Column("psu_type", sa.String(length=16), nullable=False),
        sa.Column("session_state", sa.LargeBinary(), nullable=True),
        sa.Column("session_accounts", _json(), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("auth_state", sa.String(length=64), nullable=True),
        sa.Column("auth_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("status_message", sa.Text(), nullable=True),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("account_map", _json(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_open_banking_connections_user_id"),
        "open_banking_connections",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_open_banking_connections_auth_state"),
        "open_banking_connections",
        ["auth_state"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_open_banking_connections_auth_state"), table_name="open_banking_connections"
    )
    op.drop_index(
        op.f("ix_open_banking_connections_user_id"), table_name="open_banking_connections"
    )
    op.drop_table("open_banking_connections")
