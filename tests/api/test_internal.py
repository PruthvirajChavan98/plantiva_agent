"""Tests for ``/internal/*`` routes — auth + delegation + stub shape."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from app.services.notifications import NotifyResult

if TYPE_CHECKING:
    import httpx
    from fastapi import FastAPI


class TestAuth:
    async def test_reminder_without_bearer_is_401(
        self, api_client_unauthed: httpx.AsyncClient,
    ) -> None:
        response = await api_client_unauthed.post("/internal/notify/reminder")
        assert response.status_code == 401

    async def test_reminder_with_wrong_bearer_is_401(
        self, api_client_unauthed: httpx.AsyncClient,
    ) -> None:
        response = await api_client_unauthed.post(
            "/internal/notify/reminder",
            headers={"Authorization": "Bearer wrong"},
        )
        assert response.status_code == 401


class TestReminderRoute:
    async def test_valid_bearer_delegates_and_returns_envelope(
        self,
        api_client: httpx.AsyncClient,
        app_under_test: FastAPI,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        captured: dict[str, Any] = {}

        async def fake_run_reminder(app: Any) -> NotifyResult:
            captured["app"] = app
            return NotifyResult(
                targeted=4, sent=3, failed=1, skipped_dedup=0,
            )

        monkeypatch.setattr(
            "app.api.routes.internal.run_reminder_job", fake_run_reminder,
        )

        response = await api_client.post("/internal/notify/reminder")
        assert response.status_code == 200
        body = response.json()
        assert body == {
            "ok": True,
            "data": {
                "targeted": 4, "sent": 3, "failed": 1, "skipped_dedup": 0,
            },
        }
        assert captured["app"] is app_under_test


class TestConfirmRoute:
    async def test_no_body_defaults_to_today_ist(
        self,
        api_client: httpx.AsyncClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        captured: dict[str, Any] = {}

        async def fake_run_confirm(app: Any, delivery_date: Any = None) -> NotifyResult:
            _ = app
            captured["delivery_date"] = delivery_date
            return NotifyResult(targeted=0, sent=0, failed=0, skipped_dedup=0)

        monkeypatch.setattr(
            "app.api.routes.internal.run_confirm_job", fake_run_confirm,
        )
        response = await api_client.post("/internal/notify/confirm")
        assert response.status_code == 200
        assert captured["delivery_date"] is None

    async def test_body_delivery_date_is_passed_through(
        self,
        api_client: httpx.AsyncClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        captured: dict[str, Any] = {}

        async def fake_run_confirm(app: Any, delivery_date: Any = None) -> NotifyResult:
            _ = app
            captured["delivery_date"] = delivery_date
            return NotifyResult(targeted=1, sent=1, failed=0, skipped_dedup=0)

        monkeypatch.setattr(
            "app.api.routes.internal.run_confirm_job", fake_run_confirm,
        )
        response = await api_client.post(
            "/internal/notify/confirm",
            json={"delivery_date": "2026-05-01"},
        )
        assert response.status_code == 200
        assert captured["delivery_date"].isoformat() == "2026-05-01"


class TestReengagementRoute:
    async def test_valid_bearer_delegates_to_reengagement_job(
        self,
        api_client: httpx.AsyncClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def fake_reengage(app: Any) -> NotifyResult:
            _ = app
            return NotifyResult(targeted=2, sent=2, failed=0, skipped_dedup=0)

        monkeypatch.setattr(
            "app.api.routes.internal.run_reengagement_job", fake_reengage,
        )
        response = await api_client.post("/internal/notify/reengagement")
        assert response.status_code == 200
        assert response.json() == {
            "ok": True,
            "data": {
                "targeted": 2, "sent": 2, "failed": 0, "skipped_dedup": 0,
            },
        }


class TestCRMRecomputeRoute:
    async def test_valid_bearer_delegates_to_recompute_job(
        self,
        api_client: httpx.AsyncClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from datetime import UTC, datetime  # noqa: PLC0415

        from app.services.crm import CRMRecomputeResult  # noqa: PLC0415

        started = datetime(2026, 4, 20, 2, 0, tzinfo=UTC)
        finished = datetime(2026, 4, 20, 2, 0, 5, tzinfo=UTC)

        async def fake_recompute(app: Any) -> CRMRecomputeResult:
            _ = app
            return CRMRecomputeResult(
                customers_scanned=10, customers_updated=9, customers_skipped=1,
                started_at=started, finished_at=finished,
            )

        monkeypatch.setattr(
            "app.api.routes.internal.run_crm_recompute", fake_recompute,
        )
        response = await api_client.post("/internal/crm/recompute")
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["customers_scanned"] == 10
        assert data["customers_updated"] == 9
        assert data["customers_skipped"] == 1

    async def test_auth_still_enforced_on_phase_6_routes(
        self, api_client_unauthed: httpx.AsyncClient,
    ) -> None:
        for path in ("/internal/notify/reengagement", "/internal/crm/recompute"):
            response = await api_client_unauthed.post(path)
            assert response.status_code == 401, path
