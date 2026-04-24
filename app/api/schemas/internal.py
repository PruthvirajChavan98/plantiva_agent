"""DTOs for ``/internal/*`` routes (Phase 5 + Phase 6).

These routes are a manual re-fire / operator surface for the same
notification + CRM jobs the APScheduler runs on cron. They share
``/api/v1/*``'s ``OkEnvelope`` wrapper and ``require_internal_auth``
dep. Phase 9 MCP server may surface a subset, but not as of Phase 6.
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field


class NotifyResultDTO(BaseModel):
    """Outcome of a notification-job run — mirrors ``NotifyResult``."""

    targeted: int
    sent: int
    failed: int
    skipped_dedup: int


class ConfirmNotifyRequest(BaseModel):
    """Optional override body for ``POST /internal/notify/confirm``."""

    delivery_date: date | None = Field(
        default=None,
        description="Run the confirm job against this delivery date instead of today-IST.",
    )


class CRMRecomputeResultDTO(BaseModel):
    """Outcome of a ``POST /internal/crm/recompute`` run (Phase 6)."""

    customers_scanned: int
    customers_updated: int
    customers_skipped: int
    started_at: datetime
    finished_at: datetime
