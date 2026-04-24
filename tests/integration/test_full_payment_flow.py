"""End-to-end payment: order → link → Razorpay webhook → confirmed.

- Place a real order via ``POST /api/v1/orders`` (needs a pre-seeded
  customer + basket + product).
- Create a payment link via ``POST /api/v1/payments/links`` (Razorpay
  create call is monkeypatched).
- Post a signed Razorpay webhook for ``payment_link.paid``.
- Assert the order transitions to ``confirmed`` and the customer
  receives a confirmation message.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import pytest
import pytest_asyncio

from app.db.models import BasketItem, Customer, Product
from app.services.razorpay_client import PaymentLinkResponse, RazorpayClient

if TYPE_CHECKING:
    import httpx
    from fastapi import FastAPI
    from sqlalchemy.ext.asyncio import AsyncSession


def _sign(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _razorpay_paid_event(*, reference_id: str, payment_id: str, amount_paise: int) -> bytes:
    payload: dict[str, Any] = {
        "entity": "event",
        "id": f"evt_int_{uuid.uuid4()}",
        "event": "payment_link.paid",
        "payload": {
            "payment_link": {
                "entity": {
                    "id": "plink_integration",
                    "reference_id": reference_id,
                    "status": "paid",
                    "amount": amount_paise,
                    "currency": "INR",
                },
            },
            "payment": {
                "entity": {
                    "id": payment_id,
                    "status": "captured",
                    "amount": amount_paise,
                },
            },
        },
    }
    return json.dumps(payload).encode()


@pytest_asyncio.fixture
async def basket_customer(session: AsyncSession) -> tuple[Customer, Product]:
    """Customer with a populated basket — ready for ``POST /orders``."""
    customer = Customer(
        phone=f"+91{uuid.uuid4().int % 10**10:010d}",
        channel="whatsapp",
        acquisition_channel="whatsapp",
    )
    session.add(customer)
    product = Product(
        id=f"PINT-{uuid.uuid4().hex[:6]}",
        name="Integration Spinach",
        unit="bunch",
        price=Decimal("40.00"),
        in_stock=True,
    )
    session.add(product)
    await session.commit()

    session.add(BasketItem(
        customer_id=customer.id,
        product_id=product.id,
        quantity=Decimal("2"),
    ))
    await session.commit()
    return customer, product


async def test_order_link_webhook_confirms_order(
    integration_app: FastAPI,
    api_client_unauthed: httpx.AsyncClient,
    api_client: httpx.AsyncClient,
    session: AsyncSession,
    basket_customer: tuple[Customer, Product],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    customer, _product = basket_customer
    pre_sends = len(integration_app.state.waha_client.sent)

    # 1. Place the order (real API call, real DB writes).
    place_resp = await api_client.post(
        "/api/v1/orders",
        json={
            "phone": customer.phone,
            "channel": "whatsapp",
            "delivery_address": "Flat 302, Baner, Pune 411045",
        },
    )
    assert place_resp.status_code == 200, place_resp.text
    order_envelope = place_resp.json()
    assert order_envelope["ok"] is True
    order_id = order_envelope["data"]["order_id"]

    # 2. Generate a payment link (Razorpay HTTP is mocked).
    async def fake_create_link(
        self: RazorpayClient, *, amount_paise: int, reference_id: str, **_k: Any,
    ) -> PaymentLinkResponse:
        return PaymentLinkResponse(
            id="plink_integration",
            short_url="https://rzp.io/l/INT",
            status="created",
            amount=amount_paise,
            currency="INR",
            reference_id=reference_id,
            created_at=1_700_000_000,
        )

    monkeypatch.setattr(
        RazorpayClient, "create_payment_link", fake_create_link,
    )
    link_resp = await api_client.post(
        "/api/v1/payments/links", json={"phone": customer.phone},
    )
    assert link_resp.status_code == 200, link_resp.text
    assert link_resp.json()["ok"] is True

    # 3. Razorpay webhook fires for payment_link.paid.
    webhook_body = _razorpay_paid_event(
        reference_id=order_id,
        payment_id="pay_integration",
        amount_paise=8000,
    )
    secret = integration_app.state.settings.razorpay_webhook_secret.get_secret_value()
    webhook_resp = await api_client_unauthed.post(
        "/webhook/razorpay",
        content=webhook_body,
        headers={"X-Razorpay-Signature": _sign(webhook_body, secret)},
    )
    assert webhook_resp.status_code == 200

    # 4. Assert state: order confirmed + customer notified.
    from app.db.repositories import OrderRepository  # noqa: PLC0415

    await session.rollback()  # isolate from any in-flight tx view
    order = await OrderRepository(session).get_by_id(order_id)
    assert order is not None
    assert order.status == "confirmed"

    sent = integration_app.state.waha_client.sent
    assert len(sent) == pre_sends + 1
    chat_id, text = sent[-1]
    assert chat_id.endswith("@c.us")
    assert order_id in text
    assert "confirmed" in text.lower()
