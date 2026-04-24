"""Tests for the Phase 8 CSP coverage on /staff/* responses."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    import httpx
    from fastapi import FastAPI


async def test_staff_static_csp_is_locked_down(
    api_client_unauthed: httpx.AsyncClient,
) -> None:
    # 404 on missing asset still carries CSP — middleware runs regardless.
    response = await api_client_unauthed.get("/staff/static/index.html")
    csp = response.headers.get("content-security-policy", "")
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'self'" in csp
    # Phase 7 permissive wildcard must not leak onto the staff surface.
    assert "frame-ancestors *" not in csp
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert (
        response.headers.get("referrer-policy")
        == "strict-origin-when-cross-origin"
    )


async def test_staff_api_routes_also_get_csp(
    api_client_unauthed: httpx.AsyncClient,
) -> None:
    # JSON responses from /staff/* routes must carry CSP too — the same
    # header protects against clickjacking of the dashboard HTML that
    # references these endpoints.
    response = await api_client_unauthed.get("/staff/orders/by-date")
    csp = response.headers.get("content-security-policy", "")
    assert "default-src 'self'" in csp


async def test_staff_frame_ancestors_honors_setting(
    api_client_unauthed: httpx.AsyncClient,
    app_under_test: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        app_under_test.state.settings,
        "staff_frame_ancestors",
        "'self' https://ops.plantiva.example.com",
    )
    response = await api_client_unauthed.get("/staff/static/index.html")
    csp = response.headers.get("content-security-policy", "")
    assert (
        "frame-ancestors 'self' https://ops.plantiva.example.com" in csp
    )


async def test_non_staff_non_widget_paths_skip_csp(
    api_client_unauthed: httpx.AsyncClient,
) -> None:
    response = await api_client_unauthed.get("/health")
    assert "content-security-policy" not in {
        k.lower() for k in response.headers
    }
