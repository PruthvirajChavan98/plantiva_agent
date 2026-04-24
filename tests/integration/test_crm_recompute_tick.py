"""Integration: seed 3 customers with mixed histories + double-run recompute."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest_asyncio
from sqlalchemy import update

from app.db.models import Customer, Order, Product
from app.db.repositories.order import OrderItemInput, OrderRepository
from app.services.crm import run_crm_recompute

if TYPE_CHECKING:
    from fastapi import FastAPI
    from sqlalchemy.ext.asyncio import AsyncSession


@pytest_asyncio.fixture
async def crm_world(
    session: AsyncSession,
) -> tuple[Customer, Customer, Customer, Product]:
    """Active, at_risk, churned customers + a shared product."""
    product = Product(
        id=f"PCRMI-{uuid.uuid4().hex[:6]}",
        name="Integration Spinach",
        unit="bunch",
        price=Decimal("50.00"),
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
    churned = Customer(
        phone=f"+91{uuid.uuid4().int % 10**10:010d}",
        channel="whatsapp", acquisition_channel="whatsapp",
    )
    session.add_all([active, at_risk, churned])
    await session.commit()

    today = datetime.now(tz=UTC).date()
    repo = OrderRepository(session)
    for customer, days_back in (
        (active, 2),
        (at_risk, 20),
        (churned, 50),
    ):
        for i in range(3):
            order = await repo.create(
                customer_id=customer.id,
                items=[OrderItemInput(
                    product_id=product.id,
                    quantity=Decimal("1"),
                    price_at_order=product.price,
                )],
                total=Decimal("50.00"),
                delivery_date=today,
            )
            created_utc = datetime.now(tz=UTC) - timedelta(days=days_back + i)
            await session.execute(
                update(Order)
                .where(Order.id == order.id)
                .values(created_at=created_utc),
            )
    await session.commit()
    return active, at_risk, churned, product


async def test_end_to_end_recompute_labels_each_bucket(
    integration_app: FastAPI,
    session: AsyncSession,
    crm_world: tuple[Customer, Customer, Customer, Product],
) -> None:
    active, at_risk, churned, _ = crm_world

    result_1 = await run_crm_recompute(integration_app)
    assert result_1.customers_scanned >= 3

    for customer in (active, at_risk, churned):
        await session.refresh(customer)

    assert active.crm_status == "active"
    assert at_risk.crm_status == "at_risk"
    assert churned.crm_status == "churned"

    snapshot = {
        c.id: (c.crm_status, c.order_count, c.preferred_products)
        for c in (active, at_risk, churned)
    }

    # Second run is a no-op at the semantic level — statuses unchanged.
    result_2 = await run_crm_recompute(integration_app)
    assert result_2.customers_scanned == result_1.customers_scanned

    for customer in (active, at_risk, churned):
        await session.refresh(customer)
        status, order_count, preferred = snapshot[customer.id]
        assert customer.crm_status == status
        assert customer.order_count == order_count
        assert customer.preferred_products == preferred
