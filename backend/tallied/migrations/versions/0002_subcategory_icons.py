"""icons for subcategories that have none (own icon for defaults, else the parent's)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08 01:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen copy of tallied.domain.defaults.CHILD_ICONS at the time of this migration.
CHILD_ICONS = {
    "Salary": "briefcase", "Refunds": "undo-2", "Interest & dividends": "trending-up",
    "Other income": "coins", "Rent": "key-round", "Utilities": "zap",
    "Internet & phone": "wifi", "Furniture": "sofa", "Restaurants": "utensils",
    "Takeaway": "package", "Coffee": "coffee", "Public transport": "train-front",
    "Car": "car", "Fuel": "fuel", "Taxi & rides": "car-taxi-front", "Clothing": "shirt",
    "Electronics": "laptop", "Household": "lamp", "Pharmacy": "pill", "Doctor": "stethoscope",
    "Sport": "dumbbell", "Streaming": "tv", "Software": "app-window",
    "Memberships": "id-card", "Travel": "plane", "Hobbies": "palette", "Events": "ticket",
    "Bank fees": "landmark", "Taxes": "receipt",
}  # fmt: skip


def upgrade() -> None:
    conn = op.get_bind()
    for name, icon in CHILD_ICONS.items():
        conn.execute(
            sa.text(
                "UPDATE categories SET icon = :icon "
                "WHERE icon IS NULL AND parent_id IS NOT NULL AND name = :name"
            ),
            {"icon": icon, "name": name},
        )
    conn.execute(
        sa.text(
            "UPDATE categories c SET icon = p.icon FROM categories p "
            "WHERE c.parent_id = p.id AND c.icon IS NULL"
        )
    )


def downgrade() -> None:
    pass  # icons are cosmetic; keep them
