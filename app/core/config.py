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

from pydantic import SecretStr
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

    # --- Groq (LLM + Whisper) ---
    groq_api_key: SecretStr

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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached `Settings` instance for this process."""
    return Settings()
