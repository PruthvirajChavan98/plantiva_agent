"""Staff dashboard DTOs (Phase 8).

All response shapes wrap in the canonical ``OkEnvelope`` /
``ErrEnvelope`` so the staff frontend and the MCP server (Phase 9)
consume the same contract. Phase 8 is read-mostly; the only state
transition lives at ``PATCH /staff/orders/{order_id}/status``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class StaffOrderItemDTO(BaseModel):
    """One line in an order. ``price_at_order`` is the snapshot price.

    Product name + unit are denormalised into the payload so the staff
    UI does not need to hit the catalog route per line.
    """

    product_id: str
    product_name: str
    unit: str
    quantity: str           # 3-decimal string, matches DB Numeric(8,3)
    price_at_order: str     # 2-decimal string, matches DB Numeric(8,2)


class StaffOrderSummaryDTO(BaseModel):
    """Full order view for the ops tab (header + items)."""

    order_id: str
    customer_name: str | None
    customer_phone: str
    status: str
    total: str              # 2-decimal string
    delivery_date: str      # ISO date
    # Within-Pune delivery location the customer confirmed at placement
    # time. Nullable for orders placed before migration 0002. Ops reads
    # this verbatim when packing — freeform text.
    delivery_location: str | None
    # Gift-order surface (plan Addendum 5 Phase G2). For self-orders
    # `is_gift_order=False` and the recipient fields are null. For
    # someone-else orders, ops calls `recipient_phone` at delivery time
    # and greets the `recipient_name`.
    is_gift_order: bool
    recipient_name: str | None
    recipient_phone: str | None
    created_at: str         # ISO datetime
    items: list[StaffOrderItemDTO]


class StaffOrderListDTO(BaseModel):
    """Response for GET /staff/orders/by-date."""

    date: str               # ISO date (echoed for clients that need it)
    orders: list[StaffOrderSummaryDTO]


class StaffOrderStatusUpdateRequest(BaseModel):
    """Body for PATCH /staff/orders/{order_id}/status.

    Only the two forward transitions allowed in Phase 8's DoD. Other
    status values are rejected at pydantic-validation time (422).
    """

    status: Literal["packed", "delivered"]


class StaffOrderStatusUpdateDTO(BaseModel):
    """Response for PATCH /staff/orders/{order_id}/status."""

    order_id: str
    status: Literal["packed", "delivered"]
    previous_status: str


# ----- Phase 8c -----


class StaffCustomerRowDTO(BaseModel):
    """One row in the Customers tab table."""

    id: str                 # UUID as string
    phone: str
    name: str | None
    order_count: int
    lifetime_value: str     # 2-decimal string
    last_order_at: str | None  # ISO datetime or None
    crm_status: str
    acquisition_channel: str | None


class StaffCustomerListDTO(BaseModel):
    """Paginated customer list."""

    total: int
    page: int
    page_size: int
    rows: list[StaffCustomerRowDTO]


class StaffCustomerOrderDTO(BaseModel):
    """An order row in a customer's history drill-down."""

    order_id: str
    status: str
    total: str
    delivery_date: str
    created_at: str


class StaffCustomerDetailDTO(BaseModel):
    """Response for GET /staff/customers/{id}.

    Mirrors ``StaffCustomerRowDTO`` plus ``preferred_products`` (CRM
    snapshot) and ``orders`` (history, newest first).
    """

    id: str
    phone: str
    name: str | None
    order_count: int
    lifetime_value: str
    first_order_at: str | None
    last_order_at: str | None
    crm_status: str
    crm_recomputed_at: str | None
    acquisition_channel: str | None
    preferred_products: list[str]
    orders: list[StaffCustomerOrderDTO]


# ----- Phase 8d -----


class StaffActionResultDTO(BaseModel):
    """Response for POST /staff/actions/*.

    ``action`` echoes the route so the UI can show a confirmation
    banner; ``detail`` is a short human-readable summary.
    """

    action: str
    detail: str
