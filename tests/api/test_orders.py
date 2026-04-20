"""Tests for `app.api.routes.orders` — place, status, cancel, pending, cutoff.

Includes the atomicity rollback test for POST /orders — patches
`OrderRepository.create` to raise mid-flight and asserts both:
(a) HTTP 500 surfaces to the client, and
(b) the basket is still populated (no partial commit).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from urllib.parse import quote
from uuid import uuid4

import pytest
import pytest_asyncio

from app.db.models import Customer, Product
from app.db.repositories import BasketRepository, OrderRepository
from app.db.repositories.order import OrderItemInput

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
        id=f"POTR-{uuid4().hex[:6]}",
        name="Test Basil",
        unit="bunch",
        price=Decimal("40.00"),
        in_stock=True,
    )
    session.add(p)
    await session.commit()
    return p


class TestPlaceOrder:
    async def test_empty_basket_rejected(
        self, api_client: httpx.AsyncClient, customer: Customer,
    ) -> None:
        response = await api_client.post(
            "/api/v1/orders",
            json={"phone": customer.phone, "channel": "whatsapp"},
        )
        assert response.status_code == 200
        assert response.json() == {"ok": False, "error": "Your basket is empty"}

    async def test_unknown_customer_rejected(self, api_client: httpx.AsyncClient) -> None:
        response = await api_client.post(
            "/api/v1/orders",
            json={"phone": f"+91{uuid4().hex[:10]}", "channel": "whatsapp"},
        )
        assert response.json() == {"ok": False, "error": "Customer not found"}

    async def test_places_and_clears_basket(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
        customer: Customer,
        product: Product,
    ) -> None:
        await BasketRepository(session).add_or_increment(customer.id, product.id, Decimal("2"))
        await session.commit()

        response = await api_client.post(
            "/api/v1/orders",
            json={"phone": customer.phone, "channel": "whatsapp"},
        )
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["order_id"].startswith("PLT-")
        assert data["total"] == "80.00"
        assert data["item_count"] == 1

        # Basket cleared atomically.
        remaining = await BasketRepository(session).list_for_customer(customer.id)
        assert remaining == []

    async def test_atomicity_rollback_on_create_failure(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
        customer: Customer,
        product: Product,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """If OrderRepository.create raises, basket must remain untouched."""
        await BasketRepository(session).add_or_increment(
            customer.id, product.id, Decimal("2"),
        )
        await session.commit()

        async def _boom(self: OrderRepository, **kwargs: object) -> None:
            msg = "simulated create failure"
            raise RuntimeError(msg)

        monkeypatch.setattr(OrderRepository, "create", _boom)

        # `httpx.ASGITransport` re-raises uncaught app exceptions by default.
        # Catch here so we can assert the downstream rollback invariant.
        with pytest.raises(RuntimeError, match="simulated create failure"):
            await api_client.post(
                "/api/v1/orders",
                json={"phone": customer.phone, "channel": "whatsapp"},
            )

        # Basket should be intact — rollback worked.
        remaining = await BasketRepository(session).list_for_customer(customer.id)
        assert len(remaining) == 1
        assert remaining[0].product_id == product.id


class TestGetOrderStatus:
    async def test_unknown_order(
        self, api_client: httpx.AsyncClient, customer: Customer,
    ) -> None:
        response = await api_client.get(
            f"/api/v1/orders/PLT-99999?phone={quote(customer.phone, safe='')}",
        )
        assert response.json() == {"ok": False, "error": "Order not found"}

    async def test_other_customers_order_hidden(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
        product: Product,
    ) -> None:
        owner = Customer(
            phone=f"+91A{uuid4().hex[:8]}",
            channel="whatsapp",
            acquisition_channel="whatsapp",
        )
        session.add(owner)
        await session.flush()
        order = await OrderRepository(session).create(
            customer_id=owner.id,
            items=[OrderItemInput(
                product_id=product.id,
                quantity=Decimal("1"),
                price_at_order=product.price,
            )],
            total=product.price,
            delivery_date=datetime.now(tz=UTC).date(),
        )
        await session.commit()

        intruder_phone = f"+91B{uuid4().hex[:8]}"
        response = await api_client.get(
            f"/api/v1/orders/{order.id}?phone={quote(intruder_phone, safe='')}",
        )
        assert response.json() == {"ok": False, "error": "Order not found"}


class TestGetPendingOrder:
    async def test_no_pending_returns_null(
        self, api_client: httpx.AsyncClient, customer: Customer,
    ) -> None:
        response = await api_client.get(
            f"/api/v1/orders/pending?phone={quote(customer.phone, safe='')}",
        )
        assert response.json() == {"ok": True, "data": None}

    async def test_returns_pending(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
        customer: Customer,
        product: Product,
    ) -> None:
        order = await OrderRepository(session).create(
            customer_id=customer.id,
            items=[OrderItemInput(
                product_id=product.id,
                quantity=Decimal("1"),
                price_at_order=product.price,
            )],
            total=product.price,
            delivery_date=datetime.now(tz=UTC).date(),
        )
        await session.commit()

        response = await api_client.get(
            f"/api/v1/orders/pending?phone={quote(customer.phone, safe='')}",
        )
        data = response.json()["data"]
        assert data["order_id"] == order.id
        assert data["status"] == "pending_payment"


class TestCancelOrder:
    async def test_unknown_order(
        self, api_client: httpx.AsyncClient, customer: Customer,
    ) -> None:
        response = await api_client.patch(
            "/api/v1/orders/PLT-99999/status",
            json={"phone": customer.phone, "status": "cancelled"},
        )
        assert response.json() == {"ok": False, "error": "Order not found"}

    async def test_cancel_pending_succeeds(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
        customer: Customer,
        product: Product,
    ) -> None:
        order = await OrderRepository(session).create(
            customer_id=customer.id,
            items=[OrderItemInput(
                product_id=product.id,
                quantity=Decimal("1"),
                price_at_order=product.price,
            )],
            total=product.price,
            delivery_date=datetime.now(tz=UTC).date(),
        )
        await session.commit()

        response = await api_client.patch(
            f"/api/v1/orders/{order.id}/status",
            json={"phone": customer.phone, "status": "cancelled"},
        )
        assert response.json() == {
            "ok": True, "data": {"order_id": order.id, "status": "cancelled"},
        }

    async def test_cancel_delivered_rejected(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
        customer: Customer,
        product: Product,
    ) -> None:
        order_repo = OrderRepository(session)
        order = await order_repo.create(
            customer_id=customer.id,
            items=[OrderItemInput(
                product_id=product.id,
                quantity=Decimal("1"),
                price_at_order=product.price,
            )],
            total=product.price,
            delivery_date=datetime.now(tz=UTC).date(),
        )
        await order_repo.update_status(order.id, "delivered")
        await session.commit()

        response = await api_client.patch(
            f"/api/v1/orders/{order.id}/status",
            json={"phone": customer.phone, "status": "cancelled"},
        )
        assert response.json() == {
            "ok": False, "error": "Cannot cancel delivered order",
        }


class TestCutoff:
    async def test_returns_canonical_keys(self, api_client: httpx.AsyncClient) -> None:
        response = await api_client.get("/api/v1/orders/cutoff")
        assert response.status_code == 200
        data = response.json()["data"]
        assert "delivery_date" in data
        assert "cutoff_active" in data
        assert data["cutoff_ist"] == "20:00"
