"""Razorpay Payment Links API wrapper + webhook HMAC helper.

Phase 2 scope: create + retrieve payment links. Used by
`/api/v1/payments/*` route handlers (Task 11a) to generate links for
pending orders.

Phase 3 uses `verify_webhook_signature` for `/webhook/razorpay` to
gate the `pending_payment → confirmed` transition.

Transport: short-lived `httpx.AsyncClient` per call. Basic auth
(`key_id:key_secret`). No SDK — Razorpay's Python SDK is sync and
adds an extra dep for a handful of HTTP calls.

Docs: https://razorpay.com/docs/api/payment-links/
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

import httpx
from pydantic import BaseModel, Field

_DEFAULT_BASE_URL = "https://api.razorpay.com/v1"
_DEFAULT_TIMEOUT = 15.0


class PaymentLinkResponse(BaseModel):
    """Shape we care about in Razorpay's Payment Link create/get response."""

    id: str
    short_url: str
    status: str
    amount: int  # paise
    currency: str
    reference_id: str = Field(default="")
    created_at: int = Field(default=0)


class RazorpayClient:
    """Async Razorpay Payment Links client + webhook-signature helper.

    Instantiate with credentials from `Settings.razorpay_key_id` +
    `Settings.razorpay_key_secret` (unwrap `SecretStr` at the callsite).
    """

    def __init__(
        self,
        key_id: str,
        key_secret: str,
        *,
        base_url: str = _DEFAULT_BASE_URL,
        timeout: float = _DEFAULT_TIMEOUT,
    ) -> None:
        self._auth = (key_id, key_secret)
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    async def create_payment_link(
        self,
        *,
        amount_paise: int,
        reference_id: str,
        description: str,
        customer_phone: str,
        notes: dict[str, str] | None = None,
    ) -> PaymentLinkResponse:
        """Create a payment link for ``amount_paise``. Razorpay returns a URL."""
        payload: dict[str, Any] = {
            "amount": amount_paise,
            "currency": "INR",
            "accept_partial": False,
            "reference_id": reference_id,
            "description": description,
            "customer": {"contact": customer_phone},
            "notify": {"sms": True, "email": False},
            "reminder_enable": True,
        }
        if notes:
            payload["notes"] = notes
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                f"{self._base_url}/payment_links",
                auth=self._auth,
                json=payload,
            )
        response.raise_for_status()
        return PaymentLinkResponse.model_validate(response.json())

    async def get_payment_link(self, link_id: str) -> PaymentLinkResponse:
        """Fetch the current state of a payment link by id."""
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(
                f"{self._base_url}/payment_links/{link_id}",
                auth=self._auth,
            )
        response.raise_for_status()
        return PaymentLinkResponse.model_validate(response.json())

    @staticmethod
    def verify_webhook_signature(
        payload_body: bytes,
        signature_header: str,
        webhook_secret: str,
    ) -> bool:
        """Verify a Razorpay webhook HMAC signature.

        Razorpay signs with HMAC-SHA256(webhook_secret, raw_body). The
        `X-Razorpay-Signature` header is the hex digest. Constant-time
        comparison via `hmac.compare_digest`.
        """
        expected = hmac.new(
            webhook_secret.encode("utf-8"),
            payload_body,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expected, signature_header)
