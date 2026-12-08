"""logins are usernames (Tallied never sends email)

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-08 23:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("users", "email", new_column_name="username")


def downgrade() -> None:
    op.alter_column("users", "username", new_column_name="email")
