"""Smoke tests for `app.main.lifespan` — wiring only.

These run the real lifespan context (Postgres + Redis must be up) and
assert every attribute the rest of the app depends on is present on
`app.state`. Route behavior is covered by `tests/api/` — here we just
check that startup didn't silently skip a wiring step.
"""

from __future__ import annotations

import pytest

from app.main import app, lifespan

pytestmark = pytest.mark.asyncio


async def test_lifespan_attaches_graph_and_http_client() -> None:
    async with lifespan(app):
        assert hasattr(app.state, "graph"), "build_graph not wired into lifespan"
        assert hasattr(app.state, "http_client")
        assert hasattr(app.state, "waha_client"), "WAHAClient not wired into lifespan"
        assert hasattr(app.state, "checkpointer")
        assert hasattr(app.state, "settings")
        assert hasattr(app.state, "db_engine")
        assert hasattr(app.state, "db_session_factory")

        compiled = app.state.graph
        node_names = set(compiled.nodes.keys())
        for expected in ("supervisor", "order_agent", "faq_agent", "payment_agent"):
            assert expected in node_names
