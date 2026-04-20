"""Initial schema — all 6 tables.

Mirrors `hey_plantiva.md` Layer 5 (lines 242–296) verbatim.
Hand-written (no autogenerate) because models land in sub-phase 1e.
`price_at_order` in `order_items` is a deliberate denormalisation so
billing reflects what the customer saw at order time (spec line 299).

Revision: 0001_initial
Revises:
Created: 2026-04-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # pgcrypto for gen_random_uuid(). docker/postgres/init.sql also creates
    # this on fresh volumes; here is the belt-and-braces for existing DBs.
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto;")

    # Sequence for human-friendly order IDs (PLT-00001, PLT-00002, ...).
    # OrderRepository.create() picks nextval atomically so IDs are
    # monotonic and gap-free under concurrent inserts.
    op.execute("CREATE SEQUENCE IF NOT EXISTS order_id_seq START 1;")

    op.create_table(
        "customers",
        sa.Column(
            "id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("phone", sa.Text, nullable=False, unique=True),
        sa.Column("name", sa.Text, nullable=True),
        sa.Column("channel", sa.Text, nullable=False),
        sa.Column("acquisition_channel", sa.Text, nullable=True),
        sa.Column("first_order_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_order_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("order_count", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column(
            "lifetime_value",
            sa.Numeric(10, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("preferred_products", sa.ARRAY(sa.Text), nullable=True),
        sa.Column(
            "crm_status",
            sa.Text,
            nullable=False,
            server_default=sa.text("'new'"),
        ),
        sa.Column("crm_recomputed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    # phone UNIQUE already creates an index; add a CRM-status index for
    # nightly batch queries (Phase 6).
    op.create_index("ix_customers_crm_status", "customers", ["crm_status"])

    op.create_table(
        "products",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("unit", sa.Text, nullable=False),
        sa.Column("price", sa.Numeric(8, 2), nullable=False),
        sa.Column(
            "in_stock",
            sa.Boolean,
            nullable=False,
            server_default=sa.text("TRUE"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.create_table(
        "basket_items",
        sa.Column(
            "id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "customer_id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            sa.Text,
            sa.ForeignKey("products.id"),
            nullable=False,
        ),
        sa.Column("quantity", sa.Numeric(8, 3), nullable=False),
        sa.UniqueConstraint("customer_id", "product_id", name="uq_basket_items_customer_product"),
    )
    op.create_index("ix_basket_items_customer_id", "basket_items", ["customer_id"])

    op.create_table(
        "orders",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column(
            "customer_id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id"),
            nullable=False,
        ),
        sa.Column("total", sa.Numeric(10, 2), nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("delivery_date", sa.Date, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_orders_customer_id", "orders", ["customer_id"])
    # Composite index for the Phase 5 7am delivery-alert query:
    # SELECT * FROM orders WHERE delivery_date = $1 AND status = 'confirmed'
    op.create_index(
        "ix_orders_delivery_date_status",
        "orders",
        ["delivery_date", "status"],
    )

    op.create_table(
        "order_items",
        sa.Column(
            "id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "order_id",
            sa.Text,
            sa.ForeignKey("orders.id"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            sa.Text,
            sa.ForeignKey("products.id"),
            nullable=False,
        ),
        sa.Column("quantity", sa.Numeric(8, 3), nullable=False),
        # price_at_order is a deliberate denormalisation — billing reflects
        # what the customer saw at order time, NEVER the current catalog.
        sa.Column("price_at_order", sa.Numeric(8, 2), nullable=False),
    )
    op.create_index("ix_order_items_order_id", "order_items", ["order_id"])

    op.create_table(
        "payments",
        sa.Column(
            "id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "order_id",
            sa.Text,
            sa.ForeignKey("orders.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("razorpay_link_id", sa.Text, nullable=True),
        sa.Column("razorpay_payment_id", sa.Text, nullable=True),
        sa.Column("payment_link_url", sa.Text, nullable=True),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )


def downgrade() -> None:
    # Reverse-FK order so child tables drop before parents.
    op.drop_table("payments")
    op.drop_index("ix_order_items_order_id", table_name="order_items")
    op.drop_table("order_items")
    op.drop_index("ix_orders_delivery_date_status", table_name="orders")
    op.drop_index("ix_orders_customer_id", table_name="orders")
    op.drop_table("orders")
    op.drop_index("ix_basket_items_customer_id", table_name="basket_items")
    op.drop_table("basket_items")
    op.drop_table("products")
    op.drop_index("ix_customers_crm_status", table_name="customers")
    op.drop_table("customers")
    op.execute("DROP SEQUENCE IF EXISTS order_id_seq;")
    # pgcrypto extension is left in place — other apps may depend on it.
