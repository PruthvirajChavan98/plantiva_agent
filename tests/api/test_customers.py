"""Tests for `app.api.routes.customers` — CRM profile endpoint.

Phase 6 rewrite: the stub handler was replaced with one that reads
live ``customers.crm_*`` columns. Tests cover the four status buckets
(new / active / at_risk / churned) plus the 404 path for an unknown phone.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING
from urllib.parse import quote
from uuid import uuid4

from app.db.models import Customer

if TYPE_CHECKING:
    import httpx
    from sqlalchemy.ext.asyncio import AsyncSession


def _utc_days_ago(days: int) -> datetime:
    return datetime.now(tz=UTC) - timedelta(days=days)


class TestGetCustomerProfile:
    async def test_auth_required(
        self, api_client_unauthed: httpx.AsyncClient,
    ) -> None:
        response = await api_client_unauthed.get(
            f"/api/v1/customers/{quote('+919999999999', safe='')}/profile",
        )
        assert response.status_code == 401

    async def test_unknown_phone_returns_404(
        self, api_client: httpx.AsyncClient,
    ) -> None:
        phone = f"+91{uuid4().hex[:10]}"
        response = await api_client.get(
            f"/api/v1/customers/{quote(phone, safe='')}/profile",
        )
        assert response.status_code == 404

    async def test_new_customer_zero_orders(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
    ) -> None:
        phone = f"+91{uuid4().hex[:10]}"
        session.add(Customer(
            phone=phone, name="Zero Orders",
            channel="whatsapp", acquisition_channel="whatsapp",
        ))
        await session.commit()

        response = await api_client.get(
            f"/api/v1/customers/{quote(phone, safe='')}/profile",
        )
        assert response.status_code == 200
        data = response.json()["data"]
        assert data == {
            "is_returning": False,
            "name": "Zero Orders",
            "order_count": 0,
            "preferred_products": [],
            "days_since_last_order": None,
            "status": "new",  # server default
            "delivery_address": None,  # not set until first order
        }

    async def test_active_customer(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
    ) -> None:
        phone = f"+91{uuid4().hex[:10]}"
        customer = Customer(
            phone=phone, name="Active Ann",
            channel="whatsapp", acquisition_channel="whatsapp",
            order_count=5,
            lifetime_value=Decimal("400.00"),
            first_order_at=_utc_days_ago(30),
            last_order_at=_utc_days_ago(2),
            preferred_products=["PX-001", "PY-002"],
            crm_status="active",
        )
        session.add(customer)
        await session.commit()

        response = await api_client.get(
            f"/api/v1/customers/{quote(phone, safe='')}/profile",
        )
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["is_returning"] is True
        assert data["status"] == "active"
        assert data["order_count"] == 5
        assert data["preferred_products"] == ["PX-001", "PY-002"]
        # IST-calendar-day delta ≈ 2; allow 1-day wiggle for test runs
        # straddling an IST midnight.
        assert data["days_since_last_order"] in (1, 2, 3)

    async def test_at_risk_customer(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
    ) -> None:
        phone = f"+91{uuid4().hex[:10]}"
        session.add(Customer(
            phone=phone, name="Risky Raj",
            channel="whatsapp", acquisition_channel="whatsapp",
            order_count=4,
            lifetime_value=Decimal("320.00"),
            first_order_at=_utc_days_ago(60),
            last_order_at=_utc_days_ago(20),
            preferred_products=["PZ-003"],
            crm_status="at_risk",
        ))
        await session.commit()

        response = await api_client.get(
            f"/api/v1/customers/{quote(phone, safe='')}/profile",
        )
        data = response.json()["data"]
        assert data["status"] == "at_risk"
        assert data["days_since_last_order"] in (19, 20, 21)

    async def test_churned_customer(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
    ) -> None:
        phone = f"+91{uuid4().hex[:10]}"
        session.add(Customer(
            phone=phone, name="Lost Leela",
            channel="whatsapp", acquisition_channel="whatsapp",
            order_count=10,
            lifetime_value=Decimal("1000.00"),
            first_order_at=_utc_days_ago(200),
            last_order_at=_utc_days_ago(60),
            preferred_products=["PA-004", "PB-005", "PC-006"],
            crm_status="churned",
        ))
        await session.commit()

        response = await api_client.get(
            f"/api/v1/customers/{quote(phone, safe='')}/profile",
        )
        data = response.json()["data"]
        assert data["status"] == "churned"
        assert data["is_returning"] is True
        assert data["preferred_products"] == ["PA-004", "PB-005", "PC-006"]

    async def test_saved_delivery_address_surfaces_in_profile(
        self,
        session: AsyncSession,
        api_client: httpx.AsyncClient,
    ) -> None:
        """A customer with a saved delivery_address must surface it in the
        CRM profile so the order_agent can prefill the confirmation ask
        on repeat orders (plan Addendum 4).
        """
        phone = f"+91{uuid4().hex[:10]}"
        session.add(Customer(
            phone=phone, name="Regular",
            channel="whatsapp", acquisition_channel="whatsapp",
            delivery_address="Flat 4B, Pinecrest, Kothrud, Pune 411038",
        ))
        await session.commit()

        response = await api_client.get(
            f"/api/v1/customers/{quote(phone, safe='')}/profile",
        )
        data = response.json()["data"]
        assert data["delivery_address"] == "Flat 4B, Pinecrest, Kothrud, Pune 411038"
