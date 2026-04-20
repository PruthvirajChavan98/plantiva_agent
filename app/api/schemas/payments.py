"""Payments API schemas."""

from __future__ import annotations

from pydantic import BaseModel


class CreateLinkRequest(BaseModel):
    """Body for POST /api/v1/payments/links."""

    phone: str


class PaymentLinkDTO(BaseModel):
    """Response data for POST /api/v1/payments/links."""

    link_id: str
    short_url: str
    order_id: str
    amount_paise: int


class PaymentStatusDTO(BaseModel):
    """Response data for GET /api/v1/payments/{order_id}/status."""

    order_id: str
    status: str
    razorpay_payment_id: str | None
    paid_at: str | None
