"""Customers API — CRM profile endpoint.

`GET /api/v1/customers/{phone}/profile` returns the customer's CRM view.
Phase 2 stub: `is_returning=False`, `order_count=0`, `preferred_products=[]`.
`name` surfaces from the `customers` row when present.

Phase 6 replaces this handler with real CRM-computed data without
changing the DTO shape — tools and MCP stay unchanged.
"""

from __future__ import annotations

from urllib.parse import unquote

from fastapi import APIRouter, Request

from app.api.schemas.customers import CustomerProfileDTO
from app.api.schemas.envelope import OkEnvelope
from app.db.repositories import CustomerRepository

router = APIRouter()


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
    return OkEnvelope(
        data=CustomerProfileDTO(
            is_returning=False,
            name=customer.name if customer else None,
            order_count=0,
            preferred_products=[],
            days_since_last_order=None,
        ),
    )
