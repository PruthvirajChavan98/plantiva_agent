"""Tests for `app.api.routes.catalog` — products + delivery-info endpoints."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import uuid4

from app.db.models import Product

if TYPE_CHECKING:
    import httpx
    from sqlalchemy.ext.asyncio import AsyncSession


class TestGetProducts:
    async def test_auth_required(self, api_client_unauthed: httpx.AsyncClient) -> None:
        response = await api_client_unauthed.get("/api/v1/catalog/products")
        assert response.status_code == 401

    async def test_in_stock_only_filter(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
    ) -> None:
        suffix = uuid4().hex[:6]
        session.add_all([
            Product(
                id=f"PCAT-IN-{suffix}",
                name="In stock",
                unit="kg",
                price=Decimal("12.34"),
                in_stock=True,
            ),
            Product(
                id=f"PCAT-OUT-{suffix}",
                name="Out",
                unit="kg",
                price=Decimal("10.00"),
                in_stock=False,
            ),
        ])
        await session.commit()

        response = await api_client.get("/api/v1/catalog/products?in_stock_only=true")
        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        ids = {p["id"] for p in body["data"]}
        assert f"PCAT-IN-{suffix}" in ids
        assert f"PCAT-OUT-{suffix}" not in ids

    async def test_include_all_when_flag_false(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
    ) -> None:
        suffix = uuid4().hex[:6]
        session.add_all([
            Product(
                id=f"PCAT-ALL-IN-{suffix}",
                name="In",
                unit="kg",
                price=Decimal("5.00"),
                in_stock=True,
            ),
            Product(
                id=f"PCAT-ALL-OUT-{suffix}",
                name="Out",
                unit="kg",
                price=Decimal("5.00"),
                in_stock=False,
            ),
        ])
        await session.commit()

        response = await api_client.get("/api/v1/catalog/products?in_stock_only=false")
        assert response.status_code == 200
        ids = {p["id"] for p in response.json()["data"]}
        assert {f"PCAT-ALL-IN-{suffix}", f"PCAT-ALL-OUT-{suffix}"}.issubset(ids)

    async def test_price_is_two_decimal_string(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
    ) -> None:
        suffix = uuid4().hex[:6]
        session.add(
            Product(
                id=f"PCAT-PRICE-{suffix}",
                name="Priced",
                unit="kg",
                price=Decimal("123.45"),
                in_stock=True,
            ),
        )
        await session.commit()

        response = await api_client.get("/api/v1/catalog/products")
        entry = next(
            p for p in response.json()["data"] if p["id"] == f"PCAT-PRICE-{suffix}"
        )
        assert entry["price"] == "123.45"  # string, not float


class TestGetDeliveryInfo:
    async def test_auth_required(self, api_client_unauthed: httpx.AsyncClient) -> None:
        response = await api_client_unauthed.get("/api/v1/catalog/delivery-info")
        assert response.status_code == 401

    async def test_returns_canonical_shape(self, api_client: httpx.AsyncClient) -> None:
        response = await api_client.get("/api/v1/catalog/delivery-info")
        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        data = body["data"]
        assert data["cutoff_ist"] == "20:00"
        assert data["window_ist"] == "07:00-10:00"
        assert data["no_sunday_delivery"] is True
        assert data["area"] == "Pune"
