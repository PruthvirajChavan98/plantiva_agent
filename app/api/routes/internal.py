"""``/internal/*`` routes — scheduler counterparts.

Every route here is gated by ``require_internal_auth`` (same
``INTERNAL_SHARED_SECRET`` bearer as ``/api/v1/*``). The scheduler
(``app/services/scheduler.py``) does NOT loop back through these
routes — it calls the service functions directly — but operators can
POST here to re-fire a job that missed its cron window, and Phase 9
partner integrations (if they ever touch write-side ops) would enter
through this surface.

Phase 5 shipped reminder + confirm. Phase 6 replaced the reengagement
+ CRM-recompute stubs with real jobs, preserving the route shapes.
"""

from __future__ import annotations

import structlog
from fastapi import APIRouter, Request

from app.api.schemas.envelope import OkEnvelope
from app.api.schemas.internal import (
    ConfirmNotifyRequest,
    CRMRecomputeResultDTO,
    NotifyResultDTO,
)
from app.services.crm import run_crm_recompute
from app.services.notifications import run_confirm_job, run_reminder_job
from app.services.reengagement import run_reengagement_job

router = APIRouter()
_logger = structlog.get_logger(__name__)


def _to_notify_dto(result: object) -> NotifyResultDTO:
    return NotifyResultDTO(
        targeted=result.targeted,  # type: ignore[attr-defined]
        sent=result.sent,  # type: ignore[attr-defined]
        failed=result.failed,  # type: ignore[attr-defined]
        skipped_dedup=result.skipped_dedup,  # type: ignore[attr-defined]
    )


@router.post("/notify/reminder", response_model=OkEnvelope[NotifyResultDTO])
async def notify_reminder(request: Request) -> OkEnvelope[NotifyResultDTO]:
    _logger.info("internal.notify.reminder.begin")
    result = await run_reminder_job(request.app)
    return OkEnvelope[NotifyResultDTO](data=_to_notify_dto(result))


@router.post("/notify/confirm", response_model=OkEnvelope[NotifyResultDTO])
async def notify_confirm(
    request: Request, payload: ConfirmNotifyRequest | None = None,
) -> OkEnvelope[NotifyResultDTO]:
    delivery_date = payload.delivery_date if payload is not None else None
    _logger.info(
        "internal.notify.confirm.begin",
        delivery_date=delivery_date.isoformat() if delivery_date else None,
    )
    result = await run_confirm_job(request.app, delivery_date=delivery_date)
    return OkEnvelope[NotifyResultDTO](data=_to_notify_dto(result))


@router.post(
    "/notify/reengagement", response_model=OkEnvelope[NotifyResultDTO],
)
async def notify_reengagement(
    request: Request,
) -> OkEnvelope[NotifyResultDTO]:
    """Phase 6 real handler — runs the at-risk reengagement job."""
    _logger.info("internal.notify.reengagement.begin")
    result = await run_reengagement_job(request.app)
    return OkEnvelope[NotifyResultDTO](data=_to_notify_dto(result))


@router.post(
    "/crm/recompute", response_model=OkEnvelope[CRMRecomputeResultDTO],
)
async def crm_recompute(
    request: Request,
) -> OkEnvelope[CRMRecomputeResultDTO]:
    """Phase 6 real handler — nightly CRM recompute, manually re-fireable."""
    _logger.info("internal.crm.recompute.begin")
    result = await run_crm_recompute(request.app)
    return OkEnvelope[CRMRecomputeResultDTO](
        data=CRMRecomputeResultDTO(
            customers_scanned=result.customers_scanned,
            customers_updated=result.customers_updated,
            customers_skipped=result.customers_skipped,
            started_at=result.started_at,
            finished_at=result.finished_at,
        ),
    )
