"""Scheduled-notification service — Phase 5.

Two real notifications + two stubs deferred to Phase 6:

- ``run_reminder_job(app)`` — 19:00 IST. Customers who built a basket but
  didn't place the order get a short nudge with an hour left before the
  8 PM cutoff.
- ``run_confirm_job(app, delivery_date=None)`` — 07:00 IST next morning.
  Every confirmed order due today gets an out-for-delivery greeting.
- Reengagement (10:00 IST) — stub until Phase 6 computes
  ``crm_status='at_risk'``.
- CRM recompute (02:00 IST) — stub until Phase 6 adds the recompute logic.

Design notes:

- Dedup: per-(phone, kind, IST date). A process restart mid-evening does
  NOT re-send any customer who was already notified today. TTL 30 h — long
  enough for 19:00 → 07:00 but short enough that keys don't leak for a
  week.
- Retries: transient WAHA 5xx gets up to 2 re-attempts with exponential
  backoff (1 s, 2 s). 4xx surfaces immediately. A send that exhausts
  retries does NOT abort the job — we log and count ``failed``, then move
  on to the next customer.
- Templates are plain-text; voice reply is not a thing (spec §633).

Both the APScheduler job wrappers AND the ``/internal/notify/*`` routes
call the functions below — the routes exist for the contract, operator
re-fire, and future partner hooks. The scheduler does not loop back
through HTTP (it would add latency + a loopback failure mode for
nothing).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx
import structlog

from app.core.cutoff import today_ist
from app.db.repositories import (
    BasketRepository,
    OrderRepository,
)

if TYPE_CHECKING:
    from datetime import date as date_type

    from fastapi import FastAPI

    from app.services.waha_client import WAHAClient

_logger = structlog.get_logger(__name__)

_REMINDER_TEMPLATE = (
    "Hi! You left {n} item(s) in your basket. Place your order by 8 PM today "
    "to get delivery tomorrow morning."
)
_CONFIRM_TEMPLATE = (
    "Good morning! Your order {order_id} is out for delivery today. "
    "Thank you for choosing Plantiva!"
)

_DEDUP_KEY_FMT = "notify:{kind}:{phone}:{ist_date}"
_DEDUP_TTL_SECONDS = 30 * 3600  # 30 h — covers the 19:00 → 07:00 span + slack


@dataclass(frozen=True, slots=True)
class NotifyResult:
    """Outcome of a single notification job run."""

    targeted: int
    sent: int
    failed: int
    skipped_dedup: int


def _to_waha_chat_id(phone: str) -> str:
    """Local import of the real helper — dodges a circular at module load."""
    from app.services.waha_client import to_waha_chat_id  # noqa: PLC0415

    return to_waha_chat_id(phone)


async def _send_with_retry(
    waha: WAHAClient,
    chat_id: str,
    text: str,
    *,
    attempts: int = 3,
    base_delay: float = 1.0,
) -> bool:
    """Send a WhatsApp message, retrying transient failures.

    Returns ``True`` on success. On any exception raised by
    ``WAHAClient.send_text`` (transport errors, 4xx, exhausted 5xx
    retries), swallow + log + return ``False`` so the caller's loop
    can record the failure and move on to the next customer.
    """
    for attempt in range(1, attempts + 1):
        try:
            await waha.send_text(chat_id, text)
        except (httpx.HTTPError, Exception) as exc:  # noqa: BLE001
            # 4xx from WAHAClient.send_text surfaces as HTTPStatusError;
            # don't retry those — the message is malformed or the session
            # is gone, retrying won't help.
            is_client_error = (
                isinstance(exc, httpx.HTTPStatusError)
                and 400 <= exc.response.status_code < 500
            )
            if is_client_error or attempt == attempts:
                _logger.warning(
                    "notify.send.failed",
                    chat_id=chat_id,
                    attempt=attempt,
                    error_type=type(exc).__name__,
                )
                return False
            delay = base_delay * (2 ** (attempt - 1))
            _logger.info(
                "notify.send.retry",
                chat_id=chat_id,
                attempt=attempt,
                delay_seconds=delay,
            )
            await asyncio.sleep(delay)
            continue
        else:
            _logger.info("notify.send.ok", chat_id=chat_id, attempt=attempt)
            return True
    return False  # pragma: no cover — loop always returns inside the body


async def run_reminder_job(app: FastAPI) -> NotifyResult:
    """Nudge customers who left a basket unpaid before 8 PM cutoff.

    Runs at 19:00 IST via APScheduler; also exposed via
    ``POST /internal/notify/reminder`` for operator re-fire.
    """
    ist_date = today_ist().isoformat()
    _logger.info("notify.job.begin", kind="reminder", ist_date=ist_date)

    dedup = app.state.dedup
    waha: WAHAClient = app.state.waha_client

    async with app.state.db_session_factory() as session:
        basket_repo = BasketRepository(session)
        customers = await basket_repo.list_customers_with_baskets()

        targets: list[tuple[str, int]] = []
        for customer in customers:
            items = await basket_repo.list_for_customer(customer.id)
            if items:
                targets.append((customer.phone, len(items)))

    targeted = len(targets)
    sent = 0
    failed = 0
    skipped = 0

    for phone, item_count in targets:
        key = _DEDUP_KEY_FMT.format(
            kind="reminder", phone=phone, ist_date=ist_date,
        )
        if not await dedup.mark_seen(key, ttl_seconds=_DEDUP_TTL_SECONDS):
            skipped += 1
            continue

        text = _REMINDER_TEMPLATE.format(n=item_count)
        ok = await _send_with_retry(waha, _to_waha_chat_id(phone), text)
        if ok:
            sent += 1
        else:
            failed += 1

    _logger.info(
        "notify.job.end",
        kind="reminder",
        ist_date=ist_date,
        targeted=targeted,
        sent=sent,
        failed=failed,
        skipped_dedup=skipped,
    )
    return NotifyResult(
        targeted=targeted, sent=sent, failed=failed, skipped_dedup=skipped,
    )


async def run_confirm_job(
    app: FastAPI, delivery_date: date_type | None = None,
) -> NotifyResult:
    """Morning confirmation for every confirmed order due today.

    Runs at 07:00 IST via APScheduler; also exposed via
    ``POST /internal/notify/confirm`` with an optional ``delivery_date``
    override for operator re-fire (e.g., if the cron was down overnight).
    """
    target_date = delivery_date or today_ist()
    ist_date = target_date.isoformat()
    _logger.info(
        "notify.job.begin",
        kind="confirm",
        delivery_date=ist_date,
    )

    dedup = app.state.dedup
    waha: WAHAClient = app.state.waha_client

    async with app.state.db_session_factory() as session:
        order_repo = OrderRepository(session)
        orders = await order_repo.get_confirmed_for_date(target_date)

        # Fetch phones in the same session to avoid detached ORM rows.
        from app.db.repositories import CustomerRepository  # noqa: PLC0415

        customer_repo = CustomerRepository(session)
        pairs: list[tuple[str, str]] = []  # (phone, order_id)
        for order in orders:
            customer = await customer_repo.get_by_id(order.customer_id)
            if customer is not None:
                pairs.append((customer.phone, order.id))

    targeted = len(pairs)
    sent = 0
    failed = 0
    skipped = 0

    for phone, order_id in pairs:
        # Dedup key includes the order id so a customer with TWO confirmed
        # orders on the same day gets TWO confirmations (rare but real).
        key = _DEDUP_KEY_FMT.format(
            kind=f"confirm:{order_id}", phone=phone, ist_date=ist_date,
        )
        if not await dedup.mark_seen(key, ttl_seconds=_DEDUP_TTL_SECONDS):
            skipped += 1
            continue

        text = _CONFIRM_TEMPLATE.format(order_id=order_id)
        ok = await _send_with_retry(waha, _to_waha_chat_id(phone), text)
        if ok:
            sent += 1
        else:
            failed += 1

    _logger.info(
        "notify.job.end",
        kind="confirm",
        delivery_date=ist_date,
        targeted=targeted,
        sent=sent,
        failed=failed,
        skipped_dedup=skipped,
    )
    return NotifyResult(
        targeted=targeted, sent=sent, failed=failed, skipped_dedup=skipped,
    )
