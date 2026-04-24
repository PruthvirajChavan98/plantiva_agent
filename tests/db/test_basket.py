"""Tests for `app.db.repositories.basket.BasketRepository`."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest_asyncio

from app.db.models import Customer, Product
from app.db.repositories import BasketRepository

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


@pytest_asyncio.fixture
async def customer(session: AsyncSession) -> Customer:
    c = Customer(
        phone=f"+91{uuid4().hex[:10]}",
        channel="whatsapp",
        acquisition_channel="whatsapp",
    )
    session.add(c)
    await session.flush()
    return c


@pytest_asyncio.fixture
async def product(session: AsyncSession) -> Product:
    p = Product(
        id=f"PTST-{uuid4().hex[:6]}",
        name="Test Product",
        unit="kg",
        price=Decimal("10.00"),
    )
    session.add(p)
    await session.flush()
    return p


class TestBasketRepository:
    async def test_list_empty(
        self, session: AsyncSession, customer: Customer,
    ) -> None:
        repo = BasketRepository(session)
        items = await repo.list_for_customer(customer.id)
        assert items == []

    async def test_add_new_item(
        self, session: AsyncSession, customer: Customer, product: Product,
    ) -> None:
        repo = BasketRepository(session)
        await repo.add_or_increment(customer.id, product.id, Decimal("2.5"))
        items = await repo.list_for_customer(customer.id)
        assert len(items) == 1
        assert items[0].product_id == product.id
        assert items[0].quantity == Decimal("2.5")

    async def test_add_increments_existing(
        self, session: AsyncSession, customer: Customer, product: Product,
    ) -> None:
        repo = BasketRepository(session)
        await repo.add_or_increment(customer.id, product.id, Decimal("1.0"))
        await repo.add_or_increment(customer.id, product.id, Decimal("2.0"))
        items = await repo.list_for_customer(customer.id)
        assert len(items) == 1
        assert items[0].quantity == Decimal("3.0")

    async def test_remove(
        self, session: AsyncSession, customer: Customer, product: Product,
    ) -> None:
        repo = BasketRepository(session)
        await repo.add_or_increment(customer.id, product.id, Decimal("1.0"))
        await repo.remove(customer.id, product.id)
        assert await repo.list_for_customer(customer.id) == []

    async def test_remove_missing_is_idempotent(
        self, session: AsyncSession, customer: Customer, product: Product,
    ) -> None:
        repo = BasketRepository(session)
        # Should not raise.
        await repo.remove(customer.id, product.id)

    async def test_clear_for_customer(
        self, session: AsyncSession, customer: Customer, product: Product,
    ) -> None:
        repo = BasketRepository(session)
        await repo.add_or_increment(customer.id, product.id, Decimal("1.0"))
        await repo.clear_for_customer(customer.id)
        assert await repo.list_for_customer(customer.id) == []


class TestListCustomersWithBaskets:
    async def test_includes_customer_with_basket_item(
        self, session: AsyncSession, customer: Customer, product: Product,
    ) -> None:
        repo = BasketRepository(session)
        await repo.add_or_increment(customer.id, product.id, Decimal("1.0"))
        await session.commit()
        listed = await repo.list_customers_with_baskets()
        assert any(c.id == customer.id for c in listed)

    async def test_skips_customer_without_basket(
        self, session: AsyncSession, customer: Customer,
    ) -> None:
        repo = BasketRepository(session)
        listed = await repo.list_customers_with_baskets()
        # `customer` was created but no basket was added — must be absent.
        assert not any(c.id == customer.id for c in listed)

    async def test_deduplicates_customer_with_multiple_items(
        self, session: AsyncSession, customer: Customer, product: Product,
    ) -> None:
        repo = BasketRepository(session)
        second_product = Product(
            id=f"PLB-{uuid4().hex[:6]}",
            name="Second",
            unit="bunch",
            price=Decimal("22.00"),
            in_stock=True,
        )
        session.add(second_product)
        await session.flush()
        await repo.add_or_increment(customer.id, product.id, Decimal("1"))
        await repo.add_or_increment(customer.id, second_product.id, Decimal("1"))
        await session.commit()
        listed = await repo.list_customers_with_baskets()
        same_customer = [c for c in listed if c.id == customer.id]
        assert len(same_customer) == 1
