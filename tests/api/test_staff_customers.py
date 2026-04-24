"""Tests for `app.api.routes.staff_customers` (Phase 8).

Covers pagination, CRM-status filter, sort whitelist, UUID validation
on the drill-down route, and auth gating.
"""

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

from app.db.models import Customer, Order

if TYPE_CHECKING:
    from fastapi import FastAPI
    from sqlalchemy.ext.asyncio import AsyncSession


_USER = "ops"
_PASS = "ops-pw"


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
        SecretStr(f"{_USER}:{_hash(_PASS)}"),
    )


@pytest_asyncio.fixture
async def staff_client(app_under_test: FastAPI) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app_under_test)
    return httpx.AsyncClient(
        transport=transport, base_url="http://test", auth=(_USER, _PASS),
    )


@pytest_asyncio.fixture
async def seeded_customers(session: AsyncSession) -> list[Customer]:
    """Three customers with distinct CRM statuses + LTV."""
    now = datetime.now(tz=UTC)
    customers = [
        Customer(
            phone=f"+91{uuid4().hex[:10]}",
            name=f"Alice-{uuid4().hex[:4]}",
            channel="whatsapp",
            acquisition_channel="whatsapp",
            order_count=5,
            lifetime_value=Decimal("1200.00"),
            last_order_at=now,
            crm_status="active",
        ),
        Customer(
            phone=f"+91{uuid4().hex[:10]}",
            name=f"Bob-{uuid4().hex[:4]}",
            channel="widget",
            acquisition_channel="widget",
            order_count=2,
            lifetime_value=Decimal("300.00"),
            last_order_at=now - timedelta(days=20),
            crm_status="at_risk",
        ),
        Customer(
            phone=f"+91{uuid4().hex[:10]}",
            name=f"Carol-{uuid4().hex[:4]}",
            channel="widget",
            acquisition_channel="widget",
            order_count=0,
            lifetime_value=Decimal("0.00"),
            last_order_at=None,
            crm_status="new",
        ),
    ]
    for c in customers:
        session.add(c)
    await session.commit()
    return customers


class TestListCustomers:
    async def test_requires_auth(
        self, api_client_unauthed: httpx.AsyncClient,
    ) -> None:
        response = await api_client_unauthed.get("/staff/customers")
        assert response.status_code == 401

    async def test_returns_seeded_rows(
        self,
        staff_client: httpx.AsyncClient,
        seeded_customers: list[Customer],  # noqa: ARG002
    ) -> None:
        async with staff_client:
            response = await staff_client.get(
                "/staff/customers", params={"page": 1, "page_size": 200},
            )
        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        assert body["data"]["total"] >= 3
        assert len(body["data"]["rows"]) >= 3

    async def test_filters_by_crm_status(
        self,
        staff_client: httpx.AsyncClient,
        seeded_customers: list[Customer],
    ) -> None:
        bob = next(c for c in seeded_customers if c.crm_status == "at_risk")
        async with staff_client:
            response = await staff_client.get(
                "/staff/customers",
                params={"status": "at_risk", "page_size": 200},
            )
        body = response.json()
        ids = [row["id"] for row in body["data"]["rows"]]
        assert str(bob.id) in ids
        # No active customers should leak into the at_risk page.
        statuses = {row["crm_status"] for row in body["data"]["rows"]}
        assert statuses == {"at_risk"}

    async def test_status_all_is_no_filter(
        self,
        staff_client: httpx.AsyncClient,
        seeded_customers: list[Customer],
    ) -> None:
        seeded_ids = {str(c.id) for c in seeded_customers}
        # Walk pages until we've seen all seeded rows; prior test runs
        # may have left enough customers that one page can't hold them.
        async with staff_client:
            seen: dict[str, str] = {}
            page = 1
            while page <= 20:
                response = await staff_client.get(
                    "/staff/customers",
                    params={"status": "all", "page": page, "page_size": 200},
                )
                body = response.json()
                for row in body["data"]["rows"]:
                    if row["id"] in seeded_ids:
                        seen[row["id"]] = row["crm_status"]
                if seen.keys() >= seeded_ids:
                    break
                if len(body["data"]["rows"]) == 0:
                    break
                page += 1
        assert seen.keys() == seeded_ids
        assert set(seen.values()) == {"active", "at_risk", "new"}

    async def test_rejects_unknown_status(
        self,
        staff_client: httpx.AsyncClient,
    ) -> None:
        async with staff_client:
            response = await staff_client.get(
                "/staff/customers", params={"status": "prospect"},
            )
        body = response.json()
        assert body["ok"] is False
        assert "prospect" in body["error"]

    async def test_rejects_unknown_sort_key(
        self,
        staff_client: httpx.AsyncClient,
    ) -> None:
        async with staff_client:
            # SQLi-style attack string — whitelist rejects it cleanly.
            response = await staff_client.get(
                "/staff/customers",
                params={"sort": "name; DROP TABLE customers"},
            )
        assert response.json()["ok"] is False
        assert "sort" in response.json()["error"]

    async def test_sort_ltv_desc(
        self,
        staff_client: httpx.AsyncClient,
        seeded_customers: list[Customer],  # noqa: ARG002
    ) -> None:
        async with staff_client:
            response = await staff_client.get(
                "/staff/customers",
                params={"sort": "ltv_desc", "page_size": 200},
            )
        rows = response.json()["data"]["rows"]
        ltvs = [Decimal(row["lifetime_value"]) for row in rows]
        assert ltvs == sorted(ltvs, reverse=True)

    async def test_page_size_hard_cap(
        self,
        staff_client: httpx.AsyncClient,
    ) -> None:
        async with staff_client:
            response = await staff_client.get(
                "/staff/customers", params={"page_size": 500},
            )
        # FastAPI's Query(le=200) rejects at the transport layer → 422.
        assert response.status_code == 422


class TestGetCustomerDetail:
    async def test_returns_customer_with_orders(
        self,
        session: AsyncSession,
        staff_client: httpx.AsyncClient,
        seeded_customers: list[Customer],
    ) -> None:
        alice = seeded_customers[0]
        order_id = f"PLT-CUST-{uuid4().hex[:6]}"
        session.add(Order(
            id=order_id,
            customer_id=alice.id,
            total=Decimal("75.00"),
            status="delivered",
            delivery_date=date.today(),
            created_at=datetime.now(tz=UTC),
        ))
        await session.commit()
        async with staff_client:
            response = await staff_client.get(f"/staff/customers/{alice.id}")
        body = response.json()
        assert body["ok"] is True
        assert body["data"]["id"] == str(alice.id)
        assert any(o["order_id"] == order_id for o in body["data"]["orders"])

    async def test_unknown_uuid_returns_envelope(
        self,
        staff_client: httpx.AsyncClient,
    ) -> None:
        async with staff_client:
            response = await staff_client.get(
                f"/staff/customers/{uuid4()}",
            )
        assert response.json() == {"ok": False, "error": "Customer not found"}

    async def test_malformed_uuid_returns_envelope(
        self,
        staff_client: httpx.AsyncClient,
    ) -> None:
        async with staff_client:
            response = await staff_client.get("/staff/customers/not-a-uuid")
        # Defensive UUID parse — ErrEnvelope, never 500.
        assert response.json() == {"ok": False, "error": "Customer not found"}

    async def test_requires_auth(
        self,
        api_client_unauthed: httpx.AsyncClient,
        seeded_customers: list[Customer],
    ) -> None:
        response = await api_client_unauthed.get(
            f"/staff/customers/{seeded_customers[0].id}",
        )
        assert response.status_code == 401
