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

from dataclasses import dataclass
from datetime import date as date_type
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Customer, Order, OrderItem, Product

# Valid status values — matches spec line 276.
_VALID_STATUSES: frozenset[str] = frozenset(
    {"pending_payment", "confirmed", "packed", "delivered", "cancelled"},
)

# Phase 6 CRM recompute reads this per-customer aggregate.
_CRM_PREFERRED_TOP_N = 3
_CRM_LTV_EXCLUDED_STATUSES: frozenset[str] = frozenset({"cancelled"})


@dataclass(frozen=True, slots=True)
class CRMAggregateRow:
    """Per-customer aggregate used by Phase 6's CRM recompute.

    All fields derived from ``orders`` + ``order_items``. Customers
    with zero orders are absent from the result (the recompute leaves
    them with their INSERT-default ``crm_status='new'``).
    """

    customer_id: UUID
    order_count: int
    lifetime_value: Decimal
    first_order_at: datetime
    last_order_at: datetime
    top_product_ids: list[str]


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
        delivery_location: str | None = None,
        *,
        is_gift_order: bool = False,
        recipient_name: str | None = None,
        recipient_phone: str | None = None,
    ) -> Order:
        """Insert an ``Order`` header + its items.

        Status is initialised to ``pending_payment`` (spec line 276).
        ``delivery_location`` is a snapshot of the customer-confirmed
        within-Pune address at placement time (plan Addendum 4);
        ``is_gift_order`` / ``recipient_name`` / ``recipient_phone``
        record who the delivery is for when it's not the ordering
        customer themselves (plan Addendum 5). All three gift fields
        default to a self-order.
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
            delivery_location=delivery_location,
            is_gift_order=is_gift_order,
            recipient_name=recipient_name,
            recipient_phone=recipient_phone,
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

    async def list_for_date_with_items(
        self,
        delivery_date: date_type,
        statuses: frozenset[str] | None = None,
    ) -> list[tuple[Order, Customer, list[tuple[OrderItem, Product]]]]:
        """Return orders for a delivery date with items + products eagerly loaded.

        Powers the Phase 8 Ops tab (today's deliveries + tomorrow's
        packing list). One round-trip for headers + customer join, one
        follow-up round-trip for items + product join — selectinload
        pattern prevents N+1.

        ``statuses`` — set of acceptable order statuses. ``None`` means
        every status (admin view). Typical Phase 8 values:
        ``frozenset({"confirmed"})`` for tomorrow's packing list,
        ``frozenset({"confirmed", "packed"})`` for today's deliveries.
        Unknown statuses raise ``ValueError`` so typos fail early
        rather than silently returning zero rows.
        """
        if statuses is not None:
            unknown = statuses - _VALID_STATUSES
            if unknown:
                msg = f"unknown order status(es): {sorted(unknown)!r}"
                raise ValueError(msg)

        stmt = (
            select(Order, Customer)
            .join(Customer, Customer.id == Order.customer_id)
            .where(Order.delivery_date == delivery_date)
            .order_by(Order.created_at.asc())
        )
        if statuses is not None:
            stmt = stmt.where(Order.status.in_(statuses))
        header_rows = (await self._session.execute(stmt)).all()
        if not header_rows:
            return []

        order_ids = [row.Order.id for row in header_rows]
        item_stmt = (
            select(OrderItem, Product)
            .join(Product, Product.id == OrderItem.product_id)
            .where(OrderItem.order_id.in_(order_ids))
            .order_by(OrderItem.order_id.asc(), OrderItem.id.asc())
        )
        item_rows = (await self._session.execute(item_stmt)).all()
        items_by_order: dict[str, list[tuple[OrderItem, Product]]] = {
            oid: [] for oid in order_ids
        }
        for row in item_rows:
            items_by_order[row.OrderItem.order_id].append((row.OrderItem, row.Product))

        return [
            (row.Order, row.Customer, items_by_order[row.Order.id])
            for row in header_rows
        ]

    async def get_with_items(
        self, order_id: str,
    ) -> tuple[Order, Customer, list[tuple[OrderItem, Product]]] | None:
        """Return a single order with customer + items + products eager-loaded.

        Uses ``selectinload`` for the items relationship; customer joined
        in the header query. Returns ``None`` when the order id does
        not exist.
        """
        header_stmt = (
            select(Order, Customer)
            .join(Customer, Customer.id == Order.customer_id)
            .where(Order.id == order_id)
        )
        header = (await self._session.execute(header_stmt)).first()
        if header is None:
            return None
        item_stmt = (
            select(OrderItem, Product)
            .join(Product, Product.id == OrderItem.product_id)
            .where(OrderItem.order_id == order_id)
            .order_by(OrderItem.id.asc())
        )
        item_rows = (await self._session.execute(item_stmt)).all()
        items = [(row.OrderItem, row.Product) for row in item_rows]
        return header.Order, header.Customer, items

    async def transition_pack_deliver(
        self, order_id: str, target: str,
    ) -> tuple[Order, str]:
        """Guarded ``confirmed → packed`` / ``packed → delivered`` transition.

        Returns ``(order, previous_status)`` on success. Raises:
        - ``LookupError`` if the order id does not exist
        - ``ValueError`` for unknown / not-allowed target values
        - ``RuntimeError`` if the current status does not permit the
          requested target (e.g., trying to deliver a ``confirmed``
          order without packing it first, or packing a ``cancelled``
          order).

        Staff UI maps ``RuntimeError`` to a user-visible "order is in
        state X — refresh the page" message; ``LookupError`` surfaces
        as a 404; ``ValueError`` can only happen on API contract bugs.
        """
        allowed: dict[str, str] = {
            "packed": "confirmed",
            "delivered": "packed",
        }
        if target not in allowed:
            msg = f"target status {target!r} is not a staff-allowed transition"
            raise ValueError(msg)
        order = await self._session.get(Order, order_id)
        if order is None:
            msg = f"order not found: {order_id!r}"
            raise LookupError(msg)
        required_prev = allowed[target]
        if order.status != required_prev:
            msg = (
                f"cannot transition {order_id!r} to {target!r}: "
                f"current status is {order.status!r} "
                f"(need {required_prev!r})"
            )
            raise RuntimeError(msg)
        previous = order.status
        order.status = target
        await self._session.flush()
        return order, previous

    async def aggregate_crm_metrics_by_customer(self) -> list[CRMAggregateRow]:
        """One row per customer with active order history — Phase 6 recompute input.

        Two queries (header + top-N products) for clarity over a
        single GROUP BY + LATERAL; Pune-scale data doesn't need the
        micro-optimisation and the split is easier to read and test.

        - ``order_count`` counts ALL orders (including cancelled — spec
          §215 defines status purely on order cadence, not value).
        - ``lifetime_value`` excludes ``status='cancelled'`` per spec
          §687; if all orders are cancelled, ``lifetime_value=0``.
        - ``first_order_at`` / ``last_order_at`` use ``orders.created_at``.
        - ``top_product_ids`` ranks by total order-item count across
          ALL orders (cancellations included — a cancelled order still
          signals intent). Ties broken by ``product_id`` ASC for
          deterministic output.
        """
        header_stmt = (
            select(
                Order.customer_id.label("customer_id"),
                func.count(Order.id).label("order_count"),
                func.coalesce(
                    func.sum(
                        Order.total,
                    ).filter(~Order.status.in_(_CRM_LTV_EXCLUDED_STATUSES)),
                    0,
                ).label("lifetime_value"),
                func.min(Order.created_at).label("first_order_at"),
                func.max(Order.created_at).label("last_order_at"),
            )
            .group_by(Order.customer_id)
        )
        header_rows = (await self._session.execute(header_stmt)).all()

        rows: list[CRMAggregateRow] = []
        for header in header_rows:
            top_products = await self._top_products_for_customer(header.customer_id)
            rows.append(
                CRMAggregateRow(
                    customer_id=header.customer_id,
                    order_count=header.order_count,
                    lifetime_value=Decimal(header.lifetime_value),
                    first_order_at=header.first_order_at,
                    last_order_at=header.last_order_at,
                    top_product_ids=top_products,
                ),
            )
        return rows

    async def _top_products_for_customer(self, customer_id: UUID) -> list[str]:
        """Top-N product ids for a customer, tie-broken by product id ASC."""
        hits = func.count(OrderItem.id).label("hits")
        stmt = (
            select(OrderItem.product_id, hits)
            .join(Order, Order.id == OrderItem.order_id)
            .where(Order.customer_id == customer_id)
            .group_by(OrderItem.product_id)
            .order_by(hits.desc(), OrderItem.product_id.asc())
            .limit(_CRM_PREFERRED_TOP_N)
        )
        result = await self._session.execute(stmt)
        return [row.product_id for row in result.all()]
