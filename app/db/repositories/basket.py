"""BasketRepository — per-customer in-progress basket state.

Phase 1 schema defined the `basket_items` table but no repository. Phase 2
fills that gap — R2 (no sqlalchemy outside `app/db/`) forces Phase 2 tools
that touch `basket_items` to go through a repo.

Contract mirrors the other repositories: constructor takes an
`AsyncSession`, methods flush (not commit) so callers own session
lifecycle. UNIQUE(customer_id, product_id) on the table means
`add_or_increment` uses ON CONFLICT ... DO UPDATE SET quantity = existing
+ incoming. No race on concurrent adds.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BasketItem


class BasketRepository:
    """Persistence operations for the ``BasketItem`` aggregate."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_customer(self, customer_id: UUID) -> list[BasketItem]:
        """Return all basket items for this customer, sorted by product_id."""
        stmt = (
            select(BasketItem)
            .where(BasketItem.customer_id == customer_id)
            .order_by(BasketItem.product_id.asc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def add_or_increment(
        self,
        customer_id: UUID,
        product_id: str,
        quantity: Decimal,
    ) -> None:
        """Insert a new row or increment the existing quantity atomically."""
        stmt = pg_insert(BasketItem).values(
            customer_id=customer_id,
            product_id=product_id,
            quantity=quantity,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[BasketItem.customer_id, BasketItem.product_id],
            set_={"quantity": BasketItem.quantity + stmt.excluded.quantity},
        )
        await self._session.execute(stmt)
        await self._session.flush()

    async def remove(self, customer_id: UUID, product_id: str) -> None:
        """Remove this product from the customer's basket. Idempotent."""
        stmt = delete(BasketItem).where(
            BasketItem.customer_id == customer_id,
            BasketItem.product_id == product_id,
        )
        await self._session.execute(stmt)
        await self._session.flush()

    async def clear_for_customer(self, customer_id: UUID) -> None:
        """Delete all basket items for this customer. Idempotent."""
        stmt = delete(BasketItem).where(BasketItem.customer_id == customer_id)
        await self._session.execute(stmt)
        await self._session.flush()
