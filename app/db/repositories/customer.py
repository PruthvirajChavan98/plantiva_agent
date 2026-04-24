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

from sqlalchemy import ColumnElement, Select, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Customer, Order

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

# Phase 8 staff dashboard CRM filter — the four spec statuses plus an
# `"all"` sentinel that maps to "no filter". Routes validate against
# this set BEFORE calling the repo.
VALID_CRM_STATUSES: frozenset[str] = frozenset(
    {"new", "active", "at_risk", "churned"},
)

# Whitelisted sort keys — the repository MUST NOT accept an arbitrary
# ORDER BY string. The mapping is the single source of truth; the
# value is a SQLAlchemy column expression, so `ORDER BY` never sees
# user input. This closes the SQL-injection path the PR description
# flagged in the plan's risk ledger.
#
# `last_order_at_desc` is the default because the staff dashboard's
# CRM workflow is "who was here recently". `.nullslast()` keeps
# never-ordered customers at the bottom instead of at the top under
# Postgres' default NULLS-FIRST-DESC rule.
_SORT_COLUMNS: dict[str, ColumnElement[Any]] = {
    "last_order_at_desc": Customer.last_order_at.desc().nullslast(),
    "last_order_at_asc": Customer.last_order_at.asc().nullsfirst(),
    "ltv_desc": Customer.lifetime_value.desc(),
    "ltv_asc": Customer.lifetime_value.asc(),
    "order_count_desc": Customer.order_count.desc(),
    "order_count_asc": Customer.order_count.asc(),
    "created_at_desc": Customer.created_at.desc(),
    "created_at_asc": Customer.created_at.asc(),
}
DEFAULT_SORT_KEY = "last_order_at_desc"
VALID_SORT_KEYS: frozenset[str] = frozenset(_SORT_COLUMNS.keys())

_MAX_PAGE_SIZE = 200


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

    async def list_by_crm_status(self, status: str) -> list[Customer]:
        """Return customers whose ``crm_status`` matches. Ordered by phone.

        Used by the Phase 6 reengagement job to pull the at-risk cohort.
        Caller validates ``status`` is one of the four legal values;
        repository doesn't enforce the enum so Phase 8 can introduce
        new states without a repo change.
        """
        stmt = (
            select(Customer)
            .where(Customer.crm_status == status)
            .order_by(Customer.phone.asc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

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

    async def list_paginated(
        self,
        *,
        status: str | None = None,
        sort: str = DEFAULT_SORT_KEY,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[int, list[Customer]]:
        """Return a page of customers for the Phase 8 staff dashboard.

        Returns ``(total_count, rows)``. ``status`` is one of the four
        CRM values or ``None`` (all). ``sort`` MUST be in
        ``VALID_SORT_KEYS`` — any other value raises ``ValueError`` so
        the route can surface a 422, never construct ORDER BY from
        untrusted input.

        Pagination is 1-indexed (``page=1`` is the first page) to match
        the convention in the staff UI copy. ``page_size`` is hard-capped
        at 200 to protect the database from runaway queries.
        """
        if sort not in _SORT_COLUMNS:
            msg = f"unknown sort key: {sort!r}"
            raise ValueError(msg)
        if status is not None and status not in VALID_CRM_STATUSES:
            msg = f"unknown CRM status: {status!r}"
            raise ValueError(msg)
        if page < 1:
            msg = f"page must be >= 1, got {page}"
            raise ValueError(msg)
        if page_size < 1 or page_size > _MAX_PAGE_SIZE:
            msg = (
                f"page_size must be 1..{_MAX_PAGE_SIZE}, got {page_size}"
            )
            raise ValueError(msg)

        base: Select[tuple[Customer]] = select(Customer)
        if status is not None:
            base = base.where(Customer.crm_status == status)

        count_stmt = select(func.count()).select_from(base.subquery())
        total: int = int(
            (await self._session.execute(count_stmt)).scalar_one(),
        )

        rows_stmt = (
            base.order_by(_SORT_COLUMNS[sort])
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows_result = await self._session.execute(rows_stmt)
        return total, list(rows_result.scalars().all())

    async def list_orders_for_customer(
        self, customer_id: UUID, limit: int = 50,
    ) -> list[Order]:
        """Return the customer's most recent orders, newest first.

        Powers the customer drill-down dialog on the staff CRM tab.
        ``limit`` caps the payload — 50 covers a well-established
        customer without bloating the response.
        """
        if limit < 1 or limit > _MAX_PAGE_SIZE:
            msg = f"limit must be 1..{_MAX_PAGE_SIZE}, got {limit}"
            raise ValueError(msg)
        stmt = (
            select(Order)
            .where(Order.customer_id == customer_id)
            .order_by(Order.created_at.desc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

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

    async def update_delivery_address(
        self, phone: str, address: str,
    ) -> None:
        """Save/update the customer's saved within-Pune delivery address.

        Called by the orders API handler on every successful placement so
        the next order can pre-fill the saved address. No-op-equivalent
        when the address is already identical (idempotent write).

        Raises ``LookupError`` if no customer row exists for ``phone``.
        See plan Addendum 4 for the collection/confirmation flow that
        feeds this method.
        """
        customer = await self.get_by_phone(phone)
        if customer is None:
            msg = f"customer not found: phone={phone!r}"
            raise LookupError(msg)
        customer.delivery_address = address
        await self._session.flush()
