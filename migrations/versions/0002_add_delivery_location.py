"""Add per-customer saved delivery address + per-order delivery location snapshot.

Plan: `a-permanent-solution-pure-candy.md` Addendum 4 (2026-04-23 23:00 IST).

Both columns are nullable because pre-existing rows predate this change —
backfill is not attempted. API-layer validation (Pydantic min_length=1) will
enforce non-null on newly-placed orders going forward.

Revision: 0002_add_delivery_location
Revises: 0001_initial
Created: 2026-04-23
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002_add_delivery_location"
down_revision: str | None = "0001_initial"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "customers",
        sa.Column("delivery_address", sa.Text(), nullable=True),
    )
    op.add_column(
        "orders",
        sa.Column("delivery_location", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("orders", "delivery_location")
    op.drop_column("customers", "delivery_address")
