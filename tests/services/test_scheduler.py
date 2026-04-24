"""Tests for ``app.services.scheduler.build_scheduler``.

Scheduler is constructed against a duck-typed app — the function under
test only uses ``app`` as an argument it passes to job wrappers, so a
``SimpleNamespace`` is enough. We don't start the scheduler here; start
+ shutdown are owned by the lifespan and covered by ``test_lifespan``.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from apscheduler.triggers.cron import CronTrigger

from app.services import scheduler as scheduler_mod
from app.services.scheduler import build_scheduler


def _fake_app() -> Any:
    return SimpleNamespace(state=SimpleNamespace())


class TestJobRegistration:
    def test_registers_four_jobs_with_expected_ids(self) -> None:
        sch = build_scheduler(_fake_app())
        ids = {j.id for j in sch.get_jobs()}
        assert ids == {
            "plantiva.notify.reminder",
            "plantiva.notify.confirm",
            "plantiva.notify.reengagement",
            "plantiva.crm.recompute",
        }

    def test_timezone_is_asia_kolkata(self) -> None:
        sch = build_scheduler(_fake_app())
        assert str(sch.timezone) == "Asia/Kolkata"

    @pytest.mark.parametrize(
        ("job_id", "expected_hour"),
        [
            ("plantiva.notify.reminder", 19),
            ("plantiva.notify.confirm", 7),
            ("plantiva.notify.reengagement", 10),
            ("plantiva.crm.recompute", 2),
        ],
    )
    def test_cron_hours_match_spec(
        self, job_id: str, expected_hour: int,
    ) -> None:
        sch = build_scheduler(_fake_app())
        job = sch.get_job(job_id)
        assert job is not None
        trigger = job.trigger
        assert isinstance(trigger, CronTrigger)
        # CronTrigger stores fields as a list keyed by name.
        hour_field = next(f for f in trigger.fields if f.name == "hour")
        assert str(hour_field) == str(expected_hour)

    def test_scheduler_configured_with_expected_job_defaults(self) -> None:
        """APScheduler applies defaults at job-run time from this dict."""
        sch = build_scheduler(_fake_app())
        defaults = sch._job_defaults  # noqa: SLF001 — stable API surface
        assert defaults["coalesce"] is True
        assert defaults["max_instances"] == 1
        assert defaults["misfire_grace_time"] == 300


class TestJobWrappersSwallowExceptions:
    async def test_reminder_wrapper_logs_and_does_not_raise(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def blow_up(_app: Any) -> None:
            raise RuntimeError("boom")

        monkeypatch.setattr(
            scheduler_mod, "run_reminder_job", blow_up,
        )
        # Must not raise.
        await scheduler_mod._wrap_reminder(_fake_app())

    async def test_confirm_wrapper_logs_and_does_not_raise(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def blow_up(_app: Any, delivery_date: Any = None) -> None:
            _ = delivery_date
            raise RuntimeError("boom")

        monkeypatch.setattr(
            scheduler_mod, "run_confirm_job", blow_up,
        )
        await scheduler_mod._wrap_confirm(_fake_app())

    async def test_reengagement_wrapper_swallows_exceptions(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def blow_up(_app: Any) -> None:
            raise RuntimeError("at-risk query failed")

        monkeypatch.setattr(
            scheduler_mod, "run_reengagement_job", blow_up,
        )
        await scheduler_mod._wrap_reengagement(_fake_app())

    async def test_crm_recompute_wrapper_swallows_exceptions(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def blow_up(_app: Any) -> None:
            raise RuntimeError("aggregate failed")

        monkeypatch.setattr(
            scheduler_mod, "run_crm_recompute", blow_up,
        )
        await scheduler_mod._wrap_crm_recompute(_fake_app())
