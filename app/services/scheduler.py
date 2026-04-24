"""APScheduler wiring — Phase 5 + Phase 6.

One ``AsyncIOScheduler`` per process, started in the FastAPI lifespan
and stopped in the ``finally`` block BEFORE the WAHA client / Redis /
DB engine are torn down. Four jobs, all on ``Asia/Kolkata``:

- 19:00  ``plantiva.notify.reminder``     → ``run_reminder_job`` (Phase 5)
- 07:00  ``plantiva.notify.confirm``      → ``run_confirm_job`` (Phase 5)
- 10:00  ``plantiva.notify.reengagement`` → ``run_reengagement_job`` (Phase 6)
- 02:00  ``plantiva.crm.recompute``       → ``run_crm_recompute`` (Phase 6)

``coalesce=True`` collapses missed fires into one; ``max_instances=1``
prevents a long-running job from overlapping with itself;
``misfire_grace_time=300`` (seconds) lets a recently-backed-up job
still run if we restart inside the grace window.

Job IDs were stable across the Phase 5 → Phase 6 transition — only
the wrapper bodies were swapped.

Job wrappers catch every exception and log ``scheduler.job_error`` so
a single failing job never takes the scheduler process down.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.services.crm import run_crm_recompute
from app.services.notifications import run_confirm_job, run_reminder_job
from app.services.reengagement import run_reengagement_job

if TYPE_CHECKING:
    from fastapi import FastAPI

_logger = structlog.get_logger(__name__)

_IST = "Asia/Kolkata"
_JOB_DEFAULTS = {
    "coalesce": True,
    "max_instances": 1,
    "misfire_grace_time": 300,
}


def build_scheduler(app: FastAPI) -> AsyncIOScheduler:
    """Return a scheduler with all four Phase 5 jobs registered.

    Caller is responsible for ``scheduler.start()`` and
    ``scheduler.shutdown(wait=False)`` — the lifespan owns that.
    """
    scheduler = AsyncIOScheduler(
        timezone=_IST, job_defaults=_JOB_DEFAULTS,
    )
    scheduler.add_job(
        _wrap_reminder,
        CronTrigger(hour=19, minute=0, timezone=_IST),
        id="plantiva.notify.reminder",
        args=[app],
    )
    scheduler.add_job(
        _wrap_confirm,
        CronTrigger(hour=7, minute=0, timezone=_IST),
        id="plantiva.notify.confirm",
        args=[app],
    )
    scheduler.add_job(
        _wrap_reengagement,
        CronTrigger(hour=10, minute=0, timezone=_IST),
        id="plantiva.notify.reengagement",
        args=[app],
    )
    scheduler.add_job(
        _wrap_crm_recompute,
        CronTrigger(hour=2, minute=0, timezone=_IST),
        id="plantiva.crm.recompute",
        args=[app],
    )
    return scheduler


async def _wrap_reminder(app: FastAPI) -> None:
    try:
        await run_reminder_job(app)
    except Exception:
        _logger.exception(
            "scheduler.job_error", job_id="plantiva.notify.reminder",
        )


async def _wrap_confirm(app: FastAPI) -> None:
    try:
        await run_confirm_job(app)
    except Exception:
        _logger.exception(
            "scheduler.job_error", job_id="plantiva.notify.confirm",
        )


async def _wrap_reengagement(app: FastAPI) -> None:
    try:
        await run_reengagement_job(app)
    except Exception:
        _logger.exception(
            "scheduler.job_error", job_id="plantiva.notify.reengagement",
        )


async def _wrap_crm_recompute(app: FastAPI) -> None:
    try:
        await run_crm_recompute(app)
    except Exception:
        _logger.exception(
            "scheduler.job_error", job_id="plantiva.crm.recompute",
        )
