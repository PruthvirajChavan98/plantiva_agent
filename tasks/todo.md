# Phase 1 — Foundation execution

**Spec:** `hey_plantiva.md` lines 348–442.
**Plan:** 6 sub-phases (1a–1f), ≤5 files each, verification gate between each.
**Non-negotiables:** `hey_plantiva.md` lines 19–34 + `CLAUDE.md` load-bearing invariants.

---

## Sub-phase 1a — Tooling baseline

- [x] `.gitignore`
- [x] `.env.example` (placeholder values only — `<...>` style)
- [x] `pyproject.toml` (all Core-stack pins + `asyncpg`, `structlog` + dev deps)
- [x] `uv.lock` (generated via `uv lock`)
- [x] `tasks/todo.md` (this file)

**Gate 1a:**
- [x] `uv sync --locked` exits 0
- [x] `uv run ruff check .` exits 0 (no Python files yet)
- [x] `uv run pip-audit` exits 0 (supply-chain)
- [x] `grep -E '^litellm==1\.(8[3-9]|9[0-9])' uv.lock` returns ≥1 line
- [x] Negative guard (R14): no OpenAI-style API key string in **our** code/config. Scopes out installed third-party packages + tool caches + markdown docs that mention the rule:
  `! grep -rE 'OPENAI[_]API[_]KEY' --include='*.py' --include='*.yml' --include='*.yaml' --include='*.toml' --include='Dockerfile' --include='.env*' --exclude-dir=.venv --exclude-dir=.ruff_cache --exclude-dir=.mypy_cache --exclude-dir=.cache --exclude-dir=__pycache__ .`

---

## Sub-phase 1b — Container orchestration

- [x] `Dockerfile` (multi-stage, `python:3.11-slim-bookworm`, non-root user)
- [x] `docker-compose.yml` (4 services, explicit pins, WAHA digest-pinned)
- [x] `.dockerignore`
- [x] `docker/postgres/init.sql` (`CREATE EXTENSION IF NOT EXISTS pgcrypto;`)

**Gate 1b:**
- [x] `docker compose config` exits 0
- [x] `docker compose pull` exits 0
- [x] `docker compose up -d postgres redis-stack` both healthy within 30 s
- [x] `docker compose down -v`

---

## Sub-phase 1c — Alembic migrations

- [x] `alembic.ini`
- [x] `migrations/env.py` (async template — `create_async_engine`)
- [x] `migrations/versions/0001_initial.py` (all 6 tables + pgcrypto + indexes)

**Gate 1c:**
- [x] `uv run alembic upgrade head` creates all 6 tables
- [x] `\dt` shows `customers`, `products`, `basket_items`, `orders`, `order_items`, `payments`
- [x] `uv run alembic downgrade base` + `uv run alembic upgrade head` round-trip clean

---

## Sub-phase 1d — Core module + DB connection

- [x] `app/__init__.py`
- [x] `app/core/config.py` (pydantic-settings with `SecretStr` fields)
- [x] `app/core/logging.py` (structlog JSON + secret redactor)
- [x] `app/db/__init__.py`
- [x] `app/db/connection.py` (`create_engine`, `create_session_factory`)

**Gate 1d:**
- [x] `uv run ruff check app/`
- [x] `uv run mypy --strict app/`
- [x] `uv run python -W error::DeprecationWarning -c 'from app.core.config import get_settings; from app.core.logging import configure_logging; from app.db.connection import create_engine, create_session_factory'`
- [x] `! grep -rE '^(import|from) sqlalchemy' app/ --include='*.py' --exclude-dir=db` (R2 guard)
- [x] `! grep -rE 'print\(' app/ --include='*.py'` (no `print()` in prod paths)

---

## Sub-phase 1e — ORM models + 3 repositories

- [x] `app/db/models.py` (SA 2.x `DeclarativeBase` + `Mapped[...]`, 6 tables)
- [x] `app/db/repositories/__init__.py`
- [x] `app/db/repositories/customer.py`
- [x] `app/db/repositories/order.py`
- [x] `app/db/repositories/product.py`

**Gate 1e:** same as 1d plus signature verification script.

---

## Sub-phase 1f — Entrypoints

- [x] `app/db/repositories/payment.py`
- [x] `app/api/__init__.py` + `app/api/routes/__init__.py`
- [x] `app/api/routes/health.py` (4 probes, envelope, HTTP 503 only for hard failures)
- [x] `app/main.py` (lifespan + `AsyncRedisSaver` async context)
- [x] `seed.py` (idempotent catalog upsert)

**Gate 1f (full Phase 1 DoD):**
- [x] `uv run ruff check .`
- [x] `uv run mypy --strict app/ seed.py`
- [x] `uv run pip-audit`
- [x] `docker compose up -d` → all 4 containers healthy
- [x] `docker compose exec app uv run alembic upgrade head`
- [x] `docker compose exec app uv run python seed.py` (twice — idempotence)
- [x] `curl -f http://localhost:8000/health` returns `{"status": "healthy", ...}`
- [x] `docker compose restart app` → clean logs, `/health` green within 10 s

---

## Review section (filled after Phase 1 complete)

*(empty until DoD passes)*

---

# Phase 2 — Conversation engine

**Spec:** `hey_plantiva.md` Phase 2 + `docs/superpowers/plans/2026-04-19-phase2-conversation-engine.md` (revision 2).
**Completed:** 2026-04-20.
**DoD receipt:** `docs/phase2_dod.md`.

## Tasks completed

- [x] T1 — pytest bootstrap + conftest
- [x] T2 — capability spike (3/3 assertions pass)
- [x] T3 — graph state + `RouteDecision`
- [x] T4 — YAML + Jinja prompts (4 prompts, `voice_base.j2` partial)
- [x] T5 — `BasketRepository` (Phase 1 gap filled)
- [x] T6 — tool shared helpers (`_shared.py`: `ToolContext`, `extract_context`, `ok`, `err`)
- [x] T7 — product tools (`get_product_catalog`, `get_delivery_info`)
- [x] T8 — crm tool (`get_customer_profile` — Phase 6 stub shape)
- [x] T9a — API scaffolding (auth dep + envelope + DTO schemas)
- [x] T9b — catalog routes
- [x] T9c — basket routes
- [x] T9d — orders routes (atomic `POST /orders`)
- [x] T9e — customers routes
- [x] T9f — `ToolContext` rewrite (http_client + internal_secret + base_url)
- [x] T9g — rewrite 11 tools as HTTP passthroughs
- [x] T9h — rewrite tool tests with `httpx.MockTransport`
- [x] T10 — `RazorpayClient` (Payment Links + HMAC webhook verify)
- [x] T11a — payments routes
- [x] T11b — payment tools (`generate_payment_link`, `check_payment_status`)
- [x] T12 — supervisor node
- [x] T13 — specialist nodes + 3 memoized factories
- [x] T14 — graph assembly (`app/agents/graph.py`)
- [x] T15 — wire graph into `app/main.py` lifespan
- [x] T16 — routing eval harness + 15 YAML fixtures
- [x] T17 — full Phase 2 DoD gate — see `docs/phase2_dod.md`
- [x] T18 — wrap-up (this entry)

## Gate summary

```
ruff                  clean
mypy --strict         79 files, 0 errors
pytest                137 passed
tool-HTTP invariant   13 tools, ≤1 call each
spike                 3/3 assertions pass
routing-only eval     15/15
e2e eval              8/15 (Groq free-tier TPM rate-limit — see phase2_dod.md Residual risks)
auth smoke            401/401/200
secret leak check     0 hits
```

## Notes for Phase 3

- WAHA integration lives in Phase 3 — currently `/health` reports `"waha": "unhealthy"` which is expected.
- Webhook handlers must inject `http_client`, `base_url`, `internal_secret`, `settings` into `RunnableConfig.configurable` before invoking the graph. `app.state.graph` is already attached by the lifespan.
- `thread_id = customer_phone` for WhatsApp; UUID for web widget.
- Groq rate-limit: upgrade tier before Phase 3 load testing, or expect per-request TPM failures under tool-heavy prompts.

---

# Phase 3 — WhatsApp + Payments

**Plan:** `/home/pruthvi/.claude/plans/sorted-forging-sundae.md` (Phase 3 revision).
**Completed:** 2026-04-20.
**DoD receipt:** `docs/phase3_dod.md`.

## Tasks completed

- [x] 3a — WAHA client (`app/services/waha_client.py`, send_text/send_link_preview/normalize_phone/to_waha_chat_id/healthcheck, 22 tests)
- [x] 3d — Config + lifespan plumbing (RAZORPAY_WEBHOOK_SECRET, WAHAClient + RedisDedupStore attached to app.state)
- [x] 3b — Razorpay webhook (`POST /webhook/razorpay`) + `RedisDedupStore` (`app/services/dedup.py`) + idempotent `mark_completed` + `transition_to_confirmed` (11 tests)
- [x] 3c — WhatsApp webhook (`POST /webhook/whatsapp`) + background graph invoke + HMAC+X-Api-Key fallback (`_verify_waha_signature`) + `RateLimitError` / generic-exception fallback replies (12 tests)
- [x] 3e — Integration test suite (`tests/integration/` — full WA flow with stubbed LLM, full payment flow with mocked Razorpay create, both end-to-end)
- [x] 3f — Production deployment artifacts (`docker-compose.prod.yml` — drops host ports on Postgres/Redis/WAHA/app, Caddy reverse proxy with explicit allow-list; `docker/caddy/Caddyfile`; `.env.prod.example`)
- [x] 3g — Phase 3 DoD gate (this entry)

## Gate summary

```
ruff                     clean
mypy --strict            92 files, 0 errors
pytest                   183 passed (46 new Phase 3 tests)
tool-HTTP invariant      13 tools, ≤1 call each
spike                    3/3 assertions pass
routing-only eval        15/15
R2 invariant             clean
live webhook auth smoke  401 / 401 / 200 / 401 / 200
secret-leak scan         0 hits
Caddyfile validate       Valid configuration
prod compose config      exit 0; only Caddy publishes 80 + 443
```

## Phase 3 notes for Phase 4

- **Voice** (Phase 4) extends the inbound webhook handler to detect `type="audio"`, call Whisper on Groq (`whisper-large-v3`), and inject the transcript as a `HumanMessage`. The dedup key (`waha:msg:<id>`) already covers audio messages — no rewiring needed.
- **WAHA signature header** will likely tighten once the operator confirms which header the deployed edition emits. See `_verify_waha_signature` — the fallback order already prefers HMAC over API key.
- **Caddyfile hostname + email** must be replaced before prod DNS goes live. Current values are `plantiva.example.com` / `ops@plantiva.example.com` (placeholders).
- **Razorpay webhook secret rotation:** the real value comes from the Razorpay dashboard when registering `https://<hostname>/webhook/razorpay`. Update `.env.prod` and restart the `app` service.
