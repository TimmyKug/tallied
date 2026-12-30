"""keep the files that were imported, to download them again

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-29 18:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "import_files",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_import_files_user_id_users", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_import_files"),
        sa.UniqueConstraint("user_id", "sha256", name="uq_import_file_hash"),
    )
    op.create_index(op.f("ix_import_files_user_id"), "import_files", ["user_id"])
    op.add_column("import_batches", sa.Column("file_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_import_batches_file_id_import_files",
        "import_batches",
        "import_files",
        ["file_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_import_batches_file_id_import_files", "import_batches", type_="foreignkey"
    )
    op.drop_column("import_batches", "file_id")
    op.drop_index(op.f("ix_import_files_user_id"), table_name="import_files")
    op.drop_table("import_files")
