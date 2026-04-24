"""Add gift-order fields to orders.

Plan: `a-permanent-solution-pure-candy.md` Addendum 5 (2026-04-24).

Three new columns on `orders`:
- `is_gift_order BOOLEAN NOT NULL DEFAULT FALSE` — explicit flag set by
  the agent when the customer says this order is for someone else.
- `recipient_name TEXT NULL` — required (non-null) at API layer when
  `is_gift_order=True`, enforced by Pydantic.
- `recipient_phone TEXT NULL` — freeform, optional even on gift orders.

Existing rows default to `is_gift_order=FALSE, recipient_name=NULL,
recipient_phone=NULL` — they're all self-orders historically.

Revision: 0003_add_gift_order_fields
Revises: 0002_add_delivery_location
Created: 2026-04-24
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003_add_gift_order_fields"
down_revision: str | None = "0002_add_delivery_location"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "orders",
        sa.Column(
            "is_gift_order",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
    )
    op.add_column(
        "orders",
        sa.Column("recipient_name", sa.Text(), nullable=True),
    )
    op.add_column(
        "orders",
        sa.Column("recipient_phone", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("orders", "recipient_phone")
    op.drop_column("orders", "recipient_name")
    op.drop_column("orders", "is_gift_order")
