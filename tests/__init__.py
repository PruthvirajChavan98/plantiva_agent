"""Plantiva test suite.

Phase 2 unit tests land here. Phase 3 integration tests will sit on top
(webhook round-trips, full HTTP handler flows, real Razorpay test calls).

Run with: `uv run pytest` (from host, requires Phase 1 stack up on ports
5434/6381) or `docker compose exec app uv run pytest` (from inside the
app container, uses compose DNS).
"""
