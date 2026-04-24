"""Reengagement job — Phase 6.

Targets ``customers.crm_status == 'at_risk'`` once per 30 days. Fires
at 10:00 IST via APScheduler; also reachable via
``POST /internal/notify/reengagement``.

Dedup key: ``reengage:{phone}`` with TTL 30 days (2,592,000 s).
Distinct from the ``notify:{kind}:{phone}:{ist_date}`` keys used by
the reminder + confirm jobs.

Template format (spec §711): mentions the customer's top preferred
product. We interpolate the product ID string directly — no extra
lookup — because Phase 6 is constrained to zero new product-name
round-trips. If ``preferred_products`` is empty, we fall back to the
word ``"favourites"``.

Retry path reuses ``_send_with_retry`` + ``_to_waha_chat_id`` from
``app.services.notifications``. Shared helpers stay in that module so
both ``notifications.py`` and ``reengagement.py`` import them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog

from app.core.cutoff import today_ist
from app.db.repositories import CustomerRepository
from app.services.notifications import (
    NotifyResult,
    _send_with_retry,
    _to_waha_chat_id,
)

if TYPE_CHECKING:
    from fastapi import FastAPI

    from app.services.waha_client import WAHAClient

_logger = structlog.get_logger(__name__)

_REENGAGE_TEMPLATE = (
    "Hi! We miss you. Your {favourite} is fresh today — order by 8 PM "
    "to get tomorrow morning's delivery."
)
_REENGAGE_DEDUP_KEY = "reengage:{phone}"
_REENGAGE_TTL_SECONDS = 30 * 24 * 3600  # 30 days

_AT_RISK_STATUS = "at_risk"


async def run_reengagement_job(app: FastAPI) -> NotifyResult:
    """Send reengagement nudges to at-risk customers not touched in 30 days."""
    ist_date = today_ist().isoformat()
    _logger.info("reengage.job.begin", ist_date=ist_date)

    dedup = app.state.dedup
    waha: WAHAClient = app.state.waha_client

    async with app.state.db_session_factory() as session:
        customer_repo = CustomerRepository(session)
        at_risk = await customer_repo.list_by_crm_status(_AT_RISK_STATUS)
        targets: list[tuple[str, str]] = []
        for customer in at_risk:
            favourite = _pick_favourite(customer.preferred_products)
            targets.append((customer.phone, favourite))

    targeted = len(targets)
    sent = 0
    failed = 0
    skipped = 0

    for phone, favourite in targets:
        key = _REENGAGE_DEDUP_KEY.format(phone=phone)
        if not await dedup.mark_seen(key, ttl_seconds=_REENGAGE_TTL_SECONDS):
            skipped += 1
            continue

        text = _REENGAGE_TEMPLATE.format(favourite=favourite)
        ok = await _send_with_retry(waha, _to_waha_chat_id(phone), text)
        if ok:
            sent += 1
        else:
            failed += 1

    _logger.info(
        "reengage.job.end",
        ist_date=ist_date,
        targeted=targeted,
        sent=sent,
        failed=failed,
        skipped_dedup=skipped,
    )
    return NotifyResult(
        targeted=targeted, sent=sent, failed=failed, skipped_dedup=skipped,
    )


def _pick_favourite(preferred_products: list[str] | None) -> str:
    if preferred_products:
        return preferred_products[0]
    return "favourites"
