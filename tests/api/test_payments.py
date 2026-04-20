"""Tests for `app.api.routes.payments` — link creation + status read.

Razorpay HTTP calls are mocked via monkeypatched `RazorpayClient` methods.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from urllib.parse import quote
from uuid import uuid4

import pytest
import pytest_asyncio

from app.db.models import Customer, Order, Product
from app.db.repositories import OrderRepository
from app.db.repositories.order import OrderItemInput
from app.services.razorpay_client import PaymentLinkResponse, RazorpayClient

if TYPE_CHECKING:
    import httpx
    from sqlalchemy.ext.asyncio import AsyncSession


@pytest_asyncio.fixture
async def customer(session: AsyncSession) -> Customer:
    c = Customer(
        phone=f"+91{uuid4().hex[:10]}",
        channel="whatsapp",
        acquisition_channel="whatsapp",
    )
    session.add(c)
    await session.commit()
    return c


@pytest_asyncio.fixture
async def product(session: AsyncSession) -> Product:
    p = Product(
        id=f"PPAY-{uuid4().hex[:6]}",
        name="Test Spinach",
        unit="bunch",
        price=Decimal("35.00"),
        in_stock=True,
    )
    session.add(p)
    await session.commit()
    return p


@pytest_asyncio.fixture
async def pending_order(
    session: AsyncSession, customer: Customer, product: Product,
) -> Order:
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
    await session.commit()
    return order


class TestCreatePaymentLink:
    async def test_no_pending_order_returns_err(
        self, api_client: httpx.AsyncClient, customer: Customer,
    ) -> None:
        response = await api_client.post(
            "/api/v1/payments/links",
            json={"phone": customer.phone},
        )
        assert response.json() == {"ok": False, "error": "No pending order"}

    async def test_unknown_customer_returns_err(
        self, api_client: httpx.AsyncClient,
    ) -> None:
        response = await api_client.post(
            "/api/v1/payments/links",
            json={"phone": f"+91{uuid4().hex[:10]}"},
        )
        assert response.json() == {"ok": False, "error": "No pending order"}

    async def test_creates_and_persists(
        self,
        api_client: httpx.AsyncClient,
        customer: Customer,
        pending_order: Order,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def fake_create(
            self: RazorpayClient,
            *,
            amount_paise: int,
            reference_id: str,
            description: str,  # noqa: ARG001
            customer_phone: str,  # noqa: ARG001
            notes: dict[str, str] | None = None,  # noqa: ARG001
        ) -> PaymentLinkResponse:
            return PaymentLinkResponse(
                id="plink_TEST",
                short_url="https://rzp.io/l/TEST",
                status="created",
                amount=amount_paise,
                currency="INR",
                reference_id=reference_id,
                created_at=1_700_000_000,
            )

        monkeypatch.setattr(RazorpayClient, "create_payment_link", fake_create)

        response = await api_client.post(
            "/api/v1/payments/links",
            json={"phone": customer.phone},
        )
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["link_id"] == "plink_TEST"
        assert data["short_url"] == "https://rzp.io/l/TEST"
        assert data["order_id"] == pending_order.id
        assert data["amount_paise"] == 7000  # 70.00 INR → 7000 paise


class TestGetPaymentStatus:
    async def test_unknown_order(
        self, api_client: httpx.AsyncClient, customer: Customer,
    ) -> None:
        response = await api_client.get(
            f"/api/v1/payments/PLT-99999/status?phone={quote(customer.phone, safe='')}",
        )
        assert response.json() == {"ok": False, "error": "Payment not found"}

    async def test_returns_pending_status(
        self,
        api_client: httpx.AsyncClient,
        customer: Customer,
        pending_order: Order,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def fake_create(
            self: RazorpayClient,
            *,
            amount_paise: int,
            reference_id: str,
            description: str,  # noqa: ARG001
            customer_phone: str,  # noqa: ARG001
            notes: dict[str, str] | None = None,  # noqa: ARG001
        ) -> PaymentLinkResponse:
            return PaymentLinkResponse(
                id="plink_XYZ",
                short_url="https://rzp.io/l/XYZ",
                status="created",
                amount=amount_paise,
                currency="INR",
                reference_id=reference_id,
                created_at=0,
            )

        monkeypatch.setattr(RazorpayClient, "create_payment_link", fake_create)

        # Create link first so payments row exists.
        await api_client.post(
            "/api/v1/payments/links",
            json={"phone": customer.phone},
        )

        response = await api_client.get(
            f"/api/v1/payments/{pending_order.id}/status"
            f"?phone={quote(customer.phone, safe='')}",
        )
        data = response.json()["data"]
        assert data["order_id"] == pending_order.id
        assert data["status"] == "pending"
        assert data["razorpay_payment_id"] is None
        assert data["paid_at"] is None
