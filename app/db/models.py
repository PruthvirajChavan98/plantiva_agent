"""SQLAlchemy 2.x ORM models mirroring every table in the schema.

Column types and constraints match `migrations/versions/0001_initial.py`
byte-for-byte. Any schema change lands as a new Alembic revision AND a
paired model edit — never one without the other.

All datetime columns are ``TIMESTAMPTZ`` at the DB level; the app stores
UTC and converts to ``Asia/Kolkata`` at service boundaries (8 PM cutoff
logic, scheduler crons). `price_at_order` in ``OrderItem`` is a
deliberate denormalisation: billing must reflect what the customer saw
at order time, never the current catalog price.
"""

from __future__ import annotations

from datetime import date as date_type
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    ARRAY,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base shared by every model."""


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    phone: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str | None] = mapped_column(Text, nullable=True)
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    acquisition_channel: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_order_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    last_order_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    order_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"),
    )
    lifetime_value: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, server_default=text("0"),
    )
    preferred_products: Mapped[list[str] | None] = mapped_column(
        ARRAY(Text), nullable=True,
    )
    crm_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'new'"),
    )
    crm_recomputed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    # Saved within-Pune delivery location — freeform text the customer
    # last confirmed. Nullable because this column was added in migration
    # 0002; customers created before it will prompt on their next order.
    # The order_agent prompt drives the collection/confirmation flow; see
    # plan Addendum 4.
    delivery_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )


class Product(Base):
    __tablename__ = "products"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    unit: Mapped[str] = mapped_column(Text, nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    in_stock: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("TRUE"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )


class BasketItem(Base):
    __tablename__ = "basket_items"
    __table_args__ = (
        UniqueConstraint(
            "customer_id", "product_id", name="uq_basket_items_customer_product",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    customer_id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("customers.id", ondelete="CASCADE"),
        nullable=False,
    )
    product_id: Mapped[str] = mapped_column(
        Text, ForeignKey("products.id"), nullable=False,
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(8, 3), nullable=False)


class Order(Base):
    __tablename__ = "orders"

    # Human-friendly IDs like 'PLT-00001'. OrderRepository.create()
    # picks `nextval('order_id_seq')` and formats.
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    customer_id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("customers.id"),
        nullable=False,
    )
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    delivery_date: Mapped[date_type] = mapped_column(Date, nullable=False)
    # Snapshot of the delivery address the customer signed off on at
    # placement time. Decouples per-order packing slips from
    # Customer.delivery_address, which may drift between orders. Nullable
    # for orders placed before migration 0002; the API schema enforces
    # non-empty for new orders.
    delivery_location: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Gift-order fields (migration 0003, plan Addendum 5). When
    # is_gift_order is True, recipient_name must be non-empty (enforced
    # at API layer via Pydantic). The ordering customer is still
    # `customer_id` — this block records who the delivery is for.
    is_gift_order: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE"),
    )
    recipient_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    recipient_phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    order_id: Mapped[str] = mapped_column(
        Text, ForeignKey("orders.id"), nullable=False,
    )
    product_id: Mapped[str] = mapped_column(
        Text, ForeignKey("products.id"), nullable=False,
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(8, 3), nullable=False)
    # price_at_order — deliberate denormalisation. Billing joins here,
    # NEVER to products.price.
    price_at_order: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    order_id: Mapped[str] = mapped_column(
        Text, ForeignKey("orders.id"), nullable=False, unique=True,
    )
    razorpay_link_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    razorpay_payment_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    payment_link_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )
