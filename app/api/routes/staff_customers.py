"""Staff dashboard — customer CRM routes (Phase 8).

- ``GET /staff/customers`` — paginated table feed. Supports `status`,
  `sort`, `page`, `page_size`. All sort/filter parameters validated
  against repository-level whitelists; never constructs SQL from raw
  user input.

- ``GET /staff/customers/{customer_id}`` — drill-down with recent
  order history.

Read-only in Phase 8 per spec §789 — writes happen via WhatsApp.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from app.api.schemas.envelope import ErrEnvelope, OkEnvelope
from app.api.schemas.staff import (
    StaffCustomerDetailDTO,
    StaffCustomerListDTO,
    StaffCustomerOrderDTO,
    StaffCustomerRowDTO,
)
from app.db.models import Customer, Order
from app.db.repositories import CustomerRepository
from app.db.repositories.customer import (
    DEFAULT_SORT_KEY,
    VALID_CRM_STATUSES,
    VALID_SORT_KEYS,
)

router = APIRouter()


def _to_row(customer: Customer) -> StaffCustomerRowDTO:
    return StaffCustomerRowDTO(
        id=str(customer.id),
        phone=customer.phone,
        name=customer.name,
        order_count=customer.order_count,
        lifetime_value=f"{customer.lifetime_value:.2f}",
        last_order_at=(
            customer.last_order_at.isoformat() if customer.last_order_at else None
        ),
        crm_status=customer.crm_status,
        acquisition_channel=customer.acquisition_channel,
    )


def _to_order_dto(order: Order) -> StaffCustomerOrderDTO:
    return StaffCustomerOrderDTO(
        order_id=order.id,
        status=order.status,
        total=f"{order.total:.2f}",
        delivery_date=order.delivery_date.isoformat(),
        created_at=order.created_at.isoformat(),
    )


@router.get(
    "/staff/customers",
    response_model=OkEnvelope[StaffCustomerListDTO] | ErrEnvelope,
)
async def list_customers(
    request: Request,
    status: Annotated[
        str | None,
        Query(
            description=(
                "CRM status filter. One of: "
                "`new`, `active`, `at_risk`, `churned`. "
                "Omit or `all` for no filter."
            ),
        ),
    ] = None,
    sort: Annotated[
        str,
        Query(
            description=(
                "Sort key. One of: "
                "`last_order_at_desc`, `last_order_at_asc`, "
                "`ltv_desc`, `ltv_asc`, "
                "`order_count_desc`, `order_count_asc`, "
                "`created_at_desc`, `created_at_asc`."
            ),
        ),
    ] = DEFAULT_SORT_KEY,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> OkEnvelope[StaffCustomerListDTO] | ErrEnvelope:
    """Return a page of customers with optional status filter + sort."""
    # "all" is a UI convenience — treat as no filter.
    effective_status: str | None
    if status is None or status == "all":
        effective_status = None
    elif status in VALID_CRM_STATUSES:
        effective_status = status
    else:
        return ErrEnvelope(error=f"unknown CRM status: {status!r}")
    if sort not in VALID_SORT_KEYS:
        return ErrEnvelope(error=f"unknown sort key: {sort!r}")

    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        total, rows = await CustomerRepository(session).list_paginated(
            status=effective_status,
            sort=sort,
            page=page,
            page_size=page_size,
        )
    return OkEnvelope(
        data=StaffCustomerListDTO(
            total=total,
            page=page,
            page_size=page_size,
            rows=[_to_row(c) for c in rows],
        ),
    )


@router.get(
    "/staff/customers/{customer_id}",
    response_model=OkEnvelope[StaffCustomerDetailDTO] | ErrEnvelope,
)
async def get_customer_detail(
    customer_id: str,
    request: Request,
) -> OkEnvelope[StaffCustomerDetailDTO] | ErrEnvelope:
    """Return a single customer with their recent order history."""
    # Parse UUID defensively so a bad path parameter returns a clean
    # ErrEnvelope rather than a 500 from inside the repository.
    try:
        parsed_id = UUID(customer_id)
    except ValueError:
        return ErrEnvelope(error="Customer not found")

    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        repo = CustomerRepository(session)
        customer = await repo.get_by_id(parsed_id)
        if customer is None:
            return ErrEnvelope(error="Customer not found")
        orders = await repo.list_orders_for_customer(parsed_id, limit=50)
    return OkEnvelope(
        data=StaffCustomerDetailDTO(
            id=str(customer.id),
            phone=customer.phone,
            name=customer.name,
            order_count=customer.order_count,
            lifetime_value=f"{customer.lifetime_value:.2f}",
            first_order_at=(
                customer.first_order_at.isoformat()
                if customer.first_order_at
                else None
            ),
            last_order_at=(
                customer.last_order_at.isoformat()
                if customer.last_order_at
                else None
            ),
            crm_status=customer.crm_status,
            crm_recomputed_at=(
                customer.crm_recomputed_at.isoformat()
                if customer.crm_recomputed_at
                else None
            ),
            acquisition_channel=customer.acquisition_channel,
            preferred_products=customer.preferred_products or [],
            orders=[_to_order_dto(o) for o in orders],
        ),
    )
