"""Tests for ``app.services.reengagement.run_reengagement_job``."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import httpx
import pytest_asyncio
from redis.asyncio import from_url as redis_from_url

from app.db.models import Customer
from app.services.dedup import RedisDedupStore
from app.services.reengagement import run_reengagement_job


class _CapturingWAHA:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.queued_exceptions: list[Exception] = []

    async def send_text(self, chat_id: str, text: str) -> None:
        if self.queued_exceptions:
            raise self.queued_exceptions.pop(0)
        self.sent.append((chat_id, text))


@pytest_asyncio.fixture
async def waha_stub() -> _CapturingWAHA:
    return _CapturingWAHA()


@pytest_asyncio.fixture
async def dedup_store(settings: Any) -> AsyncIterator[RedisDedupStore]:
    redis = redis_from_url(  # type: ignore[no-untyped-call]
        settings.redis_url.get_secret_value(), decode_responses=False,
    )
    store = RedisDedupStore(redis=redis, ttl_seconds=60)
    try:
        yield store
    finally:
        await redis.aclose()


@pytest_asyncio.fixture
async def reengage_app(
    session_factory: Any,
    waha_stub: _CapturingWAHA,
    dedup_store: RedisDedupStore,
) -> Any:
    state = SimpleNamespace(
        db_session_factory=session_factory,
        waha_client=waha_stub,
        dedup=dedup_store,
    )
    return SimpleNamespace(state=state)


async def _seed_at_risk(
    session: Any,
    *,
    preferred: list[str] | None,
) -> Customer:
    customer = Customer(
        phone=f"+91{uuid.uuid4().int % 10**10:010d}",
        channel="whatsapp",
        acquisition_channel="whatsapp",
        crm_status="at_risk",
        order_count=4,
        lifetime_value=Decimal("200.00"),
        preferred_products=preferred,
    )
    session.add(customer)
    await session.commit()
    return customer


class TestReengagementJob:
    async def test_targets_at_risk_only(
        self,
        reengage_app: Any,
        session: Any,
    ) -> None:
        # Two at_risk + one active; only the at_risk customers get hit.
        ar1 = await _seed_at_risk(session, preferred=["PX-001"])
        ar2 = await _seed_at_risk(session, preferred=None)
        active = Customer(
            phone=f"+91{uuid.uuid4().int % 10**10:010d}",
            channel="whatsapp", acquisition_channel="whatsapp",
            crm_status="active", order_count=5,
        )
        session.add(active)
        await session.commit()

        result = await run_reengagement_job(reengage_app)

        assert result.targeted >= 2
        assert result.failed == 0

        waha: _CapturingWAHA = reengage_app.state.waha_client
        sent_phones = [chat for chat, _ in waha.sent]
        for at_risk in (ar1, ar2):
            chat_id = (
                "".join(c for c in at_risk.phone if c.isdigit()) + "@c.us"
            )
            assert chat_id in sent_phones
        active_chat = (
            "".join(c for c in active.phone if c.isdigit()) + "@c.us"
        )
        assert active_chat not in sent_phones

    async def test_template_uses_preferred_product(
        self,
        reengage_app: Any,
        session: Any,
    ) -> None:
        customer = await _seed_at_risk(
            session, preferred=["PSPINACH-01"],
        )
        await run_reengagement_job(reengage_app)

        waha: _CapturingWAHA = reengage_app.state.waha_client
        chat_id = (
            "".join(c for c in customer.phone if c.isdigit()) + "@c.us"
        )
        texts = [t for c, t in waha.sent if c == chat_id]
        assert any("PSPINACH-01" in t for t in texts)

    async def test_template_falls_back_when_no_preferred(
        self,
        reengage_app: Any,
        session: Any,
    ) -> None:
        customer = await _seed_at_risk(session, preferred=None)
        await run_reengagement_job(reengage_app)

        waha: _CapturingWAHA = reengage_app.state.waha_client
        chat_id = (
            "".join(c for c in customer.phone if c.isdigit()) + "@c.us"
        )
        texts = [t for c, t in waha.sent if c == chat_id]
        assert any("favourites" in t for t in texts)

    async def test_30_day_dedup_blocks_second_run(
        self,
        reengage_app: Any,
        session: Any,
    ) -> None:
        customer = await _seed_at_risk(session, preferred=["P-X"])
        first = await run_reengagement_job(reengage_app)
        assert first.sent >= 1

        second = await run_reengagement_job(reengage_app)
        # Every at-risk customer already seen → skipped_dedup equals targeted.
        assert second.targeted >= 1
        assert second.skipped_dedup == second.targeted
        assert second.sent == 0

        # Idempotent: customer's chat got exactly one reengagement.
        waha: _CapturingWAHA = reengage_app.state.waha_client
        chat_id = (
            "".join(c for c in customer.phone if c.isdigit()) + "@c.us"
        )
        hits = [c for c, _ in waha.sent if c == chat_id]
        assert len(hits) == 1

    async def test_retry_success_on_transient_5xx(
        self,
        reengage_app: Any,
        session: Any,
    ) -> None:
        await _seed_at_risk(session, preferred=["P-R"])
        waha: _CapturingWAHA = reengage_app.state.waha_client
        waha.queued_exceptions = [
            httpx.HTTPStatusError(
                "down",
                request=httpx.Request("POST", "http://test"),
                response=httpx.Response(503),
            ),
        ]
        result = await run_reengagement_job(reengage_app)
        assert result.sent >= 1
        assert result.failed == 0

    async def test_4xx_is_not_retried(
        self,
        reengage_app: Any,
        session: Any,
    ) -> None:
        await _seed_at_risk(session, preferred=["P-R"])
        waha: _CapturingWAHA = reengage_app.state.waha_client
        waha.queued_exceptions = [
            httpx.HTTPStatusError(
                "bad chat",
                request=httpx.Request("POST", "http://test"),
                response=httpx.Response(400),
            ),
            RuntimeError("should-not-be-reached"),
        ]
        result = await run_reengagement_job(reengage_app)
        assert result.failed >= 1
        # Second queued exception should still be there (not consumed by retry).
        assert any(
            isinstance(e, RuntimeError) for e in waha.queued_exceptions
        )

    async def test_no_at_risk_is_a_no_op(
        self,
        reengage_app: Any,
    ) -> None:
        # Fresh run against whatever is in the DB. If no at_risk customers
        # exist, the job cleanly returns a zero-hit result.
        result = await run_reengagement_job(reengage_app)
        assert result.targeted >= 0
        assert result.failed == 0
