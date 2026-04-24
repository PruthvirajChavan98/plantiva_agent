"""Nightly CRM recompute — Phase 6.

Computes the denormalised ``customers.crm_*`` columns from the live
``orders`` + ``order_items`` tables. Runs at 02:00 IST via the
scheduler and also exposed at ``POST /internal/crm/recompute`` for
operator re-fire.

Status rules (verbatim from ``hey_plantiva.md`` §213–218):

    new      — fewer than 3 orders (regardless of recency)
    active   — ordered within last 14 days
    at_risk  — was regular, no order in 15–30 days
    churned  — no order in over 30 days

Combined semantics (boundary 14/30 days against ``today_ist()``):

    order_count < 3                       → new
    order_count >= 3, days <= 14          → active
    order_count >= 3, 14 < days <= 30     → at_risk
    order_count >= 3, days > 30           → churned

"Days" is an IST-calendar delta of ``last_order_at`` — respects the
Plantiva timezone so a customer who ordered at 23:30 IST yesterday
evening is one-day-ago, not zero.

Idempotency: writing the same computed values is a no-op on the row
level (``CustomerRepository.update_crm_fields`` sets attributes +
flushes; unchanged fields produce no SQL UPDATE). Re-running the job
inside the same day converges — second run returns the same
``CRMRecomputeResult`` modulo ``customers_updated`` (SQLAlchemy still
marks a row dirty when the Python object is re-assigned even with the
same value, so ``customers_updated`` reflects rows TOUCHED, not rows
whose state actually changed — see residual-risk note).

Lifetime value ignores ``status = 'cancelled'`` orders (spec §687).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import structlog

from app.core.cutoff import today_ist
from app.db.repositories import CustomerRepository, OrderRepository

if TYPE_CHECKING:
    from datetime import date as date_type

    from fastapi import FastAPI

_logger = structlog.get_logger(__name__)

_NEW_ORDER_FLOOR = 3  # <3 orders → always "new"
_ACTIVE_CUTOFF_DAYS = 14
_CHURN_CUTOFF_DAYS = 30
_PREFERRED_PRODUCT_TOP_N = 3


@dataclass(frozen=True, slots=True)
class CRMRecomputeResult:
    """Outcome of one recompute pass."""

    customers_scanned: int
    customers_updated: int
    customers_skipped: int
    started_at: datetime
    finished_at: datetime


def classify_status(
    order_count: int, days_since_last_order: int | None,
) -> str:
    """Return the CRM status string for these inputs.

    Pure function — exposed at module scope so tests can assert the
    boundary matrix without instantiating the full job.
    """
    if order_count < _NEW_ORDER_FLOOR:
        return "new"
    # order_count >= 3 but no last_order_at is inconsistent — treat as
    # churned defensively rather than crashing.
    if days_since_last_order is None:
        return "churned"
    if days_since_last_order <= _ACTIVE_CUTOFF_DAYS:
        return "active"
    if days_since_last_order <= _CHURN_CUTOFF_DAYS:
        return "at_risk"
    return "churned"


async def run_crm_recompute(app: FastAPI) -> CRMRecomputeResult:
    """Recompute CRM denormals for every customer with at least one order.

    Customers with zero orders keep their default ``crm_status='new'``
    (server-set at INSERT). The recompute does not touch them — keeps
    the scan bounded to customers who actually have order history.
    """
    started = datetime.now(tz=UTC)
    reference_date = today_ist()
    _logger.info("crm.recompute.begin", reference_date=reference_date.isoformat())

    customers_scanned = 0
    customers_updated = 0
    customers_skipped = 0

    async with app.state.db_session_factory() as session:
        order_repo = OrderRepository(session)
        customer_repo = CustomerRepository(session)
        rows = await order_repo.aggregate_crm_metrics_by_customer()

        for row in rows:
            customers_scanned += 1
            try:
                days_since = _days_since(row.last_order_at, reference_date)
                status = classify_status(row.order_count, days_since)
                await customer_repo.update_crm_fields(
                    row.customer_id,
                    order_count=row.order_count,
                    lifetime_value=row.lifetime_value,
                    first_order_at=row.first_order_at,
                    last_order_at=row.last_order_at,
                    preferred_products=row.top_product_ids,
                    crm_status=status,
                    crm_recomputed_at=started,
                )
                customers_updated += 1
            except LookupError:
                # Order row pointed at a customer_id that isn't in the
                # customers table — stale FK or concurrent delete. Log
                # and skip; don't crash the batch.
                customers_skipped += 1
                _logger.warning(
                    "crm.recompute.customer_missing",
                    customer_id=str(row.customer_id),
                )

        await session.commit()

    finished = datetime.now(tz=UTC)
    result = CRMRecomputeResult(
        customers_scanned=customers_scanned,
        customers_updated=customers_updated,
        customers_skipped=customers_skipped,
        started_at=started,
        finished_at=finished,
    )
    _logger.info(
        "crm.recompute.end",
        customers_scanned=result.customers_scanned,
        customers_updated=result.customers_updated,
        customers_skipped=result.customers_skipped,
        duration_ms=int(
            (result.finished_at - result.started_at).total_seconds() * 1000,
        ),
    )
    return result


def _days_since(
    last_order_at: datetime | None, reference_date: date_type,
) -> int | None:
    """IST-calendar days between ``last_order_at`` and ``reference_date``."""
    if last_order_at is None:
        return None
    from zoneinfo import ZoneInfo  # noqa: PLC0415

    ist = ZoneInfo("Asia/Kolkata")
    last_ist = last_order_at.astimezone(ist).date()
    return int((reference_date - last_ist).days)
