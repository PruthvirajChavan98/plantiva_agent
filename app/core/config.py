"""Application settings.

Loads from process environment and `.env` via `pydantic-settings`.
Sensitive values are typed as `SecretStr` so `repr()` and JSON dumps
render `'**********'` — a defensive layer on top of the `structlog`
redactor in `app.core.logging`.

`get_settings()` is cached; invoke once per process (the FastAPI
lifespan constructs the only instance and attaches it to `app.state`).
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration resolved from env vars (and `.env` in dev)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        # `extra="forbid"` makes unknown env vars an error rather than
        # silently-accepted junk. Helps catch typos early.
        extra="forbid",
    )

    # --- Postgres (async DSN) ---
    database_url: SecretStr

    # --- Redis Stack ---
    redis_url: SecretStr

    # --- WAHA ---
    waha_base_url: str
    waha_api_key: SecretStr
    waha_session_name: str = "default"

    # --- LLM providers ---
    # Groq hosts Whisper (Phase 4 transcription). LLM inference moved to
    # DeepInfra on 2026-04-23 after the Groq free-tier 53,893-token reasoning
    # reservation on `gpt-oss-120b` was confirmed uncoverable by prompt
    # trim or retry (see `docs/notebooks/invocation_flow.ipynb` §7–8). Both
    # keys stay populated; the consumer for each is explicit in code.
    groq_api_key: SecretStr
    # DeepInfra hosts the same `openai/gpt-oss-120b` model used by the
    # supervisor + three specialists. LiteLLM model string prefix:
    # `deepinfra/openai/gpt-oss-120b` → resolves to the OpenAI-compat
    # endpoint at `https://api.deepinfra.com/v1/openai`. Default empty so
    # the app + tests can load without the key present; live LLM calls
    # will then fail at provider-auth time with a clear error, rather
    # than crashing Pydantic validation on every import.
    deepinfra_api_key: SecretStr = SecretStr("")
    # LiteLLM resilience — both kwargs flow into `ChatLiteLLM(...)` for the
    # supervisor and every specialist. Rationale + incident history live in
    # docs/residual_risks.md (Groq free-tier TPM cap entry, 2026-04-22).
    #
    # `llm_request_timeout_seconds` → `ChatLiteLLM.request_timeout`; bounds a
    # single Groq call so a stuck request can't hold the background worker
    # forever. 20 s covers cold-start + tool loop (p99 inference ~3–4 s).
    #
    # `llm_max_retries` → `ChatLiteLLM.max_retries`, consumed by tenacity's
    # `stop_after_attempt`. N = N total attempts (initial + N-1 retries) with
    # `wait_exponential(min=4, max=10)` between attempts. 3 covers transient
    # 429s without dragging worst-case latency past ~72 s on a full Groq
    # outage — at which point the webhook's `classify_error_reply` fallback
    # copy is the correct UX.
    llm_request_timeout_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    llm_max_retries: int = Field(default=3, ge=1, le=5)

    # --- Razorpay ---
    # `razorpay_key_secret` signs our *outbound* API calls (Basic auth).
    # `razorpay_webhook_secret` verifies *inbound* webhook HMACs. These
    # are distinct per Razorpay dashboard config — do not reuse.
    razorpay_key_id: SecretStr
    razorpay_key_secret: SecretStr
    razorpay_webhook_secret: SecretStr

    # --- Internal routing ---
    internal_shared_secret: SecretStr

    # --- App metadata + runtime ---
    app_version: str = "0.1.0"
    app_timezone: str = "Asia/Kolkata"
    log_level: str = "INFO"

    # --- Scheduler (Phase 5) ---
    # Disable in CI / tests that run the full lifespan but don't want a
    # live cron firing during test windows. Defaults on so prod doesn't
    # accidentally ship with it off.
    scheduler_enabled: bool = True

    # --- Web widget (Phase 7) ---
    # Fail-closed: an empty list rejects ALL cross-origin widget
    # connections. Populate with comma-separated origins
    # (e.g., "https://plantiva.com,https://shop.plantiva.com") before
    # public rollout. Same-origin requests (widget served from the
    # app itself) pass regardless.
    widget_allowed_origins: str = ""
    # Per-session token bucket — 30 messages / 60 s caps chat + voice
    # abuse. Audio uploads count more heavily against the bucket
    # (see `widget_rate_limit.py`).
    widget_rate_limit_per_minute: int = 30
    # TTL for the Redis session set entry that gates `/widget/audio`.
    # Clients that idle longer must reconnect the WebSocket first.
    widget_session_ttl_seconds: int = 86400
    # CSP `frame-ancestors` — which origins may iframe widget assets.
    # Default `'self'` blocks third-party framing (mitigates phishing).
    # Override to a space-separated allow-list (e.g., `'self'
    # https://plantiva.com`) when third-party embedding is desired.
    widget_frame_ancestors: str = "'self'"

    # --- Cloudflare tunnel (deployment only) ---
    # Consumed by the `cloudflared` sidecar container, not the app
    # itself — we declare it here only because `extra="forbid"` would
    # otherwise reject every Settings() construction in local dev
    # / tests once `.env` carries the token.
    plantiva_tunnel_token: SecretStr = SecretStr("")

    # --- Staff dashboard (Phase 8) ---
    # HTTP Basic credentials, bcrypt-hashed. Format:
    # `user1:$2b$…,user2:$2b$…` — comma-separated `username:bcrypt_hash`
    # pairs. Empty = dashboard disabled (every request returns 401).
    # Provision via `python -c "import bcrypt; print(bcrypt.hashpw(b'…',
    # bcrypt.gensalt(rounds=12)).decode())"`. Hashes in `.env` only —
    # never commit or log them.
    staff_basic_auth_credentials: SecretStr = SecretStr("")
    # CSP `frame-ancestors` for `/staff/*`. Default `'self'` blocks the
    # dashboard from being iframed by third-party sites (mitigates
    # clickjacking for staff actions). Override per deployment.
    staff_frame_ancestors: str = "'self'"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached `Settings` instance for this process."""
    return Settings()
