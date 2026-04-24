"""Tests for `app.api.routes.staff_orders` (Phase 8)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import uuid4

import bcrypt
import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr

from app.db.models import Customer, Order, OrderItem, Product

if TYPE_CHECKING:
    from fastapi import FastAPI
    from sqlalchemy.ext.asyncio import AsyncSession


_STAFF_USER = "alice"
_STAFF_PASS = "alice-pw"


def _hash(password: str) -> str:
    return bcrypt.hashpw(
        password.encode("utf-8"), bcrypt.gensalt(rounds=4),
    ).decode("ascii")


@pytest.fixture(autouse=True)
def _staff_creds(
    app_under_test: FastAPI, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        app_under_test.state.settings,
        "staff_basic_auth_credentials",
        SecretStr(f"{_STAFF_USER}:{_hash(_STAFF_PASS)}"),
    )


@pytest_asyncio.fixture
async def staff_client(
    app_under_test: FastAPI,
) -> httpx.AsyncClient:
    """HTTP client with valid staff Basic auth pre-populated."""
    transport = httpx.ASGITransport(app=app_under_test)
    return httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
        auth=(_STAFF_USER, _STAFF_PASS),
    )


@pytest_asyncio.fixture
async def sample_order(session: AsyncSession) -> tuple[Customer, Product, Order]:
    """Seed a confirmed order with one item, delivery tomorrow."""
    customer = Customer(
        phone=f"+91{uuid4().hex[:10]}",
        name="Alice Customer",
        channel="whatsapp",
        acquisition_channel="whatsapp",
    )
    session.add(customer)
    product = Product(
        id=f"BAS-{uuid4().hex[:6]}",
        name="Sample Basil",
        unit="bunch",
        price=Decimal("40.00"),
        in_stock=True,
    )
    session.add(product)
    await session.flush()
    order_id = f"PLT-TEST-{uuid4().hex[:6]}"
    order = Order(
        id=order_id,
        customer_id=customer.id,
        total=Decimal("80.00"),
        status="confirmed",
        delivery_date=date.today() + timedelta(days=1),
        delivery_location="Flat 302, Siddhivinayak Heights, Baner, Pune 411045",
        created_at=datetime.now(tz=UTC),
    )
    session.add(order)
    session.add(OrderItem(
        order_id=order_id,
        product_id=product.id,
        quantity=Decimal("2.000"),
        price_at_order=Decimal("40.00"),
    ))
    await session.commit()
    return customer, product, order


class TestListOrdersByDate:
    async def test_requires_auth(
        self,
        api_client_unauthed: httpx.AsyncClient,
    ) -> None:
        response = await api_client_unauthed.get(
            "/staff/orders/by-date",
            params={"date": date.today().isoformat()},
        )
        assert response.status_code == 401
        assert response.headers.get("WWW-Authenticate", "").lower().startswith("basic")

    async def test_returns_orders_for_date(
        self,
        staff_client: httpx.AsyncClient,
        sample_order: tuple[Customer, Product, Order],
    ) -> None:
        _, _, order = sample_order
        async with staff_client:
            response = await staff_client.get(
                "/staff/orders/by-date",
                params={"date": order.delivery_date.isoformat()},
            )
        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        order_ids = [o["order_id"] for o in body["data"]["orders"]]
        assert order.id in order_ids
        listed = next(o for o in body["data"]["orders"] if o["order_id"] == order.id)
        assert listed["status"] == "confirmed"
        assert listed["customer_name"] == "Alice Customer"
        assert len(listed["items"]) == 1
        assert listed["items"][0]["product_name"] == "Sample Basil"
        assert listed["items"][0]["quantity"] == "2.000"
        assert listed["items"][0]["price_at_order"] == "40.00"

    async def test_filters_by_status(
        self,
        staff_client: httpx.AsyncClient,
        sample_order: tuple[Customer, Product, Order],
    ) -> None:
        _, _, order = sample_order
        async with staff_client:
            # statuses=packed excludes the confirmed order.
            response = await staff_client.get(
                "/staff/orders/by-date",
                params={
                    "date": order.delivery_date.isoformat(),
                    "statuses": "packed",
                },
            )
        assert response.status_code == 200
        body = response.json()
        assert order.id not in [o["order_id"] for o in body["data"]["orders"]]

    async def test_rejects_unknown_status(
        self,
        staff_client: httpx.AsyncClient,
    ) -> None:
        async with staff_client:
            response = await staff_client.get(
                "/staff/orders/by-date",
                params={
                    "date": date.today().isoformat(),
                    "statuses": "cancelled",
                },
            )
        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is False
        assert "cancelled" in body["error"]

    async def test_rejects_malformed_date(
        self,
        staff_client: httpx.AsyncClient,
    ) -> None:
        async with staff_client:
            response = await staff_client.get(
                "/staff/orders/by-date",
                params={"date": "not-a-date"},
            )
        # FastAPI's 422 from pydantic coercion — the frontend never sends this
        # but defensive test for the contract.
        assert response.status_code == 422


class TestGetOrderDetail:
    async def test_known_order(
        self,
        staff_client: httpx.AsyncClient,
        sample_order: tuple[Customer, Product, Order],
    ) -> None:
        _, _, order = sample_order
        async with staff_client:
            response = await staff_client.get(f"/staff/orders/{order.id}")
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["order_id"] == order.id
        assert data["customer_phone"].startswith("+91")
        assert len(data["items"]) == 1
        # Delivery location (added 2026-04-23, plan Addendum 4) must be
        # echoed verbatim so ops can read it on the packing slip.
        assert data["delivery_location"] == order.delivery_location
        # Gift-order fields (plan Addendum 5 Phase G2) appear in the
        # DTO even when the order is a self-order — False + nulls so
        # the frontend can render a uniform row.
        assert data["is_gift_order"] is False
        assert data["recipient_name"] is None
        assert data["recipient_phone"] is None

    async def test_unknown_order(
        self,
        staff_client: httpx.AsyncClient,
    ) -> None:
        async with staff_client:
            response = await staff_client.get("/staff/orders/PLT-DOESNT-EXIST")
        assert response.status_code == 200
        assert response.json() == {"ok": False, "error": "Order not found"}


class TestTransitionOrderStatus:
    async def test_confirmed_to_packed(
        self,
        staff_client: httpx.AsyncClient,
        sample_order: tuple[Customer, Product, Order],
    ) -> None:
        _, _, order = sample_order
        async with staff_client:
            response = await staff_client.patch(
                f"/staff/orders/{order.id}/status",
                json={"status": "packed"},
            )
        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        assert body["data"]["order_id"] == order.id
        assert body["data"]["status"] == "packed"
        assert body["data"]["previous_status"] == "confirmed"

    async def test_packed_to_delivered(
        self,
        session: AsyncSession,
        staff_client: httpx.AsyncClient,
        sample_order: tuple[Customer, Product, Order],
    ) -> None:
        _, _, order = sample_order
        order.status = "packed"
        await session.commit()
        async with staff_client:
            response = await staff_client.patch(
                f"/staff/orders/{order.id}/status",
                json={"status": "delivered"},
            )
        assert response.status_code == 200
        assert response.json()["data"]["status"] == "delivered"
        assert response.json()["data"]["previous_status"] == "packed"

    async def test_rejects_skipping_pack_step(
        self,
        staff_client: httpx.AsyncClient,
        sample_order: tuple[Customer, Product, Order],
    ) -> None:
        _, _, order = sample_order
        async with staff_client:
            response = await staff_client.patch(
                f"/staff/orders/{order.id}/status",
                json={"status": "delivered"},
            )
        body = response.json()
        assert body["ok"] is False
        assert "confirmed" in body["error"]

    async def test_rejects_unknown_target(
        self,
        staff_client: httpx.AsyncClient,
        sample_order: tuple[Customer, Product, Order],
    ) -> None:
        _, _, order = sample_order
        async with staff_client:
            response = await staff_client.patch(
                f"/staff/orders/{order.id}/status",
                json={"status": "cancelled"},
            )
        # Pydantic Literal rejection → 422 from FastAPI.
        assert response.status_code == 422

    async def test_unknown_order(
        self,
        staff_client: httpx.AsyncClient,
    ) -> None:
        async with staff_client:
            response = await staff_client.patch(
                "/staff/orders/PLT-NOPE/status",
                json={"status": "packed"},
            )
        assert response.json() == {"ok": False, "error": "Order not found"}

    async def test_requires_auth(
        self,
        api_client_unauthed: httpx.AsyncClient,
        sample_order: tuple[Customer, Product, Order],
    ) -> None:
        _, _, order = sample_order
        response = await api_client_unauthed.patch(
            f"/staff/orders/{order.id}/status",
            json={"status": "packed"},
        )
        assert response.status_code == 401
