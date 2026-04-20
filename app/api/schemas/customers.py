"""Customer API schemas."""

from __future__ import annotations

from pydantic import BaseModel


class CustomerProfileDTO(BaseModel):
    """CRM profile for a customer.

    Phase 2 stub: `is_returning=False`, `order_count=0`, `preferred_products=[]`.
    Phase 6 replaces the handler logic; this DTO shape stays stable so
    tools and MCP don't need to change.
    """

    is_returning: bool
    name: str | None
    order_count: int
    preferred_products: list[str]
    days_since_last_order: int | None
