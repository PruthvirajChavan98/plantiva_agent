"""Tests for `app.services.razorpay_client` — payment-link HTTP + webhook HMAC."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import httpx
import pytest

from app.services.razorpay_client import PaymentLinkResponse, RazorpayClient


def _install_transport(
    monkeypatch: pytest.MonkeyPatch,
    handler: callable,  # type: ignore[valid-type]
) -> None:
    """Patch `httpx.AsyncClient` so calls route through MockTransport."""
    real_init = httpx.AsyncClient.__init__

    def patched_init(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = httpx.MockTransport(handler)
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", patched_init)


class TestCreatePaymentLink:
    async def test_sends_expected_payload(self, monkeypatch: pytest.MonkeyPatch) -> None:
        captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            return httpx.Response(
                200,
                json={
                    "id": "plink_XYZ",
                    "short_url": "https://rzp.io/l/XYZ",
                    "status": "created",
                    "amount": 8000,
                    "currency": "INR",
                    "reference_id": "PLT-00042",
                    "created_at": 1_700_000_000,
                },
            )

        _install_transport(monkeypatch, handler)
        client = RazorpayClient(key_id="k", key_secret="s")
        result = await client.create_payment_link(
            amount_paise=8000,
            reference_id="PLT-00042",
            description="Plantiva order PLT-00042",
            customer_phone="+911234567890",
        )
        assert isinstance(result, PaymentLinkResponse)
        assert result.id == "plink_XYZ"
        assert result.short_url == "https://rzp.io/l/XYZ"
        assert len(captured) == 1
        body = json.loads(captured[0].read().decode())
        assert body["amount"] == 8000
        assert body["currency"] == "INR"
        assert body["reference_id"] == "PLT-00042"
        assert body["customer"] == {"contact": "+911234567890"}

    async def test_raises_on_5xx(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _install_transport(
            monkeypatch,
            lambda r: httpx.Response(500, json={"error": "oops"}),
        )
        client = RazorpayClient(key_id="k", key_secret="s")
        with pytest.raises(httpx.HTTPStatusError):
            await client.create_payment_link(
                amount_paise=1000,
                reference_id="PLT-1",
                description="test",
                customer_phone="+910000000000",
            )


class TestGetPaymentLink:
    async def test_returns_parsed_response(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _install_transport(
            monkeypatch,
            lambda r: httpx.Response(
                200,
                json={
                    "id": "plink_ABC",
                    "short_url": "https://rzp.io/l/ABC",
                    "status": "paid",
                    "amount": 5000,
                    "currency": "INR",
                    "reference_id": "PLT-00001",
                    "created_at": 0,
                },
            ),
        )
        client = RazorpayClient(key_id="k", key_secret="s")
        result = await client.get_payment_link("plink_ABC")
        assert result.status == "paid"
        assert result.amount == 5000


class TestVerifyWebhookSignature:
    def test_valid_signature_accepted(self) -> None:
        secret = "whsec-test"
        body = b'{"event": "payment_link.paid"}'
        expected = hmac.new(
            secret.encode("utf-8"), body, hashlib.sha256,
        ).hexdigest()
        assert RazorpayClient.verify_webhook_signature(body, expected, secret) is True

    def test_tampered_signature_rejected(self) -> None:
        secret = "whsec-test"
        body = b'{"event": "payment_link.paid"}'
        assert RazorpayClient.verify_webhook_signature(
            body, "deadbeef" * 8, secret,
        ) is False

    def test_tampered_body_rejected(self) -> None:
        secret = "whsec-test"
        original = b'{"event": "payment_link.paid"}'
        tampered = b'{"event": "payment_link.expired"}'
        sig = hmac.new(
            secret.encode("utf-8"), original, hashlib.sha256,
        ).hexdigest()
        assert RazorpayClient.verify_webhook_signature(
            tampered, sig, secret,
        ) is False
