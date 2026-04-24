"""Integration: fire the scheduler's reminder job directly.

We don't wait for a 19:00 IST wall clock — we fetch the registered
job from the compiled scheduler and call its underlying wrapper
against a seeded customer-with-basket. Asserts the reminder path runs
end-to-end (repo → dedup → WAHA stub).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest_asyncio

from app.db.models import BasketItem, Customer, Product
from app.services.scheduler import build_scheduler

if TYPE_CHECKING:
    from fastapi import FastAPI
    from sqlalchemy.ext.asyncio import AsyncSession


@pytest_asyncio.fixture
async def basket_customer(session: AsyncSession) -> Customer:
    customer = Customer(
        phone=f"+91{uuid.uuid4().int % 10**10:010d}",
        channel="whatsapp",
        acquisition_channel="whatsapp",
    )
    session.add(customer)
    product = Product(
        id=f"PST-{uuid.uuid4().hex[:6]}",
        name="Scheduler Spinach",
        unit="bunch",
        price=Decimal("38.00"),
        in_stock=True,
    )
    session.add(product)
    await session.commit()
    session.add(BasketItem(
        customer_id=customer.id,
        product_id=product.id,
        quantity=Decimal("2"),
    ))
    await session.commit()
    return customer


async def test_reminder_job_tick_sends_whatsapp(
    integration_app: FastAPI,
    basket_customer: Customer,
) -> None:
    scheduler = build_scheduler(integration_app)
    job = scheduler.get_job("plantiva.notify.reminder")
    assert job is not None

    pre_sends = len(integration_app.state.waha_client.sent)
    # Call the wrapper directly — no need to actually run the scheduler.
    await job.func(*job.args)

    sent = integration_app.state.waha_client.sent
    target_chat = (
        "".join(c for c in basket_customer.phone if c.isdigit()) + "@c.us"
    )
    new_sends = [x for x in sent[pre_sends:] if x[0] == target_chat]
    assert len(new_sends) == 1
    _, text = new_sends[0]
    assert "basket" in text.lower()
