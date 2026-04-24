"""Customer API schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class CustomerProfileDTO(BaseModel):
    """CRM profile for a customer.

    Phase 2 returned a stub. Phase 6 populates every field from live
    ``customers.crm_*`` columns maintained by the nightly recompute job
    (``app/services/crm.py``). ``status`` follows ``hey_plantiva.md``
    §213–218:

        new      — fewer than 3 orders
        active   — ordered within the last 14 days
        at_risk  — 15–30 days since last order
        churned  — no order in over 30 days

    Customers that have never been recomputed still carry the server
    default ``crm_status='new'`` — the DTO surface is stable regardless.
    """

    is_returning: bool
    name: str | None
    order_count: int
    preferred_products: list[str]
    days_since_last_order: int | None
    status: Literal["new", "active", "at_risk", "churned"]
    # Saved within-Pune delivery location from the customer's most recent
    # order. Null for customers who haven't placed an order since
    # migration 0002 (2026-04-23). The order_agent reads this via
    # get_customer_profile to decide between "ask fresh" and "confirm
    # saved address" paths (plan Addendum 4).
    delivery_address: str | None
