"""Per-widget-session Redis token bucket — Phase 7.

The web widget is the first unauthenticated public surface beyond
HMAC-verified webhooks. Without a rate limit, an abuser could cycle
through WebSocket connects + chat turns and drain Groq tokens. This
module provides the per-session gate.

Two different costs per action so expensive calls (audio → Whisper)
eat more of the bucket than cheap text turns:

- text chat turn → 1 token
- audio upload turn → 5 tokens (roughly mirrors Groq's 10-s billing
  floor on Whisper vs a short chat completion)

The bucket is a fixed-window counter on Redis:

    INCR widget:rate:{session_uuid}:{minute_epoch}
    EXPIRE that_key 120 s

Counter value >= `limit` → reject. A new minute resets naturally.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from redis.asyncio import Redis as AsyncRedis

_NAMESPACE = "plantiva:widget:rate:"
_SESSION_NAMESPACE = "plantiva:widget:session:"

COST_CHAT = 1
COST_AUDIO = 5


class WidgetRateLimiter:
    """Redis-backed fixed-window per-session rate limiter + session registry."""

    def __init__(
        self,
        redis: AsyncRedis,
        *,
        limit_per_minute: int,
        session_ttl_seconds: int,
    ) -> None:
        self._redis = redis
        self._limit = limit_per_minute
        self._session_ttl = session_ttl_seconds

    async def register_session(self, session_uuid: str) -> None:
        """Record a session UUID so `/widget/audio` can authenticate it.

        Called when a WebSocket successfully completes its handshake.
        Session keys TTL to ``widget_session_ttl_seconds`` (default 24 h).
        """
        key = f"{_SESSION_NAMESPACE}{session_uuid}"
        await self._redis.set(key, "1", ex=self._session_ttl)

    async def is_session_valid(self, session_uuid: str) -> bool:
        """Return ``True`` iff the session was registered + hasn't expired."""
        key = f"{_SESSION_NAMESPACE}{session_uuid}"
        return bool(await self._redis.exists(key))

    async def check_and_consume(
        self, session_uuid: str, *, cost: int = COST_CHAT,
    ) -> bool:
        """Atomically increment the current minute's counter by ``cost``.

        Returns ``True`` if the post-increment total is within the limit
        (call proceeds), ``False`` if the limit has been hit (caller
        sends a rate-limit error and keeps the socket open — we do NOT
        disconnect on a single burst).
        """
        minute_epoch = int(time.time() // 60)
        key = f"{_NAMESPACE}{session_uuid}:{minute_epoch}"
        total = await self._redis.incrby(key, cost)
        # Set TTL on the first increment to clean up stale buckets.
        # 120 s gives a little headroom across a minute boundary.
        if total == cost:
            await self._redis.expire(key, 120)
        return bool(total <= self._limit)
