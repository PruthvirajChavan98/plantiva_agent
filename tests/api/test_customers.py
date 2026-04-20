"""Tests for `app.api.routes.customers` — CRM profile endpoint."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import quote
from uuid import uuid4

from app.db.models import Customer

if TYPE_CHECKING:
    import httpx
    from sqlalchemy.ext.asyncio import AsyncSession


class TestGetCustomerProfile:
    async def test_auth_required(self, api_client_unauthed: httpx.AsyncClient) -> None:
        response = await api_client_unauthed.get(
            f"/api/v1/customers/{quote('+919999999999', safe='')}/profile",
        )
        assert response.status_code == 401

    async def test_unknown_phone_returns_first_time_stub(
        self, api_client: httpx.AsyncClient,
    ) -> None:
        phone = f"+91{uuid4().hex[:10]}"
        response = await api_client.get(
            f"/api/v1/customers/{quote(phone, safe='')}/profile",
        )
        assert response.status_code == 200
        data = response.json()["data"]
        assert data == {
            "is_returning": False,
            "name": None,
            "order_count": 0,
            "preferred_products": [],
            "days_since_last_order": None,
        }

    async def test_known_customer_name_surfaces(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
    ) -> None:
        phone = f"+91{uuid4().hex[:10]}"
        session.add(
            Customer(
                phone=phone,
                name="Ada Lovelace",
                channel="whatsapp",
                acquisition_channel="whatsapp",
            ),
        )
        await session.commit()

        response = await api_client.get(
            f"/api/v1/customers/{quote(phone, safe='')}/profile",
        )
        data = response.json()["data"]
        # Phase 2 stub: is_returning stays False even for known customers.
        assert data["name"] == "Ada Lovelace"
        assert data["is_returning"] is False
        assert data["order_count"] == 0
