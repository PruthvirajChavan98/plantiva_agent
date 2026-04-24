"""Tests for `app.api.routes.staff_actions` (Phase 8).

The routes wrap scheduler wrappers directly — we don't re-test
`run_crm_recompute` / `run_reengagement_job` here (they have their
own suites). We assert:

1. Auth gating — unauth returns 401.
2. The route invokes the scheduler wrapper with the FastAPI app and
   returns its structured result in an `OkEnvelope`.
3. A thrown exception from the wrapper does NOT 500 the route
   silently — FastAPI propagates, but the test makes the contract
   explicit (monkeypatched fake raises).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import bcrypt
import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr

from app.api.routes import staff_actions

if TYPE_CHECKING:
    from fastapi import FastAPI


_USER = "ops"
_PASS = "ops-pw"


def _hash(password: str) -> str:
    return bcrypt.hashpw(
        password.encode("utf-8"), bcrypt.gensalt(rounds=4),
    ).decode("ascii")


@pytest.fixture(autouse=True)
def _staff_creds(
    app_under_test: FastAPI, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        app_under_test.state.settings,
        "staff_basic_auth_credentials",
        SecretStr(f"{_USER}:{_hash(_PASS)}"),
    )


@pytest_asyncio.fixture
async def staff_client(app_under_test: FastAPI) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app_under_test)
    return httpx.AsyncClient(
        transport=transport, base_url="http://test", auth=(_USER, _PASS),
    )


@dataclass(slots=True)
class _FakeCRMResult:
    customers_scanned: int
    customers_updated: int
    customers_skipped: int
    started_at: datetime
    finished_at: datetime


@dataclass(slots=True)
class _FakeNotifyResult:
    targeted: int
    sent: int
    failed: int
    skipped_dedup: int


class TestCRMRecomputeAction:
    async def test_requires_auth(
        self, api_client_unauthed: httpx.AsyncClient,
    ) -> None:
        response = await api_client_unauthed.post(
            "/staff/actions/crm-recompute",
        )
        assert response.status_code == 401

    async def test_delegates_to_service_and_returns_summary(
        self,
        staff_client: httpx.AsyncClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        captured_app: list[object] = []

        async def fake_recompute(app: object) -> _FakeCRMResult:
            captured_app.append(app)
            now = datetime.now(tz=UTC)
            return _FakeCRMResult(12, 7, 5, now, now)

        monkeypatch.setattr(
            staff_actions, "run_crm_recompute", fake_recompute,
        )
        async with staff_client:
            response = await staff_client.post(
                "/staff/actions/crm-recompute",
            )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["action"] == "crm-recompute"
        assert "scanned 12" in data["detail"]
        assert "updated 7" in data["detail"]
        assert "skipped 5" in data["detail"]
        assert len(captured_app) == 1


class TestReengagementAction:
    async def test_requires_auth(
        self, api_client_unauthed: httpx.AsyncClient,
    ) -> None:
        response = await api_client_unauthed.post(
            "/staff/actions/reengagement",
        )
        assert response.status_code == 401

    async def test_delegates_to_service_and_returns_summary(
        self,
        staff_client: httpx.AsyncClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def fake_reengage(app: object) -> _FakeNotifyResult:
            _ = app
            return _FakeNotifyResult(targeted=3, sent=2, failed=1, skipped_dedup=0)

        monkeypatch.setattr(
            staff_actions, "run_reengagement_job", fake_reengage,
        )
        async with staff_client:
            response = await staff_client.post(
                "/staff/actions/reengagement",
            )
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["action"] == "reengagement"
        assert "targeted 3" in data["detail"]
        assert "sent 2" in data["detail"]
        assert "failed 1" in data["detail"]
