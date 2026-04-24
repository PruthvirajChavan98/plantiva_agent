"""Tests for `app.services.crm.run_crm_recompute` + `classify_status`.

Status boundary matrix comes directly from ``hey_plantiva.md`` §213–218.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from sqlalchemy import update

from app.db.models import Customer, Order, OrderItem, Product
from app.db.repositories import CustomerRepository
from app.db.repositories.order import OrderItemInput, OrderRepository
from app.services.crm import (
    CRMRecomputeResult,
    classify_status,
    run_crm_recompute,
)

_IST = ZoneInfo("Asia/Kolkata")


class TestClassifyStatus:
    @pytest.mark.parametrize(
        ("order_count", "days", "expected"),
        [
            (0, None, "new"),
            (1, 0, "new"),
            (2, 100, "new"),  # < 3 orders → new regardless of recency
            (3, 0, "active"),
            (3, 14, "active"),  # boundary inclusive
            (3, 15, "at_risk"),
            (3, 30, "at_risk"),
            (3, 31, "churned"),
            (3, 365, "churned"),
            (5, None, "churned"),  # 3+ orders but no last_order → defensive
        ],
    )
    def test_matrix(
        self, order_count: int, days: int | None, expected: str,
    ) -> None:
        assert classify_status(order_count, days) == expected


@pytest_asyncio.fixture
async def recompute_app(session_factory: Any) -> Any:
    state = SimpleNamespace(db_session_factory=session_factory)
    return SimpleNamespace(state=state)


@pytest_asyncio.fixture
async def seeded_product(session: Any) -> Product:
    product = Product(
        id=f"PCRM-{uuid.uuid4().hex[:6]}",
        name="CRM Spinach",
        unit="bunch",
        price=Decimal("40.00"),
        in_stock=True,
    )
    session.add(product)
    await session.commit()
    return product


async def _seed_orders(
    session: Any,
    customer: Customer,
    product: Product,
    *,
    count: int,
    last_offset_days: int,
    cancelled: int = 0,
) -> None:
    """Seed `count` orders for `customer`, last one `last_offset_days` ago (IST)."""
    repo = OrderRepository(session)
    today = datetime.now(tz=UTC).date()
    for i in range(count):
        # Spread orders so `last_order_at` = now - last_offset_days
        order = await repo.create(
            customer_id=customer.id,
            items=[OrderItemInput(
                product_id=product.id,
                quantity=Decimal("1"),
                price_at_order=product.price,
            )],
            total=Decimal("40.00"),
            delivery_date=today,
        )
        if i < cancelled:
            await repo.update_status(order.id, "cancelled")
        # Override created_at so we can simulate "N days ago" for the
        # most-recent order. Older orders get progressively earlier
        # timestamps so first_order_at < last_order_at.
        days_back = last_offset_days + (count - 1 - i)
        created_utc = datetime.now(tz=UTC) - timedelta(days=days_back)
        await session.execute(
            update(Order)
            .where(Order.id == order.id)
            .values(created_at=created_utc),
        )
    await session.commit()


class TestRunCRMRecompute:
    async def test_active_customer_three_orders_recent(
        self,
        recompute_app: Any,
        session: Any,
        seeded_product: Product,
    ) -> None:
        customer = Customer(
            phone=f"+91{uuid.uuid4().int % 10**10:010d}",
            channel="whatsapp", acquisition_channel="whatsapp",
        )
        session.add(customer)
        await session.commit()
        await _seed_orders(
            session, customer, seeded_product, count=3, last_offset_days=2,
        )

        result = await run_crm_recompute(recompute_app)

        assert isinstance(result, CRMRecomputeResult)
        assert result.customers_scanned >= 1
        assert result.customers_updated >= 1

        await session.refresh(customer)  # re-load after external commit
        refreshed = customer
        assert refreshed is not None
        assert refreshed.order_count == 3
        assert refreshed.crm_status == "active"
        assert refreshed.lifetime_value == Decimal("120.00")
        assert refreshed.preferred_products == [seeded_product.id]
        assert refreshed.first_order_at is not None
        assert refreshed.last_order_at is not None
        assert refreshed.first_order_at < refreshed.last_order_at
        assert refreshed.crm_recomputed_at is not None

    async def test_at_risk_customer(
        self,
        recompute_app: Any,
        session: Any,
        seeded_product: Product,
    ) -> None:
        customer = Customer(
            phone=f"+91{uuid.uuid4().int % 10**10:010d}",
            channel="whatsapp", acquisition_channel="whatsapp",
        )
        session.add(customer)
        await session.commit()
        await _seed_orders(
            session, customer, seeded_product, count=3, last_offset_days=20,
        )

        await run_crm_recompute(recompute_app)

        await session.refresh(customer)
        refreshed = customer
        assert refreshed is not None
        assert refreshed.crm_status == "at_risk"

    async def test_churned_customer(
        self,
        recompute_app: Any,
        session: Any,
        seeded_product: Product,
    ) -> None:
        customer = Customer(
            phone=f"+91{uuid.uuid4().int % 10**10:010d}",
            channel="whatsapp", acquisition_channel="whatsapp",
        )
        session.add(customer)
        await session.commit()
        await _seed_orders(
            session, customer, seeded_product, count=3, last_offset_days=45,
        )

        await run_crm_recompute(recompute_app)
        await session.refresh(customer)
        refreshed = customer
        assert refreshed is not None
        assert refreshed.crm_status == "churned"

    async def test_two_orders_stays_new_regardless_of_recency(
        self,
        recompute_app: Any,
        session: Any,
        seeded_product: Product,
    ) -> None:
        customer = Customer(
            phone=f"+91{uuid.uuid4().int % 10**10:010d}",
            channel="whatsapp", acquisition_channel="whatsapp",
        )
        session.add(customer)
        await session.commit()
        await _seed_orders(
            session, customer, seeded_product, count=2, last_offset_days=2,
        )

        await run_crm_recompute(recompute_app)
        await session.refresh(customer)
        refreshed = customer
        assert refreshed is not None
        assert refreshed.crm_status == "new"
        assert refreshed.order_count == 2

    async def test_cancelled_orders_excluded_from_ltv_but_count_order_count(
        self,
        recompute_app: Any,
        session: Any,
        seeded_product: Product,
    ) -> None:
        customer = Customer(
            phone=f"+91{uuid.uuid4().int % 10**10:010d}",
            channel="whatsapp", acquisition_channel="whatsapp",
        )
        session.add(customer)
        await session.commit()
        # 3 orders, first 1 cancelled → order_count=3, LTV = 2 × 40 = 80
        await _seed_orders(
            session, customer, seeded_product,
            count=3, last_offset_days=1, cancelled=1,
        )

        await run_crm_recompute(recompute_app)
        await session.refresh(customer)
        refreshed = customer
        assert refreshed is not None
        assert refreshed.order_count == 3
        assert refreshed.lifetime_value == Decimal("80.00")

    async def test_idempotent_second_run_stamps_same_status(
        self,
        recompute_app: Any,
        session: Any,
        seeded_product: Product,
    ) -> None:
        customer = Customer(
            phone=f"+91{uuid.uuid4().int % 10**10:010d}",
            channel="whatsapp", acquisition_channel="whatsapp",
        )
        session.add(customer)
        await session.commit()
        await _seed_orders(
            session, customer, seeded_product, count=3, last_offset_days=3,
        )

        first = await run_crm_recompute(recompute_app)
        refreshed_1 = await CustomerRepository(session).get_by_id(customer.id)
        assert refreshed_1 is not None
        first_status = refreshed_1.crm_status
        first_count = refreshed_1.order_count

        second = await run_crm_recompute(recompute_app)
        refreshed_2 = await CustomerRepository(session).get_by_id(customer.id)
        assert refreshed_2 is not None

        # Status + order_count unchanged.
        assert refreshed_2.crm_status == first_status
        assert refreshed_2.order_count == first_count
        # Second run scanned at least the same customer (+ any others).
        assert second.customers_scanned >= first.customers_scanned

    async def test_preferred_products_tie_break_deterministic(
        self,
        recompute_app: Any,
        session: Any,
    ) -> None:
        # Two products tied 2:2 — must come back sorted by product id ASC.
        customer = Customer(
            phone=f"+91{uuid.uuid4().int % 10**10:010d}",
            channel="whatsapp", acquisition_channel="whatsapp",
        )
        session.add(customer)
        # Use unique ids with a shared prefix that sorts PA < PZ to assert
        # ascending tie-break; uuid-suffix avoids cross-test collisions.
        suffix = uuid.uuid4().hex[:6]
        product_z = Product(
            id=f"PZ-{suffix}", name="Zebra", unit="bunch",
            price=Decimal("30.00"), in_stock=True,
        )
        product_a = Product(
            id=f"PA-{suffix}", name="Alpha", unit="bunch",
            price=Decimal("30.00"), in_stock=True,
        )
        session.add_all([product_z, product_a])
        await session.commit()

        repo = OrderRepository(session)
        today = datetime.now(tz=UTC).date()
        for product in (product_z, product_a, product_z, product_a):
            await repo.create(
                customer_id=customer.id,
                items=[OrderItemInput(
                    product_id=product.id, quantity=Decimal("1"),
                    price_at_order=product.price,
                )],
                total=Decimal("30.00"),
                delivery_date=today,
            )
        await session.commit()

        await run_crm_recompute(recompute_app)
        await session.refresh(customer)
        refreshed = customer
        assert refreshed is not None
        assert refreshed.preferred_products is not None
        # Tie broken by product_id ASC → PA-<suffix> before PZ-<suffix>.
        assert refreshed.preferred_products[:2] == [
            f"PA-{suffix}", f"PZ-{suffix}",
        ]


def test_module_exports() -> None:
    from app.services import crm  # noqa: PLC0415

    for name in ("CRMRecomputeResult", "classify_status", "run_crm_recompute"):
        assert hasattr(crm, name)


# IST is imported but only used by the service; silence the lint.
_ = _IST, OrderItem
