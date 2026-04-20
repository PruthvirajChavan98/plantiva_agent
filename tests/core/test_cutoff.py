"""Tests for `app.core.cutoff.compute_delivery_date` — 8 PM IST + no-Sunday rule.

Moved from `tests/agents/tools/test_order.py::TestComputeDeliveryDate` as
part of Phase 2.5 — the helper itself relocated from `app.agents.tools.order`
to `app.core.cutoff` so both the orders route and the cutoff route can
use it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.core.cutoff import compute_delivery_date

_IST = ZoneInfo("Asia/Kolkata")


class TestComputeDeliveryDate:
    def test_before_cutoff_is_tomorrow(self) -> None:
        # 2026-04-20 Monday 10:00 IST → delivery Tuesday 2026-04-21, cutoff inactive.
        now = datetime(2026, 4, 20, 10, 0, tzinfo=_IST)
        delivery, active = compute_delivery_date(now.astimezone(UTC))
        assert delivery.isoformat() == "2026-04-21"
        assert active is False

    def test_after_cutoff_is_day_after(self) -> None:
        # 2026-04-20 Monday 21:00 IST → delivery Wednesday 2026-04-22.
        now = datetime(2026, 4, 20, 21, 0, tzinfo=_IST)
        delivery, active = compute_delivery_date(now.astimezone(UTC))
        assert delivery.isoformat() == "2026-04-22"
        assert active is True

    def test_friday_after_cutoff_skips_sunday_to_monday(self) -> None:
        # Friday 2026-04-24 21:00 IST → would-be Sunday 26 → Monday 27.
        now = datetime(2026, 4, 24, 21, 0, tzinfo=_IST)
        delivery, active = compute_delivery_date(now.astimezone(UTC))
        assert delivery.isoformat() == "2026-04-27"
        assert active is True

    def test_saturday_before_cutoff_skips_sunday_to_monday(self) -> None:
        # Saturday 2026-04-25 12:00 IST → would-be Sunday 26 → Monday 27.
        now = datetime(2026, 4, 25, 12, 0, tzinfo=_IST)
        delivery, active = compute_delivery_date(now.astimezone(UTC))
        assert delivery.isoformat() == "2026-04-27"
        assert active is False
