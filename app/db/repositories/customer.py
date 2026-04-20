"""CustomerRepository — persistence for the ``customers`` table.

Spec signatures: `hey_plantiva.md` lines 396-399.

Commit/rollback is NOT the repository's responsibility. Callers own
the session lifecycle and are expected to `session.commit()` at the
appropriate granularity. Repositories use `session.flush()` to surface
validation errors (FK violations, unique conflicts) immediately.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Customer

# CRM fields that `update_crm_fields` is allowed to touch. Guards
# against accidental writes to identity / audit columns via **kwargs.
_CRM_WRITABLE_FIELDS: frozenset[str] = frozenset(
    {
        "first_order_at",
        "last_order_at",
        "order_count",
        "lifetime_value",
        "preferred_products",
        "crm_status",
        "crm_recomputed_at",
        "name",
    },
)


class CustomerRepository:
    """Persistence operations for the ``Customer`` aggregate."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_phone(self, phone: str) -> Customer | None:
        """Return the customer with this phone, or ``None``."""
        stmt = select(Customer).where(Customer.phone == phone)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_id(self, customer_id: UUID) -> Customer | None:
        """Return the customer with this id, or ``None``."""
        return await self._session.get(Customer, customer_id)

    async def upsert(self, phone: str, channel: str) -> Customer:
        """Insert a new customer or return the existing one by phone.

        First-seen channel is recorded as ``acquisition_channel``. On
        conflict the existing row is returned unchanged (not updated) —
        the caller can patch via `update_crm_fields` if needed.
        """
        stmt = (
            pg_insert(Customer)
            .values(
                phone=phone,
                channel=channel,
                acquisition_channel=channel,
            )
            .on_conflict_do_nothing(index_elements=[Customer.phone])
            .returning(Customer)
        )
        result = await self._session.execute(stmt)
        await self._session.flush()
        row = result.scalar_one_or_none()
        if row is not None:
            return row
        existing = await self.get_by_phone(phone)
        if existing is None:
            # Exceptional: insert hit the conflict branch but the row
            # is not fetchable — likely a concurrent delete. Surface it.
            msg = f"upsert invariant broken for phone={phone!r}"
            raise RuntimeError(msg)
        return existing

    async def update_crm_fields(self, id: UUID, **fields: Any) -> None:
        """Partially update CRM-computed fields for a customer.

        Raises ``LookupError`` if the customer does not exist and
        ``ValueError`` if an unknown/non-writable field is passed.
        """
        if not fields:
            return
        unknown = set(fields.keys()) - _CRM_WRITABLE_FIELDS
        if unknown:
            msg = f"non-writable CRM fields: {sorted(unknown)}"
            raise ValueError(msg)
        customer = await self._session.get(Customer, id)
        if customer is None:
            msg = f"customer not found: id={id}"
            raise LookupError(msg)
        for key, value in fields.items():
            setattr(customer, key, value)
        await self._session.flush()
