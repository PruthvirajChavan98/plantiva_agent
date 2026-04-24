"""Staff dashboard — on-demand background actions (Phase 8).

These endpoints let staff trigger the Phase 5/6 scheduler jobs
manually, without waiting for the nightly cron window:

- ``POST /staff/actions/crm-recompute`` — run the CRM recompute
  immediately. Useful after a batch of orders has been marked
  ``delivered`` and staff want the dashboard's LTV / CRM status
  numbers refreshed without waiting until 02:00 IST.

- ``POST /staff/actions/reengagement`` — send the 10:00 IST at-risk
  reengagement blast on demand. Returns the ``NotifyResult`` so the UI
  can show `targeted / sent / failed / skipped_dedup`.

Both wrap the scheduler wrappers verbatim — **no new business logic
here**. That keeps the nightly cron and the on-demand button running
identical code paths, so operational behaviour is consistent.
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.schemas.envelope import OkEnvelope
from app.api.schemas.staff import StaffActionResultDTO
from app.services.crm import run_crm_recompute
from app.services.reengagement import run_reengagement_job

router = APIRouter()


@router.post(
    "/staff/actions/crm-recompute",
    response_model=OkEnvelope[StaffActionResultDTO],
)
async def trigger_crm_recompute(
    request: Request,
) -> OkEnvelope[StaffActionResultDTO]:
    """Recompute CRM denormals immediately."""
    result = await run_crm_recompute(request.app)
    detail = (
        f"scanned {result.customers_scanned}, "
        f"updated {result.customers_updated}, "
        f"skipped {result.customers_skipped}"
    )
    return OkEnvelope(
        data=StaffActionResultDTO(action="crm-recompute", detail=detail),
    )


@router.post(
    "/staff/actions/reengagement",
    response_model=OkEnvelope[StaffActionResultDTO],
)
async def trigger_reengagement(
    request: Request,
) -> OkEnvelope[StaffActionResultDTO]:
    """Send the reengagement blast to at-risk customers."""
    result = await run_reengagement_job(request.app)
    detail = (
        f"targeted {result.targeted}, "
        f"sent {result.sent}, "
        f"failed {result.failed}, "
        f"skipped_dedup {result.skipped_dedup}"
    )
    return OkEnvelope(
        data=StaffActionResultDTO(action="reengagement", detail=detail),
    )
