"""Orders API schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class PlaceOrderRequest(BaseModel):
    """Body for POST /api/v1/orders."""

    phone: str
    channel: str


class PlaceOrderDTO(BaseModel):
    """Response data for POST /api/v1/orders."""

    order_id: str
    total: str
    delivery_date: str  # ISO date
    item_count: int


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
