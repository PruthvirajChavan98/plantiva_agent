"""Tests for the Phase 7.5 tightened CSP on /widget/* responses."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    import httpx
    from fastapi import FastAPI


async def test_widget_csp_header_is_locked_down(
    api_client_unauthed: httpx.AsyncClient,
) -> None:
    response = await api_client_unauthed.get("/widget/static/index.html")
    # Even 404 responses carry the CSP header — middleware runs regardless.
    csp = response.headers.get("content-security-policy", "")
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'self'" in csp
    # Phase 7 permissive `frame-ancestors *` must NOT be present.
    assert "frame-ancestors *" not in csp


async def test_widget_hardening_headers_present(
    api_client_unauthed: httpx.AsyncClient,
) -> None:
    response = await api_client_unauthed.get("/widget/static/index.html")
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert (
        response.headers.get("referrer-policy")
        == "strict-origin-when-cross-origin"
    )


async def test_widget_frame_ancestors_honors_setting(
    api_client_unauthed: httpx.AsyncClient,
    app_under_test: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        app_under_test.state.settings,
        "widget_frame_ancestors",
        "'self' https://plantiva.example.com",
    )
    response = await api_client_unauthed.get("/widget/static/index.html")
    csp = response.headers.get("content-security-policy", "")
    assert "frame-ancestors 'self' https://plantiva.example.com" in csp


async def test_non_widget_paths_do_not_get_widget_csp(
    api_client_unauthed: httpx.AsyncClient,
) -> None:
    response = await api_client_unauthed.get("/health")
    assert "content-security-policy" not in {
        k.lower() for k in response.headers
    }
