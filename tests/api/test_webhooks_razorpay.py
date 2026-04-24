"""Tests for ``POST /webhook/razorpay`` — HMAC, dedup, atomic confirm."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import pytest_asyncio

from app.db.models import Customer, Order, Payment, Product
from app.db.repositories import OrderRepository
from app.db.repositories.order import OrderItemInput

if TYPE_CHECKING:
    import httpx
    from fastapi import FastAPI
    from sqlalchemy.ext.asyncio import AsyncSession


def _sign(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _razorpay_event(
    *, event_id: str, event_type: str, reference_id: str, payment_id: str,
    amount_paise: int = 7000,
) -> bytes:
    payload: dict[str, Any] = {
        "entity": "event",
        "id": event_id,
        "event": event_type,
        "payload": {
            "payment_link": {
                "entity": {
                    "id": "plink_X",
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
async def paid_order(session: AsyncSession) -> tuple[Customer, Order]:
    customer = Customer(
        phone=f"+91{uuid.uuid4().hex[:10]}",
        channel="whatsapp",
        acquisition_channel="whatsapp",
    )
    session.add(customer)
    product = Product(
        id=f"PWEB-{uuid.uuid4().hex[:6]}",
        name="Test",
        unit="bunch",
        price=Decimal("35.00"),
        in_stock=True,
    )
    session.add(product)
    await session.commit()

    order = await OrderRepository(session).create(
        customer_id=customer.id,
        items=[OrderItemInput(
            product_id=product.id,
            quantity=Decimal("2"),
            price_at_order=product.price,
        )],
        total=Decimal("70.00"),
        delivery_date=datetime.now(tz=UTC).date(),
    )
    payment = Payment(
        order_id=order.id,
        razorpay_link_id="plink_X",
        payment_link_url="https://rzp.io/l/X",
        status="pending",
    )
    session.add(payment)
    await session.commit()
    return customer, order


class TestSignature:
    async def test_invalid_signature_returns_401(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,  # noqa: ARG002 — fixture side-effect (state attach)
    ) -> None:
        body = _razorpay_event(
            event_id="evt_1", event_type="payment_link.paid",
            reference_id="PLT-99999", payment_id="pay_1",
        )
        response = await api_client_unauthed.post(
            "/webhook/razorpay",
            content=body,
            headers={"X-Razorpay-Signature": "bogus"},
        )
        assert response.status_code == 401

    async def test_missing_signature_returns_401(
        self, api_client_unauthed: httpx.AsyncClient,
    ) -> None:
        response = await api_client_unauthed.post(
            "/webhook/razorpay", content=b"{}",
        )
        assert response.status_code == 401


class TestEventRouting:
    async def test_ignores_unsubscribed_event_type(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
    ) -> None:
        body = _razorpay_event(
            event_id=f"evt_{uuid.uuid4()}",
            event_type="payment_link.cancelled",
            reference_id="PLT-99999",
            payment_id="pay_1",
        )
        secret = app_under_test.state.settings.razorpay_webhook_secret.get_secret_value()
        response = await api_client_unauthed.post(
            "/webhook/razorpay",
            content=body,
            headers={"X-Razorpay-Signature": _sign(body, secret)},
        )
        assert response.status_code == 200
        assert response.json() == {"ok": True}

    async def test_duplicate_event_id_is_noop(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        paid_order: tuple[Customer, Order],
    ) -> None:
        customer, order = paid_order
        event_id = f"evt_{uuid.uuid4()}"
        body = _razorpay_event(
            event_id=event_id,
            event_type="payment_link.paid",
            reference_id=order.id,
            payment_id="pay_dup_1",
        )
        secret = app_under_test.state.settings.razorpay_webhook_secret.get_secret_value()
        headers = {"X-Razorpay-Signature": _sign(body, secret)}

        first = await api_client_unauthed.post(
            "/webhook/razorpay", content=body, headers=headers,
        )
        assert first.status_code == 200
        second = await api_client_unauthed.post(
            "/webhook/razorpay", content=body, headers=headers,
        )
        assert second.status_code == 200
        # The payment should still be completed only once — customer sees
        # exactly one confirmation even on Razorpay retries. Filter to
        # this customer's chat id because `app_under_test.state.waha_client.sent`
        # accumulates across session-scoped fixture tests.
        expected_digits = "".join(c for c in customer.phone if c.isdigit())
        expected_chat = f"{expected_digits}@c.us"
        sent = app_under_test.state.waha_client.sent
        confirmation_count = sum(
            1 for chat_id, _ in sent if chat_id == expected_chat
        )
        assert confirmation_count == 1


class TestHappyPath:
    async def test_marks_paid_and_confirms_order_and_notifies(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        paid_order: tuple[Customer, Order],
        session: AsyncSession,
    ) -> None:
        customer, order = paid_order
        body = _razorpay_event(
            event_id=f"evt_{uuid.uuid4()}",
            event_type="payment_link.paid",
            reference_id=order.id,
            payment_id="pay_happy",
        )
        secret = app_under_test.state.settings.razorpay_webhook_secret.get_secret_value()
        pre_count = len(app_under_test.state.waha_client.sent)

        response = await api_client_unauthed.post(
            "/webhook/razorpay",
            content=body,
            headers={"X-Razorpay-Signature": _sign(body, secret)},
        )
        assert response.status_code == 200

        await session.refresh(order)
        assert order.status == "confirmed"

        sent = app_under_test.state.waha_client.sent
        assert len(sent) == pre_count + 1
        last_chat_id, last_text = sent[-1]
        expected_digits = "".join(c for c in customer.phone if c.isdigit())
        assert last_chat_id == f"{expected_digits}@c.us"
        assert order.id in last_text
        assert "confirmed" in last_text.lower()

    async def test_malformed_body_returns_200_after_verified_signature(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
    ) -> None:
        """Verified-sender + garbage payload → 200 (don't retry forever)."""
        body = b'{"event": "payment_link.paid"}'  # missing payload
        secret = app_under_test.state.settings.razorpay_webhook_secret.get_secret_value()
        response = await api_client_unauthed.post(
            "/webhook/razorpay",
            content=body,
            headers={"X-Razorpay-Signature": _sign(body, secret)},
        )
        assert response.status_code == 200
