"""Pydantic schemas for inbound webhook payloads.

Only the fields we actually consume are modelled — additional keys are
allowed (``extra="ignore"``) because both WAHA and Razorpay extend
their payloads across versions.

Parsing happens ONLY after HMAC verification succeeds (see
``app.api.routes.webhooks``). A parse failure on a verified body is
logged and returns 200 so the upstream doesn't enter a retry loop on
an event we can't understand.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class WebhookAck(BaseModel):
    """Boring 200-response body for webhook acknowledgements."""

    ok: Literal[True] = True


# ----------------------------- WAHA -----------------------------


class WAHAMessage(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: str
    # WAHA's JSON uses `from` (a Python keyword). Alias lets us call
    # the field ``sender`` in code.
    sender: str = Field(alias="from")
    body: str = ""
    type: str = "chat"


class WAHAData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    message: WAHAMessage


class WAHAMessageEvent(BaseModel):
    """Top-level shape of a WAHA ``message`` webhook event.

    WAHA wraps the payload as ``{"event": "message", "data": {...}}``.
    We accept the top-level ``event`` value loosely and filter
    non-``chat`` messages in the handler (Phase 4 will handle audio).
    """

    model_config = ConfigDict(extra="ignore")

    event: str
    data: WAHAData


# ---------------------------- Razorpay ----------------------------
#
# Razorpay payment-link event shape (per docs):
#   {
#     "entity": "event",
#     "event": "payment_link.paid",
#     "id": "evt_XXX",
#     "payload": {
#       "payment_link": { "entity": { "id", "reference_id", "status", "amount", ... } },
#       "payment":      { "entity": { "id", "status", "amount", ... } }
#     }
#   }


class RazorpayPaymentLinkEntity(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    reference_id: str  # our PLT-xxxxx order id
    status: str
    amount: int  # paise
    currency: str = "INR"


class RazorpayPaymentEntity(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    status: str
    amount: int


class _PaymentLinkWrapper(BaseModel):
    model_config = ConfigDict(extra="ignore")

    entity: RazorpayPaymentLinkEntity


class _PaymentWrapper(BaseModel):
    model_config = ConfigDict(extra="ignore")

    entity: RazorpayPaymentEntity


class RazorpayPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    payment_link: _PaymentLinkWrapper
    payment: _PaymentWrapper


class RazorpayPaymentLinkEvent(BaseModel):
    """Top-level shape of a Razorpay webhook event envelope."""

    model_config = ConfigDict(extra="ignore")

    id: str  # event id — used for dedup
    event: str
    payload: RazorpayPayload

    @property
    def payment_link(self) -> RazorpayPaymentLinkEntity:
        return self.payload.payment_link.entity

    @property
    def payment(self) -> RazorpayPaymentEntity:
        return self.payload.payment.entity
