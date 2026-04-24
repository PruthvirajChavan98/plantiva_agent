"""Customers API — CRM profile endpoint.

``GET /api/v1/customers/{phone}/profile`` returns the customer's CRM view.
Phase 6 replaced the Phase 2 stub: every field is now sourced from the
``customers.crm_*`` denormalised columns maintained by the nightly
recompute job (``app/services/crm.py``). Unknown phone → 404 with the
canonical ``ErrEnvelope``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast
from urllib.parse import unquote

from fastapi import APIRouter, HTTPException, Request

from app.api.schemas.customers import CustomerProfileDTO
from app.api.schemas.envelope import OkEnvelope
from app.core.cutoff import IST, today_ist
from app.db.repositories import CustomerRepository

if TYPE_CHECKING:
    from typing import Literal

    _CRMStatus = Literal["new", "active", "at_risk", "churned"]

router = APIRouter()

_VALID_STATUSES = frozenset({"new", "active", "at_risk", "churned"})


@router.get(
    "/customers/{phone}/profile",
    response_model=OkEnvelope[CustomerProfileDTO],
)
async def get_customer_profile(
    phone: str,
    request: Request,
) -> OkEnvelope[CustomerProfileDTO]:
    decoded_phone = unquote(phone)
    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        customer = await CustomerRepository(session).get_by_phone(decoded_phone)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")

    days_since_last_order: int | None = None
    if customer.last_order_at is not None:
        last_ist = customer.last_order_at.astimezone(IST).date()
        days_since_last_order = (today_ist() - last_ist).days

    # `crm_status` column is NOT NULL with server_default='new'; every
    # row will have one of the 4 values. Cast narrows the Literal.
    status = customer.crm_status if customer.crm_status in _VALID_STATUSES else "new"

    return OkEnvelope(
        data=CustomerProfileDTO(
            is_returning=customer.order_count > 0,
            name=customer.name,
            order_count=customer.order_count,
            preferred_products=list(customer.preferred_products or []),
            days_since_last_order=days_since_last_order,
            status=cast("_CRMStatus", status),
            delivery_address=customer.delivery_address,
        ),
    )
