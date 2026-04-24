"""End-to-end CRM: seed orders → recompute → profile API → reengagement → dedup.

Touches real Postgres + Redis. WAHA is the app_under_test stub. Groq
is NOT touched — this test exercises the write/read CRM surface, not
the graph.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING
from urllib.parse import quote

import pytest_asyncio
from sqlalchemy import update

from app.db.models import Customer, Order, Product
from app.db.repositories.order import OrderItemInput, OrderRepository
from app.services.crm import run_crm_recompute
from app.services.reengagement import run_reengagement_job

if TYPE_CHECKING:
    import httpx
    from fastapi import FastAPI
    from sqlalchemy.ext.asyncio import AsyncSession


@pytest_asyncio.fixture
async def world(
    session: AsyncSession,
) -> tuple[Customer, Customer, Product]:
    """One active, one at_risk customer."""
    product = Product(
        id=f"PCRMF-{uuid.uuid4().hex[:6]}",
        name="Flow Spinach",
        unit="bunch",
        price=Decimal("45.00"),
        in_stock=True,
    )
    session.add(product)

    active = Customer(
        phone=f"+91{uuid.uuid4().int % 10**10:010d}",
        channel="whatsapp", acquisition_channel="whatsapp",
    )
    at_risk = Customer(
        phone=f"+91{uuid.uuid4().int % 10**10:010d}",
        channel="whatsapp", acquisition_channel="whatsapp",
    )
    session.add_all([active, at_risk])
    await session.commit()

    today = datetime.now(tz=UTC).date()
    repo = OrderRepository(session)
    for customer, days_back in ((active, 2), (at_risk, 20)):
        for i in range(3):
            order = await repo.create(
                customer_id=customer.id,
                items=[OrderItemInput(
                    product_id=product.id,
                    quantity=Decimal("1"),
                    price_at_order=product.price,
                )],
                total=Decimal("45.00"),
                delivery_date=today,
            )
            created_utc = datetime.now(tz=UTC) - timedelta(days=days_back + i)
            await session.execute(
                update(Order).where(Order.id == order.id)
                .values(created_at=created_utc),
            )
    await session.commit()
    return active, at_risk, product


async def test_recompute_to_profile_to_reengagement_to_dedup(
    integration_app: FastAPI,
    api_client: httpx.AsyncClient,
    session: AsyncSession,
    world: tuple[Customer, Customer, Product],
) -> None:
    active, at_risk, _ = world

    # 1. Run CRM recompute — status + denormals written.
    recompute_result = await run_crm_recompute(integration_app)
    assert recompute_result.customers_scanned >= 2
    for customer in (active, at_risk):
        await session.refresh(customer)
    assert active.crm_status == "active"
    assert at_risk.crm_status == "at_risk"

    # 2. Profile API returns live CRM — hit both customers.
    for customer, expected_status in (
        (active, "active"), (at_risk, "at_risk"),
    ):
        response = await api_client.get(
            f"/api/v1/customers/{quote(customer.phone, safe='')}/profile",
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["status"] == expected_status
        assert data["is_returning"] is True
        assert data["order_count"] == 3

    # 3. Reengagement job targets only the at_risk customer.
    pre_sends = len(integration_app.state.waha_client.sent)
    first = await run_reengagement_job(integration_app)
    assert first.sent >= 1

    waha = integration_app.state.waha_client
    at_risk_chat = (
        "".join(c for c in at_risk.phone if c.isdigit()) + "@c.us"
    )
    active_chat = (
        "".join(c for c in active.phone if c.isdigit()) + "@c.us"
    )
    new_sends = waha.sent[pre_sends:]
    chats_hit = {chat for chat, _ in new_sends}
    assert at_risk_chat in chats_hit
    assert active_chat not in chats_hit

    # 4. Dedup — second run hits zero sends for the same at-risk cohort.
    second = await run_reengagement_job(integration_app)
    assert second.skipped_dedup == second.targeted
    assert second.sent == 0
