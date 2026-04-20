"""ProductRepository — persistence for the ``products`` table.

Spec signatures: `hey_plantiva.md` lines 408-411. ``upsert_many`` is
the write path used by ``seed.py``; it's `INSERT ... ON CONFLICT (id)
DO UPDATE SET ...` so re-running the seed is idempotent.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TypedDict

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Product


class ProductSeed(TypedDict):
    """Input shape for ``ProductRepository.upsert_many``."""

    id: str
    name: str
    unit: str
    price: Decimal
    in_stock: bool


class ProductRepository:
    """Persistence operations for the ``Product`` aggregate."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_all(self) -> list[Product]:
        """Return every product, sorted by id."""
        stmt = select(Product).order_by(Product.id.asc())
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_id(self, product_id: str) -> Product | None:
        """Return the product with this id, or ``None``."""
        return await self._session.get(Product, product_id)

    async def upsert_many(self, products: list[ProductSeed]) -> None:
        """Insert products; update each existing row on id conflict.

        ``updated_at`` is refreshed on every successful upsert so the
        field reflects the last seed run.
        """
        if not products:
            return
        stmt = pg_insert(Product).values(products)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Product.id],
            set_={
                "name": stmt.excluded.name,
                "unit": stmt.excluded.unit,
                "price": stmt.excluded.price,
                "in_stock": stmt.excluded.in_stock,
                "updated_at": text("now()"),
            },
        )
        await self._session.execute(stmt)
        await self._session.flush()
