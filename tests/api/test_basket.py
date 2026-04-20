"""Tests for `app.api.routes.basket` — GET/POST/DELETE basket endpoints."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING
from urllib.parse import quote
from uuid import uuid4

import pytest_asyncio

from app.db.models import Customer, Product
from app.db.repositories import BasketRepository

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
        id=f"PBASK-{uuid4().hex[:6]}",
        name="Test Lettuce",
        unit="head",
        price=Decimal("60.00"),
        in_stock=True,
    )
    session.add(p)
    await session.commit()
    return p


def _url(phone: str, suffix: str = "") -> str:
    return f"/api/v1/basket/{quote(phone, safe='')}{suffix}"


class TestViewBasket:
    async def test_auth_required(self, api_client_unauthed: httpx.AsyncClient) -> None:
        response = await api_client_unauthed.get(_url("+919999999999"))
        assert response.status_code == 401

    async def test_unknown_customer_returns_empty(
        self, api_client: httpx.AsyncClient,
    ) -> None:
        response = await api_client.get(_url(f"+91{uuid4().hex[:10]}"))
        assert response.status_code == 200
        body = response.json()
        assert body == {"ok": True, "data": {"items": [], "total": "0.00"}}

    async def test_populated_basket(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
        customer: Customer,
        product: Product,
    ) -> None:
        await BasketRepository(session).add_or_increment(customer.id, product.id, Decimal("2"))
        await session.commit()

        response = await api_client.get(_url(customer.phone))
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["total"] == "120.00"
        assert len(data["items"]) == 1
        assert data["items"][0]["product_id"] == product.id
        assert data["items"][0]["subtotal"] == "120.00"


class TestAddBasketItem:
    async def test_auth_required(self, api_client_unauthed: httpx.AsyncClient) -> None:
        response = await api_client_unauthed.post(
            _url("+919999999999", "/items"),
            json={"product_id": "X", "quantity": "1", "channel": "whatsapp"},
        )
        assert response.status_code == 401

    async def test_invalid_quantity_rejected(
        self, api_client: httpx.AsyncClient, product: Product,
    ) -> None:
        response = await api_client.post(
            _url(f"+91{uuid4().hex[:10]}", "/items"),
            json={"product_id": product.id, "quantity": "not-a-number", "channel": "whatsapp"},
        )
        assert response.status_code == 200
        assert response.json() == {
            "ok": False, "error": "Invalid quantity: 'not-a-number'",
        }

    async def test_zero_quantity_rejected(
        self, api_client: httpx.AsyncClient, product: Product,
    ) -> None:
        response = await api_client.post(
            _url(f"+91{uuid4().hex[:10]}", "/items"),
            json={"product_id": product.id, "quantity": "0", "channel": "whatsapp"},
        )
        assert response.json() == {"ok": False, "error": "Quantity must be positive"}

    async def test_unknown_product_rejected(self, api_client: httpx.AsyncClient) -> None:
        response = await api_client.post(
            _url(f"+91{uuid4().hex[:10]}", "/items"),
            json={"product_id": "DOES-NOT-EXIST", "quantity": "1", "channel": "whatsapp"},
        )
        body = response.json()
        assert body["ok"] is False
        assert "not found" in body["error"].lower()

    async def test_out_of_stock_rejected(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
    ) -> None:
        suffix = uuid4().hex[:6]
        oos = Product(
            id=f"POOS-{suffix}",
            name="Sold Out",
            unit="kg",
            price=Decimal("10.00"),
            in_stock=False,
        )
        session.add(oos)
        await session.commit()

        response = await api_client.post(
            _url(f"+91{uuid4().hex[:10]}", "/items"),
            json={"product_id": oos.id, "quantity": "1", "channel": "whatsapp"},
        )
        body = response.json()
        assert body["ok"] is False
        assert "out of stock" in body["error"].lower()

    async def test_add_new_customer_upserts(
        self, api_client: httpx.AsyncClient, product: Product,
    ) -> None:
        phone = f"+91{uuid4().hex[:10]}"
        response = await api_client.post(
            _url(phone, "/items"),
            json={"product_id": product.id, "quantity": "3", "channel": "whatsapp"},
        )
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["product_id"] == product.id
        assert data["added_quantity"] == "3"
        assert data["product_name"] == product.name


class TestRemoveBasketItem:
    async def test_remove_existing(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
        customer: Customer,
        product: Product,
    ) -> None:
        await BasketRepository(session).add_or_increment(customer.id, product.id, Decimal("1"))
        await session.commit()

        response = await api_client.delete(_url(customer.phone, f"/items/{product.id}"))
        assert response.status_code == 200
        assert response.json() == {
            "ok": True, "data": {"product_id": product.id, "removed": True},
        }

    async def test_remove_unknown_customer_is_ok(self, api_client: httpx.AsyncClient) -> None:
        phone = f"+91{uuid4().hex[:10]}"
        response = await api_client.delete(_url(phone, "/items/UNKNOWN"))
        assert response.status_code == 200
        assert response.json()["data"]["removed"] is False


class TestClearBasket:
    async def test_clear_populated(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
        customer: Customer,
        product: Product,
    ) -> None:
        await BasketRepository(session).add_or_increment(customer.id, product.id, Decimal("1"))
        await session.commit()

        response = await api_client.delete(_url(customer.phone))
        assert response.status_code == 200
        assert response.json()["data"]["cleared"] is True
