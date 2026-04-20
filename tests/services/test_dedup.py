"""Tests for `app.services.dedup.RedisDedupStore` against a real Redis.

Runs against the dev Redis container (`plantiva-redis`). A unique
namespace prefix per test keeps runs isolated.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest_asyncio
from redis.asyncio import from_url as redis_from_url

from app.core.config import get_settings
from app.services.dedup import RedisDedupStore


@pytest_asyncio.fixture(loop_scope="session")
async def dedup_store() -> AsyncIterator[RedisDedupStore]:
    settings = get_settings()
    redis = redis_from_url(  # type: ignore[no-untyped-call]
        settings.redis_url.get_secret_value(), decode_responses=False,
    )
    # 5s TTL so keys don't linger if a test leaks them.
    store = RedisDedupStore(redis=redis, ttl_seconds=5)
    try:
        yield store
    finally:
        await redis.aclose()


async def test_first_mark_returns_true(dedup_store: RedisDedupStore) -> None:
    key = f"test:{uuid.uuid4()}"
    assert await dedup_store.mark_seen(key) is True


async def test_second_mark_returns_false(dedup_store: RedisDedupStore) -> None:
    key = f"test:{uuid.uuid4()}"
    assert await dedup_store.mark_seen(key) is True
    assert await dedup_store.mark_seen(key) is False


async def test_independent_keys_do_not_collide(
    dedup_store: RedisDedupStore,
) -> None:
    key_a = f"test:a:{uuid.uuid4()}"
    key_b = f"test:b:{uuid.uuid4()}"
    assert await dedup_store.mark_seen(key_a) is True
    assert await dedup_store.mark_seen(key_b) is True


async def test_has_been_seen_probe(dedup_store: RedisDedupStore) -> None:
    key = f"test:{uuid.uuid4()}"
    assert await dedup_store.has_been_seen(key) is False
    await dedup_store.mark_seen(key)
    assert await dedup_store.has_been_seen(key) is True
