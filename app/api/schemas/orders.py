"""Orders API schemas."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, StringConstraints, model_validator


class PlaceOrderRequest(BaseModel):
    """Body for POST /api/v1/orders."""

    phone: str
    channel: str
    # Customer-confirmed within-Pune delivery location, min_length=1 after
    # whitespace strip — the prompt always collects this before placement
    # (see plan Addendum 4 + app/agents/prompts/order_agent.yaml). 500 char
    # cap is a defence-in-depth against oversized free-text payloads; a
    # typical Indian street address fits in ~150. Location-pin text blocks
    # (plan Addendum 5 Phase G1) also land here verbatim.
    delivery_address: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
    ] = Field(
        ...,
        description="Customer-confirmed delivery address within Pune.",
    )
    # Gift-order fields (plan Addendum 5). Default to self-order. When
    # is_gift_order=True, recipient_name must be non-empty — enforced by
    # the cross-field validator below.
    is_gift_order: bool = Field(
        default=False,
        description="True when the order is for someone other than the customer.",
    )
    recipient_name: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
        ]
        | None
    ) = None
    recipient_phone: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50),
        ]
        | None
    ) = None

    @model_validator(mode="after")
    def _require_recipient_name_for_gift(self) -> Self:
        if self.is_gift_order and not self.recipient_name:
            msg = "recipient_name is required when is_gift_order is True"
            raise ValueError(msg)
        return self


class PlaceOrderDTO(BaseModel):
    """Response data for POST /api/v1/orders."""

    order_id: str
    total: str
    delivery_date: str  # ISO date
    item_count: int
    delivery_location: str
    is_gift_order: bool
    recipient_name: str | None
    recipient_phone: str | None


class OrderStatusDTO(BaseModel):
    """Response data for GET /api/v1/orders/{order_id}."""

    order_id: str
    status: str
    delivery_date: str
    total: str
    created_at: str  # ISO datetime


class CancelOrderRequest(BaseModel):
    """Body for PATCH /api/v1/orders/{order_id}/status.

    Phase 2 only accepts `status="cancelled"`. Other transitions
    (confirmed→packed→delivered) move to /internal/* routes in Phase 5.
    """

    phone: str
    status: Literal["cancelled"]


class CancelOrderDTO(BaseModel):
    """Response data for PATCH /api/v1/orders/{order_id}/status."""

    order_id: str
    status: Literal["cancelled"]


class CutoffDTO(BaseModel):
    """Response data for GET /api/v1/orders/cutoff."""

    delivery_date: str
    cutoff_active: bool
    cutoff_ist: str
