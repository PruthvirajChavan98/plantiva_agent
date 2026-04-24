"""Tests for `app.api.deps.require_staff_basic`.

Mounts a throwaway `/api/v1/_staff_probe` route protected by the Basic
auth dep, then exercises every rejection path and the happy path.

Fast bcrypt — we compute hashes with `rounds=4` (the lowest legal value)
so the test suite doesn't spend 300 ms per hash against the production
`rounds=12` default. The produced hash still round-trips through
`bcrypt.checkpw`, which is the only thing the dependency cares about.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import bcrypt
import pytest
from fastapi import APIRouter, Depends
from pydantic import SecretStr

from app.api.deps import require_staff_basic

if TYPE_CHECKING:
    import httpx
    from fastapi import FastAPI


_PROBE_PATH = "/api/v1/_staff_probe"


def _ensure_probe_registered(app: FastAPI) -> None:
    if getattr(app.state, "_staff_probe_registered", False):
        return
    router = APIRouter()

    @router.get(_PROBE_PATH)
    async def _probe(
        principal: str = Depends(require_staff_basic),
    ) -> dict[str, str]:
        return {"principal": principal}

    app.include_router(router)
    app.state._staff_probe_registered = True


def _hash(password: str) -> str:
    """Return a bcrypt hash at the lowest legal cost (fast tests)."""
    return bcrypt.hashpw(
        password.encode("utf-8"), bcrypt.gensalt(rounds=4),
    ).decode("ascii")


@pytest.fixture(autouse=True)
def _register_probe(app_under_test: FastAPI) -> None:
    _ensure_probe_registered(app_under_test)


@pytest.fixture
def staff_creds(
    app_under_test: FastAPI, monkeypatch: pytest.MonkeyPatch,
) -> tuple[str, str, str, str]:
    """Patch settings with a two-user CSV and return the plaintext pairs.

    Returns `(user_a, pass_a, user_b, pass_b)`.
    """
    user_a, pass_a = "alice", "alice-pw"
    user_b, pass_b = "bob",   "bob-pw"
    csv = f"{user_a}:{_hash(pass_a)},{user_b}:{_hash(pass_b)}"
    monkeypatch.setattr(
        app_under_test.state.settings,
        "staff_basic_auth_credentials",
        SecretStr(csv),
    )
    return user_a, pass_a, user_b, pass_b


class TestRequireStaffBasic:
    async def test_valid_credentials_pass(
        self,
        api_client_unauthed: httpx.AsyncClient,
        staff_creds: tuple[str, str, str, str],
    ) -> None:
        user, password, _, _ = staff_creds
        response = await api_client_unauthed.get(
            _PROBE_PATH, auth=(user, password),
        )
        assert response.status_code == 200, response.text
        assert response.json() == {"principal": user}

    async def test_second_user_also_passes(
        self,
        api_client_unauthed: httpx.AsyncClient,
        staff_creds: tuple[str, str, str, str],
    ) -> None:
        _, _, user_b, pass_b = staff_creds
        response = await api_client_unauthed.get(
            _PROBE_PATH, auth=(user_b, pass_b),
        )
        assert response.status_code == 200
        assert response.json() == {"principal": user_b}

    async def test_missing_header_returns_401(
        self,
        api_client_unauthed: httpx.AsyncClient,
        staff_creds: tuple[str, str, str, str],  # noqa: ARG002
    ) -> None:
        response = await api_client_unauthed.get(_PROBE_PATH)
        assert response.status_code == 401
        www = response.headers.get("WWW-Authenticate", "")
        assert www.lower().startswith("basic")
        assert 'realm="Plantiva Staff"' in www

    async def test_wrong_scheme_returns_401(
        self,
        api_client_unauthed: httpx.AsyncClient,
        staff_creds: tuple[str, str, str, str],  # noqa: ARG002
    ) -> None:
        response = await api_client_unauthed.get(
            _PROBE_PATH, headers={"Authorization": "Bearer something"},
        )
        assert response.status_code == 401

    async def test_wrong_password_returns_401(
        self,
        api_client_unauthed: httpx.AsyncClient,
        staff_creds: tuple[str, str, str, str],
    ) -> None:
        user, _, _, _ = staff_creds
        response = await api_client_unauthed.get(
            _PROBE_PATH, auth=(user, "not-the-password"),
        )
        assert response.status_code == 401

    async def test_unknown_user_returns_401(
        self,
        api_client_unauthed: httpx.AsyncClient,
        staff_creds: tuple[str, str, str, str],  # noqa: ARG002
    ) -> None:
        response = await api_client_unauthed.get(
            _PROBE_PATH, auth=("mallory", "whatever"),
        )
        assert response.status_code == 401

    async def test_empty_credentials_setting_rejects_all(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            app_under_test.state.settings,
            "staff_basic_auth_credentials",
            SecretStr(""),
        )
        response = await api_client_unauthed.get(
            _PROBE_PATH, auth=("alice", "anything"),
        )
        assert response.status_code == 401

    async def test_malformed_hash_in_settings_does_not_500(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # A hash that isn't a valid bcrypt string must not crash the
        # dependency. bcrypt.checkpw raises ValueError on malformed
        # hashes — we want safe-fail to 401, never 500.
        monkeypatch.setattr(
            app_under_test.state.settings,
            "staff_basic_auth_credentials",
            SecretStr("alice:not-a-real-bcrypt-hash"),
        )
        response = await api_client_unauthed.get(
            _PROBE_PATH, auth=("alice", "anything"),
        )
        assert response.status_code == 401
