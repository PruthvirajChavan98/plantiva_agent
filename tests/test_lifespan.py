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

        # Phase 5: scheduler attaches when `SCHEDULER_ENABLED` (default true).
        if app.state.settings.scheduler_enabled:
            assert hasattr(app.state, "scheduler"), "scheduler not wired"
            assert app.state.scheduler.running is True
            job_ids = {j.id for j in app.state.scheduler.get_jobs()}
            assert job_ids == {
                "plantiva.notify.reminder",
                "plantiva.notify.confirm",
                "plantiva.notify.reengagement",
                "plantiva.crm.recompute",
            }

    # Post-exit: scheduler must be stopped so a stray cron can't hit
    # torn-down dependencies.
    if getattr(app.state, "scheduler", None) is not None:
        assert app.state.scheduler.running is False
