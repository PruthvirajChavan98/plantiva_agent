"""Tests for `app.api.deps.require_internal_auth` via a throwaway protected route.

Mounts a temporary `/api/v1/_auth_probe` route protected by the auth
dep, hits it with various Authorization header values, asserts expected
HTTP status and body.

The probe route is added at module import time (NOT in a fixture) so
the ASGI transport sees it. Probe is idempotent — re-registering is
harmless because we use the same router tag.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi import APIRouter, Depends

from app.api.deps import require_internal_auth

if TYPE_CHECKING:
    import httpx
    from fastapi import FastAPI


_PROBE_PATH = "/api/v1/_auth_probe"


def _ensure_probe_registered(app: FastAPI) -> None:
    """Register the probe route once per app instance."""
    if getattr(app.state, "_auth_probe_registered", False):
        return
    router = APIRouter()

    @router.get(_PROBE_PATH)
    async def _probe() -> dict[str, bool]:
        return {"ok": True}

    app.include_router(
        router,
        dependencies=[Depends(require_internal_auth)],
    )
    app.state._auth_probe_registered = True


@pytest.fixture(autouse=True)
def _register_probe(app_under_test: FastAPI) -> None:
    _ensure_probe_registered(app_under_test)


class TestRequireInternalAuth:
    async def test_authed_request_passes(self, api_client: httpx.AsyncClient) -> None:
        response = await api_client.get(_PROBE_PATH)
        assert response.status_code == 200
        assert response.json() == {"ok": True}

    async def test_missing_header_returns_401(
        self, api_client_unauthed: httpx.AsyncClient,
    ) -> None:
        response = await api_client_unauthed.get(_PROBE_PATH)
        assert response.status_code == 401
        assert response.headers.get("WWW-Authenticate", "").lower().startswith("bearer")

    async def test_wrong_scheme_returns_401(
        self, api_client_unauthed: httpx.AsyncClient,
    ) -> None:
        response = await api_client_unauthed.get(
            _PROBE_PATH, headers={"Authorization": "Basic user:pass"},
        )
        assert response.status_code == 401

    async def test_wrong_bearer_token_returns_401(
        self, api_client_unauthed: httpx.AsyncClient,
    ) -> None:
        response = await api_client_unauthed.get(
            _PROBE_PATH, headers={"Authorization": "Bearer wrong-token-value"},
        )
        assert response.status_code == 401

    async def test_empty_bearer_returns_401(
        self, api_client_unauthed: httpx.AsyncClient,
    ) -> None:
        response = await api_client_unauthed.get(
            _PROBE_PATH, headers={"Authorization": "Bearer "},
        )
        assert response.status_code == 401
