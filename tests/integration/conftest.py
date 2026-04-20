"""Integration-test fixtures.

Reuse the session-scoped ``app_under_test`` + ``api_client_unauthed``
fixtures from ``tests/api/conftest.py`` by re-exporting them.
Compiles the real graph once and attaches it to ``app.state.graph``
so webhook routes can invoke it.

Groq mocks live in individual test modules (they vary per scenario).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import pytest_asyncio
from _pytest.monkeypatch import MonkeyPatch

from app.agents.graph import build_graph

# Re-export shared fixtures so pytest picks them up in this package.
from tests.api.conftest import (  # noqa: F401
    api_client,
    api_client_unauthed,
    app_under_test,
)

if TYPE_CHECKING:
    from fastapi import FastAPI


@pytest_asyncio.fixture(loop_scope="session")
async def integration_app(app_under_test: FastAPI) -> AsyncIterator[FastAPI]:  # noqa: F811
    """Attach a real compiled graph (no checkpointer) to the shared app."""
    graph = build_graph()
    app_under_test.state.graph = graph
    try:
        yield app_under_test
    finally:
        if hasattr(app_under_test.state, "graph"):
            del app_under_test.state.graph


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def monkeypatch_session() -> AsyncIterator[MonkeyPatch]:
    """Session-scoped monkeypatch for integration-test LLM stubs."""
    mp = MonkeyPatch()
    try:
        yield mp
    finally:
        mp.undo()
