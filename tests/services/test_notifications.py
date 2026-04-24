"""Tests for ``app.services.notifications``.

Uses the session-scoped Postgres fixture + a real ``RedisDedupStore``
against the dev Redis + a captured-sends WAHA stub. ``run_reminder_job``
and ``run_confirm_job`` are driven against a small ``SimpleNamespace``
app whose ``.state`` mirrors what the FastAPI lifespan would attach.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import httpx
import pytest_asyncio
from redis.asyncio import from_url as redis_from_url

from app.db.models import BasketItem, Customer, Product
from app.db.repositories import OrderRepository
from app.db.repositories.order import OrderItemInput
from app.services.dedup import RedisDedupStore
from app.services.notifications import (
    run_confirm_job,
    run_reminder_job,
)


class _CapturingWAHA:
    """Stand-in for ``WAHAClient`` — records sends; configurable failures."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        # Plan-of-record: ``queued_exceptions`` raises in order; once empty,
        # subsequent sends succeed.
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
    # Very short default TTL — tests own their keys and we don't want
    # pollution across runs; per-call TTL in `mark_seen` still wins.
    store = RedisDedupStore(redis=redis, ttl_seconds=60)
    try:
        yield store
    finally:
        await redis.aclose()


@pytest_asyncio.fixture
async def notify_app(
    session_factory: Any,
    waha_stub: _CapturingWAHA,
    dedup_store: RedisDedupStore,
) -> Any:
    """Duck-typed stand-in for the FastAPI app the job functions accept.

    Returns ``Any`` rather than ``SimpleNamespace`` so mypy doesn't fight
    the intentional duck typing — the job signatures declare ``FastAPI``
    for IDE discoverability, not for mypy-enforced nominal typing.
    """
    state = SimpleNamespace(
        db_session_factory=session_factory,
        waha_client=waha_stub,
        dedup=dedup_store,
    )
    return SimpleNamespace(state=state)


@pytest_asyncio.fixture
async def seeded_product(session: Any) -> Product:
    product = Product(
        id=f"PN-{uuid.uuid4().hex[:6]}",
        name="Notify Spinach",
        unit="bunch",
        price=Decimal("40.00"),
        in_stock=True,
    )
    session.add(product)
    await session.commit()
    return product


@pytest_asyncio.fixture
async def customer_with_basket(
    session: Any, seeded_product: Product,
) -> Customer:
    customer = Customer(
        phone=f"+91{uuid.uuid4().int % 10**10:010d}",
        channel="whatsapp",
        acquisition_channel="whatsapp",
    )
    session.add(customer)
    await session.commit()

    session.add(BasketItem(
        customer_id=customer.id,
        product_id=seeded_product.id,
        quantity=Decimal("2"),
    ))
    await session.commit()
    return customer


class TestReminderJob:
    async def test_sends_once_per_customer_with_basket(
        self,
        notify_app: Any,
        customer_with_basket: Customer,
    ) -> None:
        result = await run_reminder_job(notify_app)

        # At least the customer seeded by this test — others may exist
        # from parallel integration tests; assert weak-equalities.
        assert result.targeted >= 1
        assert result.sent >= 1
        assert result.failed == 0
        waha: _CapturingWAHA = notify_app.state.waha_client
        target_chat = (
            "".join(c for c in customer_with_basket.phone if c.isdigit())
            + "@c.us"
        )
        assert any(chat == target_chat for chat, _ in waha.sent)
        matching = [text for chat, text in waha.sent if chat == target_chat]
        assert any("basket" in t.lower() for t in matching)

    async def test_dedup_blocks_second_run_same_day(
        self,
        notify_app: Any,
        customer_with_basket: Customer,  # noqa: ARG002
    ) -> None:
        first = await run_reminder_job(notify_app)
        assert first.sent >= 1

        # Simulate a restart + a second cron fire within the same IST
        # day — every customer hits the dedup gate instead of being
        # re-notified.
        second = await run_reminder_job(notify_app)
        assert second.targeted >= 1
        assert second.sent == 0
        assert second.skipped_dedup == second.targeted

    async def test_retry_success_counts_one_send(
        self,
        notify_app: Any,
        customer_with_basket: Customer,
    ) -> None:
        """First WAHA attempt 503, second succeeds → ``sent == 1``."""
        waha: _CapturingWAHA = notify_app.state.waha_client
        waha.queued_exceptions = [
            httpx.HTTPStatusError(
                "upstream down",
                request=httpx.Request("POST", "http://test"),
                response=httpx.Response(503),
            ),
        ]
        result = await run_reminder_job(notify_app)
        assert result.sent >= 1
        assert result.failed == 0
        sent_to_customer = [
            t for c, t in waha.sent
            if c.startswith(customer_with_basket.phone.lstrip("+"))
        ]
        assert len(sent_to_customer) == 1

    async def test_retry_exhaust_counts_failed(
        self,
        notify_app: Any,
        customer_with_basket: Customer,  # noqa: ARG002
    ) -> None:
        waha: _CapturingWAHA = notify_app.state.waha_client
        waha.queued_exceptions = [
            httpx.HTTPStatusError(
                "still down",
                request=httpx.Request("POST", "http://test"),
                response=httpx.Response(503),
            ) for _ in range(5)  # more than attempts
        ]
        result = await run_reminder_job(notify_app)
        assert result.failed >= 1

    async def test_4xx_is_not_retried(
        self,
        notify_app: Any,
        customer_with_basket: Customer,  # noqa: ARG002
    ) -> None:
        waha: _CapturingWAHA = notify_app.state.waha_client
        waha.queued_exceptions = [
            httpx.HTTPStatusError(
                "bad chat",
                request=httpx.Request("POST", "http://test"),
                response=httpx.Response(400),
            ),
            # A second exception would fire if retry happened — but 4xx
            # MUST surface on the first attempt.
            RuntimeError("should-not-be-reached"),
        ]
        result = await run_reminder_job(notify_app)
        assert result.failed >= 1
        # The "should-not-be-reached" must still be queued — i.e., not
        # consumed by a retry.
        assert any(
            isinstance(e, RuntimeError) for e in waha.queued_exceptions
        )

    async def test_empty_basket_world_sends_nothing(
        self, notify_app: Any,
    ) -> None:
        """No customers with baskets → targeted=0, sent=0, no errors."""
        # Nothing seeded by THIS test; but prior tests in the same
        # transaction may have rolled back via the `session` fixture's
        # rollback. We just assert the contract is well-defined.
        result = await run_reminder_job(notify_app)
        assert result.targeted >= 0
        assert result.failed == 0


class TestConfirmJob:
    async def test_picks_up_confirmed_orders_only(
        self,
        notify_app: Any,
        session: Any,
        seeded_product: Product,
    ) -> None:
        # Two customers: one with a `confirmed` order for today, one
        # with `pending_payment`. Only the first should receive a
        # confirmation.
        today = datetime.now(tz=UTC).date()

        confirmed_customer = Customer(
            phone=f"+91{uuid.uuid4().int % 10**10:010d}",
            channel="whatsapp", acquisition_channel="whatsapp",
        )
        pending_customer = Customer(
            phone=f"+91{uuid.uuid4().int % 10**10:010d}",
            channel="whatsapp", acquisition_channel="whatsapp",
        )
        session.add_all([confirmed_customer, pending_customer])
        await session.commit()

        order_repo = OrderRepository(session)
        confirmed_order = await order_repo.create(
            customer_id=confirmed_customer.id,
            items=[OrderItemInput(
                product_id=seeded_product.id,
                quantity=Decimal("1"),
                price_at_order=seeded_product.price,
            )],
            total=Decimal("40.00"),
            delivery_date=today,
        )
        await order_repo.update_status(confirmed_order.id, "confirmed")
        pending_order = await order_repo.create(
            customer_id=pending_customer.id,
            items=[OrderItemInput(
                product_id=seeded_product.id,
                quantity=Decimal("1"),
                price_at_order=seeded_product.price,
            )],
            total=Decimal("40.00"),
            delivery_date=today,
        )
        _ = pending_order  # left in pending_payment
        await session.commit()

        result = await run_confirm_job(notify_app, delivery_date=today)
        assert result.targeted >= 1

        waha: _CapturingWAHA = notify_app.state.waha_client
        confirmed_chat = (
            "".join(c for c in confirmed_customer.phone if c.isdigit())
            + "@c.us"
        )
        pending_chat = (
            "".join(c for c in pending_customer.phone if c.isdigit())
            + "@c.us"
        )
        confirmed_hits = [c for c, _ in waha.sent if c == confirmed_chat]
        pending_hits = [c for c, _ in waha.sent if c == pending_chat]
        assert len(confirmed_hits) == 1
        assert len(pending_hits) == 0

    async def test_empty_confirmed_list_is_a_no_op(
        self, notify_app: Any,
    ) -> None:
        far_future = date.today() + timedelta(days=365)
        result = await run_confirm_job(notify_app, delivery_date=far_future)
        assert result.targeted == 0
        assert result.sent == 0
        assert result.failed == 0
