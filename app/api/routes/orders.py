"""Orders API routes — atomic place_order, status read, cancel, pending, cutoff.

`POST /api/v1/orders` is the load-bearing endpoint: it must be atomic
(basket-clear + order-create in ONE transaction). Handler uses a single
`AsyncSession` with a single `await session.commit()` at the end; any
exception inside the `async with` rolls back automatically.

Other routes are read-only (`GET /orders/{id}`, `GET /orders/pending`,
`GET /orders/cutoff`) or tightly scoped (`PATCH /orders/{id}/status`
only accepts `status="cancelled"` in Phase 2).
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Request

from app.api.schemas.envelope import ErrEnvelope, OkEnvelope
from app.api.schemas.orders import (
    CancelOrderDTO,
    CancelOrderRequest,
    CutoffDTO,
    OrderStatusDTO,
    PlaceOrderDTO,
    PlaceOrderRequest,
)
from app.core.cutoff import compute_delivery_date
from app.db.repositories import (
    BasketRepository,
    CustomerRepository,
    OrderRepository,
    ProductRepository,
)
from app.db.repositories.order import OrderItemInput

router = APIRouter()

_CANCELLABLE_STATUSES = frozenset({"pending_payment", "confirmed"})


@router.post(
    "/orders",
    response_model=OkEnvelope[PlaceOrderDTO] | ErrEnvelope,
)
async def place_order(
    payload: PlaceOrderRequest,
    request: Request,
) -> OkEnvelope[PlaceOrderDTO] | ErrEnvelope:
    """Atomic order placement — single session, single commit."""
    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        customer = await CustomerRepository(session).get_by_phone(payload.phone)
        if customer is None:
            return ErrEnvelope(error="Customer not found")
        basket_repo = BasketRepository(session)
        items = await basket_repo.list_for_customer(customer.id)
        if not items:
            return ErrEnvelope(error="Your basket is empty")
        product_repo = ProductRepository(session)
        order_items: list[OrderItemInput] = []
        total = Decimal("0")
        for item in items:
            product = await product_repo.get_by_id(item.product_id)
            if product is None:
                return ErrEnvelope(error=f"Unknown product in basket: {item.product_id}")
            if not product.in_stock:
                return ErrEnvelope(
                    error=f"{product.name} is no longer in stock; please remove it",
                )
            subtotal = item.quantity * product.price
            total += subtotal
            order_items.append(
                OrderItemInput(
                    product_id=item.product_id,
                    quantity=item.quantity,
                    price_at_order=product.price,
                ),
            )
        delivery_date, _cutoff_active = compute_delivery_date()
        # Pydantic strip_whitespace is applied already; keep a local
        # reference to make the write order obvious.
        delivery_location = payload.delivery_address
        order = await OrderRepository(session).create(
            customer_id=customer.id,
            items=order_items,
            total=total,
            delivery_date=delivery_date,
            delivery_location=delivery_location,
            is_gift_order=payload.is_gift_order,
            recipient_name=payload.recipient_name,
            recipient_phone=payload.recipient_phone,
        )
        # Save the address only when it's the CUSTOMER's own address —
        # gift-order addresses are for the recipient, not a default for
        # the customer's future self-orders. Plan Addendum 5 G2.
        if not payload.is_gift_order:
            await CustomerRepository(session).update_delivery_address(
                phone=payload.phone, address=delivery_location,
            )
        await basket_repo.clear_for_customer(customer.id)
        await session.commit()
    return OkEnvelope(
        data=PlaceOrderDTO(
            order_id=order.id,
            total=f"{total:.2f}",
            delivery_date=delivery_date.isoformat(),
            item_count=len(order_items),
            delivery_location=delivery_location,
            is_gift_order=payload.is_gift_order,
            recipient_name=payload.recipient_name,
            recipient_phone=payload.recipient_phone,
        ),
    )


@router.get(
    "/orders/pending",
    response_model=OkEnvelope[OrderStatusDTO | None],
)
async def get_pending_order(
    phone: str,
    request: Request,
) -> OkEnvelope[OrderStatusDTO | None]:
    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        customer = await CustomerRepository(session).get_by_phone(phone)
        if customer is None:
            return OkEnvelope(data=None)
        order = await OrderRepository(session).get_pending_for_customer(customer.id)
    if order is None:
        return OkEnvelope(data=None)
    return OkEnvelope(
        data=OrderStatusDTO(
            order_id=order.id,
            status=order.status,
            delivery_date=order.delivery_date.isoformat(),
            total=f"{order.total:.2f}",
            created_at=order.created_at.isoformat(),
        ),
    )


@router.get(
    "/orders/cutoff",
    response_model=OkEnvelope[CutoffDTO],
)
async def get_order_cutoff() -> OkEnvelope[CutoffDTO]:
    delivery_date, cutoff_active = compute_delivery_date()
    return OkEnvelope(
        data=CutoffDTO(
            delivery_date=delivery_date.isoformat(),
            cutoff_active=cutoff_active,
            cutoff_ist="20:00",
        ),
    )


@router.get(
    "/orders/{order_id}",
    response_model=OkEnvelope[OrderStatusDTO] | ErrEnvelope,
)
async def get_order_status(
    order_id: str,
    phone: str,
    request: Request,
) -> OkEnvelope[OrderStatusDTO] | ErrEnvelope:
    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        customer = await CustomerRepository(session).get_by_phone(phone)
        if customer is None:
            return ErrEnvelope(error="Order not found")
        order = await OrderRepository(session).get_by_id(order_id)
    if order is None or order.customer_id != customer.id:
        return ErrEnvelope(error="Order not found")
    return OkEnvelope(
        data=OrderStatusDTO(
            order_id=order.id,
            status=order.status,
            delivery_date=order.delivery_date.isoformat(),
            total=f"{order.total:.2f}",
            created_at=order.created_at.isoformat(),
        ),
    )


@router.patch(
    "/orders/{order_id}/status",
    response_model=OkEnvelope[CancelOrderDTO] | ErrEnvelope,
)
async def cancel_order(
    order_id: str,
    payload: CancelOrderRequest,
    request: Request,
) -> OkEnvelope[CancelOrderDTO] | ErrEnvelope:
    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        customer = await CustomerRepository(session).get_by_phone(payload.phone)
        if customer is None:
            return ErrEnvelope(error="Order not found")
        order_repo = OrderRepository(session)
        order = await order_repo.get_by_id(order_id)
        if order is None or order.customer_id != customer.id:
            return ErrEnvelope(error="Order not found")
        if order.status not in _CANCELLABLE_STATUSES:
            return ErrEnvelope(error=f"Cannot cancel {order.status} order")
        await order_repo.update_status(order_id, "cancelled")
        await session.commit()
    return OkEnvelope(data=CancelOrderDTO(order_id=order_id, status="cancelled"))
