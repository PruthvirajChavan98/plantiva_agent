"""Webhook dedup store — idempotent retry handling via a Redis set.

WAHA retries on 5xx (up to 3 times). Razorpay retries aggressively on
non-2xx. Without dedup we'd double-invoke the graph, double-confirm an
order, and double-notify the customer on every retry. This module
solves that with a simple Redis SET-NX + TTL pattern.

API:
    store = RedisDedupStore(redis=<asyncio.Redis>)
    first_time = await store.mark_seen("razorpay:event:evt_abc")
    # first_time is True on the first call, False on every retry.

Keys are prefixed by the caller (``waha:msg:...``, ``razorpay:event:...``)
to avoid accidental collision across event sources.

TTL defaults to 7 days — long enough for any realistic retry window
from either vendor, short enough to not leak keys forever.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from redis.asyncio import Redis as AsyncRedis

_DEFAULT_TTL_SECONDS = 7 * 24 * 3600  # 1 week
_KEY_NAMESPACE = "plantiva:dedup:"


class RedisDedupStore:
    """Thin wrapper around Redis ``SET key value NX EX ttl``."""

    def __init__(
        self, redis: AsyncRedis, *, ttl_seconds: int = _DEFAULT_TTL_SECONDS,
    ) -> None:
        self._redis = redis
        self._ttl = ttl_seconds

    async def mark_seen(self, key: str, *, ttl_seconds: int | None = None) -> bool:
        """Record ``key`` as seen. Return ``True`` on first sight, ``False`` on retry.

        Atomic via ``SET ... NX EX`` — no race between check-and-set.
        Per-call ``ttl_seconds`` overrides the store default (Phase 5 uses
        30 h for notify keys vs. the default 7 days for webhook keys).
        """
        namespaced = f"{_KEY_NAMESPACE}{key}"
        effective_ttl = ttl_seconds if ttl_seconds is not None else self._ttl
        result = await self._redis.set(
            namespaced, "1", nx=True, ex=effective_ttl,
        )
        return bool(result)

    async def has_been_seen(self, key: str) -> bool:
        """Read-only probe. Prefer ``mark_seen`` for the check-and-set path."""
        namespaced = f"{_KEY_NAMESPACE}{key}"
        result = await self._redis.exists(namespaced)
        return bool(result)
