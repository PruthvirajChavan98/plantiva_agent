"""Staff dashboard — orders routes (Phase 8).

Three endpoints:

- ``GET /staff/orders/by-date?date=YYYY-MM-DD&statuses=confirmed,packed``
  returns orders for the packing list / delivery list views. ``statuses``
  defaults to ``confirmed,packed`` (the only statuses staff cares about
  operationally). Invalid dates + unknown statuses are 422.

- ``GET /staff/orders/{order_id}`` — single-order detail for the
  drill-down view on the Ops tab.

- ``PATCH /staff/orders/{order_id}/status`` — the Pack + Deliver
  buttons. Only ``confirmed→packed`` and ``packed→delivered`` are
  allowed; every other transition returns an ``ErrEnvelope`` with a
  human-readable reason.

Every endpoint is gated behind ``require_staff_basic`` — wire-up lives
in ``app/main.py`` (Phase 8d).
"""

from __future__ import annotations

from datetime import date as date_type
from datetime import datetime
from typing import Annotated

import structlog
from fastapi import APIRouter, Query, Request

from app.api.schemas.envelope import ErrEnvelope, OkEnvelope
from app.api.schemas.staff import (
    StaffOrderItemDTO,
    StaffOrderListDTO,
    StaffOrderStatusUpdateDTO,
    StaffOrderStatusUpdateRequest,
    StaffOrderSummaryDTO,
)
from app.db.models import Customer, Order, OrderItem, Product
from app.db.repositories import OrderRepository

router = APIRouter()
_logger = structlog.get_logger(__name__)

# Comma-separated status allow-list used when the caller does not
# supply ``?statuses=``. These are the two operational states the
# dashboard cares about by default.
_DEFAULT_STATUSES: frozenset[str] = frozenset({"confirmed", "packed"})
# Tight allow-list for the ``statuses`` query param so a typo (or an
# attacker) can't query ``cancelled`` via the ops surface.
_STAFF_ALLOWED_STATUSES: frozenset[str] = frozenset(
    {"confirmed", "packed", "delivered"},
)


def _to_summary_dto(
    order: Order,
    customer: Customer,
    items: list[tuple[OrderItem, Product]],
) -> StaffOrderSummaryDTO:
    """Serialise an order header + items into the staff DTO shape."""
    return StaffOrderSummaryDTO(
        order_id=order.id,
        customer_name=customer.name,
        customer_phone=customer.phone,
        status=order.status,
        total=f"{order.total:.2f}",
        delivery_date=order.delivery_date.isoformat(),
        delivery_location=order.delivery_location,
        is_gift_order=order.is_gift_order,
        recipient_name=order.recipient_name,
        recipient_phone=order.recipient_phone,
        created_at=order.created_at.isoformat(),
        items=[
            StaffOrderItemDTO(
                product_id=item.product_id,
                product_name=product.name,
                unit=product.unit,
                quantity=f"{item.quantity:.3f}",
                price_at_order=f"{item.price_at_order:.2f}",
            )
            for item, product in items
        ],
    )


def _parse_statuses(raw: str | None) -> frozenset[str] | None:
    """Parse + validate a ``?statuses=a,b,c`` query string.

    Returns ``None`` when the caller supplied no filter (interpreted
    as "default allow-list"). Raises ``ValueError`` for any unknown
    value so the router can surface a 422-shaped error.
    """
    if raw is None:
        return None
    values = [part.strip() for part in raw.split(",") if part.strip()]
    if not values:
        return None
    requested = frozenset(values)
    unknown = requested - _STAFF_ALLOWED_STATUSES
    if unknown:
        msg = f"unknown status(es): {sorted(unknown)!r}"
        raise ValueError(msg)
    return requested


@router.get(
    "/staff/orders/by-date",
    response_model=OkEnvelope[StaffOrderListDTO] | ErrEnvelope,
)
async def list_orders_for_date(
    request: Request,
    date: Annotated[
        date_type, Query(description="Delivery date (YYYY-MM-DD)."),
    ],
    statuses: Annotated[
        str | None,
        Query(
            description=(
                "Comma-separated statuses — default `confirmed,packed`. "
                "Allowed: confirmed | packed | delivered."
            ),
        ),
    ] = None,
) -> OkEnvelope[StaffOrderListDTO] | ErrEnvelope:
    """Return orders for a delivery date, filtered by status."""
    try:
        parsed = _parse_statuses(statuses)
    except ValueError as exc:
        return ErrEnvelope(error=str(exc))
    effective = parsed if parsed is not None else _DEFAULT_STATUSES

    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        rows = await OrderRepository(session).list_for_date_with_items(
            date, statuses=effective,
        )
    dtos = [_to_summary_dto(o, c, items) for o, c, items in rows]
    return OkEnvelope(
        data=StaffOrderListDTO(date=date.isoformat(), orders=dtos),
    )


@router.get(
    "/staff/orders/{order_id}",
    response_model=OkEnvelope[StaffOrderSummaryDTO] | ErrEnvelope,
)
async def get_order_detail(
    order_id: str,
    request: Request,
) -> OkEnvelope[StaffOrderSummaryDTO] | ErrEnvelope:
    """Return a single order with its customer + items fully expanded."""
    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        result = await OrderRepository(session).get_with_items(order_id)
    if result is None:
        return ErrEnvelope(error="Order not found")
    order, customer, items = result
    return OkEnvelope(data=_to_summary_dto(order, customer, items))


@router.patch(
    "/staff/orders/{order_id}/status",
    response_model=OkEnvelope[StaffOrderStatusUpdateDTO] | ErrEnvelope,
)
async def transition_order_status(
    order_id: str,
    payload: StaffOrderStatusUpdateRequest,
    request: Request,
) -> OkEnvelope[StaffOrderStatusUpdateDTO] | ErrEnvelope:
    """Forward-only transitions: confirmed→packed, packed→delivered."""
    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        repo = OrderRepository(session)
        try:
            order, previous = await repo.transition_pack_deliver(
                order_id, payload.status,
            )
        except LookupError:
            return ErrEnvelope(error="Order not found")
        except RuntimeError as exc:
            return ErrEnvelope(error=str(exc))
        await session.commit()
    _logger.info(
        "staff.order.status_changed",
        order_id=order.id,
        previous_status=previous,
        new_status=order.status,
        at=datetime.now().isoformat(),
    )
    return OkEnvelope(
        data=StaffOrderStatusUpdateDTO(
            order_id=order.id,
            status=payload.status,
            previous_status=previous,
        ),
    )
