"""OrderRepository — persistence for ``orders`` + ``order_items``.

Spec signatures: `hey_plantiva.md` lines 401-406.

Order IDs come from ``nextval('order_id_seq')`` formatted as
``PLT-{num:05d}``. The sequence is defined in Alembic 0001_initial.

`create()` inserts the order header + all order items in a single
transaction (from the caller's perspective — the session decides).
``price_at_order`` is set from the caller, NOT looked up from the
products table; callers must snapshot price at the moment of order.
"""

from __future__ import annotations

from datetime import date as date_type
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Order, OrderItem

# Valid status values — matches spec line 276.
_VALID_STATUSES: frozenset[str] = frozenset(
    {"pending_payment", "confirmed", "packed", "delivered", "cancelled"},
)


class OrderItemInput:
    """Lightweight value object for one line in an order create call."""

    __slots__ = ("price_at_order", "product_id", "quantity")

    def __init__(
        self,
        *,
        product_id: str,
        quantity: Decimal,
        price_at_order: Decimal,
    ) -> None:
        self.product_id = product_id
        self.quantity = quantity
        self.price_at_order = price_at_order


class OrderRepository:
    """Persistence operations for the ``Order`` aggregate."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _next_order_id(self) -> str:
        """Atomically allocate the next ``PLT-xxxxx`` order id."""
        result = await self._session.execute(text("SELECT nextval('order_id_seq')"))
        num: int = int(result.scalar_one())
        return f"PLT-{num:05d}"

    async def create(
        self,
        customer_id: UUID,
        items: list[OrderItemInput],
        total: Decimal,
        delivery_date: date_type,
    ) -> Order:
        """Insert an ``Order`` header + its items.

        Status is initialised to ``pending_payment`` (spec line 276).
        The caller is expected to own `session.commit()`.
        """
        if not items:
            msg = "cannot create order with no items"
            raise ValueError(msg)
        order_id = await self._next_order_id()
        order = Order(
            id=order_id,
            customer_id=customer_id,
            total=total,
            status="pending_payment",
            delivery_date=delivery_date,
        )
        self._session.add(order)
        for item in items:
            self._session.add(
                OrderItem(
                    order_id=order_id,
                    product_id=item.product_id,
                    quantity=item.quantity,
                    price_at_order=item.price_at_order,
                ),
            )
        await self._session.flush()
        return order

    async def get_by_id(self, order_id: str) -> Order | None:
        """Return the order with this id, or ``None``."""
        return await self._session.get(Order, order_id)

    async def update_status(self, order_id: str, status: str) -> None:
        """Transition an order to ``status``.

        Raises ``ValueError`` for unknown status, ``LookupError`` if
        the order does not exist.
        """
        if status not in _VALID_STATUSES:
            msg = f"invalid order status: {status!r}"
            raise ValueError(msg)
        stmt = (
            update(Order)
            .where(Order.id == order_id)
            .values(status=status)
            .returning(Order.id)
        )
        result = await self._session.execute(stmt)
        if result.scalar_one_or_none() is None:
            msg = f"order not found: {order_id!r}"
            raise LookupError(msg)
        await self._session.flush()

    async def get_pending_for_customer(self, customer_id: UUID) -> Order | None:
        """Return the newest ``pending_payment`` order for this customer."""
        stmt = (
            select(Order)
            .where(
                Order.customer_id == customer_id,
                Order.status == "pending_payment",
            )
            .order_by(Order.created_at.desc())
            .limit(1)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def transition_to_confirmed(self, order_id: str) -> Order | None:
        """Idempotent ``pending_payment → confirmed`` transition.

        Returns the updated ``Order`` row on a real transition, or
        ``None`` if the order was already ``confirmed`` (idempotent
        no-op — Razorpay webhook retries are normal). Raises
        ``LookupError`` if the order does not exist at all, and
        ``RuntimeError`` if it is in an unexpected terminal state
        (``cancelled``, ``delivered``) — those need human review.
        """
        order = await self._session.get(Order, order_id)
        if order is None:
            msg = f"order not found: {order_id!r}"
            raise LookupError(msg)
        if order.status == "confirmed":
            return None
        if order.status != "pending_payment":
            msg = (
                f"cannot confirm order {order_id!r}: "
                f"current status is {order.status!r}"
            )
            raise RuntimeError(msg)
        order.status = "confirmed"
        await self._session.flush()
        return order

    async def get_confirmed_for_date(self, delivery_date: date_type) -> list[Order]:
        """Return all ``confirmed`` orders whose delivery_date matches."""
        stmt = (
            select(Order)
            .where(
                Order.delivery_date == delivery_date,
                Order.status == "confirmed",
            )
            .order_by(Order.created_at.asc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())
