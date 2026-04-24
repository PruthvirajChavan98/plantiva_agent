"""Delivery-date computation — Plantiva's 8 PM IST cutoff + no-Sunday rule.

Shared by `GET /api/v1/orders/cutoff` (handler) and `POST /api/v1/orders`
(handler). Previously lived inside `app/agents/tools/order.py`; moved
here so both the cutoff-info endpoint and the order-placement handler
use the identical logic.

Contract:
- Before 8 PM IST → delivery = tomorrow (`cutoff_active=False`).
- At or after 8 PM IST → delivery = day after tomorrow (`cutoff_active=True`).
- If computed delivery lands on a Sunday, push to Monday (no-Sunday rule).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
_IST = IST  # kept for internal callers; the public export is IST
_CUTOFF_HOUR_IST = 20


def compute_delivery_date(now_utc: datetime | None = None) -> tuple[date, bool]:
    """Return `(delivery_date, cutoff_active)` per Plantiva's rules.

    Args:
        now_utc: Optional UTC datetime to compute against (for tests).
            Defaults to `datetime.now(tz=UTC)`.
    """
    reference = now_utc or datetime.now(tz=UTC)
    ist = reference.astimezone(_IST)
    cutoff_active = ist.hour >= _CUTOFF_HOUR_IST
    delivery = ist.date() + timedelta(days=2 if cutoff_active else 1)
    if delivery.weekday() == 6:  # Sunday
        delivery = delivery + timedelta(days=1)
    return delivery, cutoff_active


def today_ist(now_utc: datetime | None = None) -> date:
    """Return today's date in Asia/Kolkata.

    Used by notification jobs to stamp dedup keys with the IST date so
    a 19:00 reminder and a 07:00 confirm run on the same calendar day
    (in IST) land on distinct keys even though their UTC dates differ.
    ``now_utc`` lets tests pin a deterministic reference point.
    """
    reference = now_utc or datetime.now(tz=UTC)
    return reference.astimezone(_IST).date()
