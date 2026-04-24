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

---

# Phase 4 — Voice (WhatsApp + Whisper)

**Plan:** `/home/pruthvi/.claude/plans/sorted-forging-sundae.md` (Phase 4 ultraplan, approved 2026-04-20).
**Completed:** 2026-04-20.
**DoD receipt:** `docs/phase4_dod.md`.

## Tasks completed

- [x] 4a — Transcription service (`app/services/transcription.py` — `Transcriber` Protocol + `GroqWhisperTranscriber` + `TranscriptionResult` + `TranscriptionError` + `WAHAMediaTooLarge` + `MAX_AUDIO_BYTES`) + `WAHAMedia` schema + `WAHAClient.download_media` + 16 new tests
- [x] 4b — Audio dispatch in `/webhook/whatsapp` + `_process_inbound_voice` + `_safe_send` + lifespan wires `app.state.transcriber` + conftest stub transcriber + 5 new tests + 1 integration test
- [x] 4c — Full DoD gate (this entry)

## Gate summary

```
ruff                       clean
mypy --strict              96 files, 0 errors
pytest                     204 passed (21 new Phase 4 tests)
tool-HTTP invariant        13 tools, ≤1 call each
spike                      3/3 assertions pass
R2 invariant               clean
live audio webhook smoke   200 (voice branch dispatched + fallback fired; WAHA absent in dev — expected)
secret-leak scan           0 hits
```

## Phase 4 notes for Phase 5

- **Scheduler** (Phase 5) adds APScheduler inside the FastAPI process (4 cron jobs) and `/internal/*` routes. The internal-auth dep (`require_internal_auth`) is already wired for `/api/v1/*`; `/internal/*` will reuse it.
- **Transcription cost rollup:** `transcription.completed` log emits `billed_seconds` per call. Phase 5+ ops dashboard should aggregate this over a day.
- **Groq tier upgrade still pending:** Phase 4 inherits the TPM cap; voice notes from the same customer in quick succession can tip `RateLimitError`. Fallback replies in place but real production should move to Dev tier before rollout.

---

# Phase 5 — Scheduler

**Plan:** `/home/pruthvi/.claude/plans/sorted-forging-sundae.md` (Phase 5 ultraplan, approved 2026-04-20).
**Completed:** 2026-04-20.
**DoD receipt:** `docs/phase5_dod.md`.

## Tasks completed

- [x] 5a — `app/services/notifications.py` (`NotifyResult` + `run_reminder_job` + `run_confirm_job` + `_send_with_retry`) + `BasketRepository.list_customers_with_baskets` + `today_ist()` helper + 17 new tests
- [x] 5b — `/internal/notify/{reminder,confirm,reengagement}` + `/internal/crm/recompute` (stubs for reengagement + CRM) + `NotifyResultDTO` / `StubResultDTO` / `ConfirmNotifyRequest` + 8 new tests
- [x] 5c — `AsyncIOScheduler` (4 cron jobs, IST) + `SCHEDULER_ENABLED` flag + lifespan wire (shutdown BEFORE WAHA/Redis/DB teardown) + scheduler unit tests + 1 integration tick test + lifespan assertion + DoD gate + `docs/phase5_dod.md`

## Gate summary

```
ruff                       clean
mypy --strict              104 files, 0 errors
pytest                     234 passed (30 new Phase 5 tests)
tool-HTTP invariant        13 tools, ≤1 call each
spike                      3/3 assertions pass
routing-only eval          15/15
R2 invariant               clean
live /internal auth smoke  401 (no bearer) / 200 (valid bearer)
scheduler live in prod     4 jobs registered, AsyncIOScheduler.started
secret-leak scan           0 hits
APScheduler deprecation    zero warnings under `-W error::DeprecationWarning`
```

## Phase 5 notes for Phase 6

- **CRM recompute:** `/internal/crm/recompute` stub lives in `app/api/routes/internal.py`. Phase 6 replaces the body (keep DTO shape stable so any partners on the stub don't break).
- **Reengagement:** `/internal/notify/reengagement` stub. Phase 6 wires real `crm_status='at_risk'` filter on `customers` + targeted template.
- **Scheduler shares one process.** Horizontal scaling beyond one replica requires a Redis lock around `run_*_job` bodies so cron fires don't double-execute the work even with dedup's per-customer guard. Not in scope until the business actually needs scaling.
- **APScheduler mypy override** in `pyproject.toml` — can be dropped once upstream ships PEP 561 stubs.

---

# Phase 6 — CRM

**Plan:** inline ultraplan approved 2026-04-21 (Phase 6 section of `/home/pruthvi/.claude/plans/sorted-forging-sundae.md`).
**Completed:** 2026-04-21.
**DoD receipt:** `docs/phase6_dod.md`.

## Tasks completed

- [x] 6a — `app/services/crm.py` (`run_crm_recompute` + `classify_status` + `CRMRecomputeResult`) · `OrderRepository.aggregate_crm_metrics_by_customer` + `CRMAggregateRow` · status boundary rules verbatim from spec §213–218 · idempotent writes · 19 new tests (12 classify-matrix + 7 service + 1 integration)
- [x] 6b — `GET /api/v1/customers/{phone}/profile` rewritten to read live CRM columns · `CustomerProfileDTO` adds required `status: Literal[...]` field · 404 on unknown phone · existing `get_customer_profile` tool unchanged (envelope passthrough) · 8 new tests covering all 4 status buckets + 404 + auth
- [x] 6c — `app/services/reengagement.py` (`run_reengagement_job`, 30d Redis dedup `reengage:{phone}`) · `CustomerRepository.list_by_crm_status` · `_wrap_crm_stub` → `_wrap_crm_recompute` + `_wrap_reengagement_stub` → `_wrap_reengagement` (job IDs preserved) · `/internal/crm/recompute` + `/internal/notify/reengagement` swap from stubs to real handlers · `CRMRecomputeResultDTO` added, `StubResultDTO` removed · 18 new tests
- [x] 6d — `docs/phase6_dod.md` · `tests/integration/test_full_crm_flow.py` (recompute → profile → reengage → dedup) · `tasks/todo.md` (this entry) · `docs/residual_risks.md` appended · memory `project_plantiva.md` bumped

## Gate summary

```
ruff                          clean
mypy --strict                 110 files, 0 errors
pytest                        265 passed in 26.08s
tool-HTTP invariant           13 tools, ≤1 call each (unchanged)
spike                         3/3 assertions pass
routing-only eval             15/15
R2 invariant                  clean
live /internal/crm/recompute  401 no-bearer / 200 real recompute (295 scanned, 295 updated, 803 ms)
live /internal/notify/reengagement  200 with active dedup (42 at-risk, 42 skipped across restart)
secret-leak scan              0 hits
APScheduler deprecation       zero warnings under `-W error::DeprecationWarning`
```

## Phase 6 notes for Phase 7

- **Web widget (Phase 7)** will need to pass a stable `customer_phone` or `session_uuid` to the graph. `get_customer_profile` tool reads the same `/api/v1/customers/{phone}/profile` endpoint regardless of channel — widget code path gets real CRM free.
- **CRM recompute cost:** ~800 ms for 300 customers = ~3 ms/customer. Hundreds of customers = sub-second. At >10k customers, consider chunked iteration (already flagged in `docs/residual_risks.md`).
- **Reengagement dedup key (`reengage:{phone}`)** is distinct from reminder (`notify:reminder:...`) and confirm (`notify:confirm:...`) keys — no collision risk when Phase 7 introduces web-widget channels.

---

# Phase 7 — Web widget

**Plan:** inline planner ultraplan approved 2026-04-21 (Phase 7 section of this plan thread).
**Completed:** 2026-04-21.
**DoD receipt:** `docs/phase7_dod.md`.

## Tasks completed

- [x] 7a — `app/api/routes/widget.py` WebSocket route with origin allow-list, per-session Redis token bucket, session UUID + thread_id migration on identify. `app/services/graph_invoker.py` + `app/services/reply_errors.py` extracted from webhooks for shared use. `app/services/widget_rate_limit.py` registry + bucket. `app/api/schemas/widget.py` envelopes. 11 new tests.
- [x] 7b — `POST /widget/audio` multipart endpoint with 25 MiB cap, session-header auth, reuses `GroqWhisperTranscriber`. `python-multipart>=0.0.20,<0.1` pinned. 7 new tests.
- [x] 7c — `app/widget/static/{plantiva.js,plantiva.css,demo.html}`. Vanilla JS (~300 LOC) — WS reconnect with backoff, MediaRecorder voice capture, localStorage session UUID, identify form. `StaticFiles` mount + `_WidgetCSPMiddleware` scoped to `/widget/*`.
- [x] 7d — Caddyfile allow-list (`/widget/ws` WS passthrough + `/widget/audio` 26 MiB body cap + `/widget/static/*`). `.env.prod.example` widget vars. `docs/phase7_dod.md`. `docs/residual_risks.md` Phase 7 entries. Memory `project_plantiva.md` bumped.

## Gate summary

```
ruff                          clean
mypy --strict                 120 files, 0 errors
pytest                        283 passed in 30.47s (18 new Phase 7 tests)
tool-HTTP invariant           13 tools, ≤1 call each
spike                         3/3 assertions pass
routing-only eval             15/15
R2 invariant                  clean
live /widget/static/demo.html  200 + CSP header
live /widget/audio             401 (no session) — auth gate enforced
live /health                   200
Caddyfile validate             Valid configuration
new dep                        python-multipart 0.0.26 (multipart parsing)
```

## Phase 7 notes for Phase 8

- **Staff dashboard (Phase 8)** will read the same `/api/v1/customers/{phone}/profile` that the widget `get_customer_profile` tool uses. No new endpoint needed — just UI surface.
- **Widget traffic observability:** `widget.ws.connected` / `widget.ws.identified` / `widget.ws.graph_error` structlog events are the audit trail. Phase 8 dashboard can aggregate these.
- **`python-multipart` security surface:** only used on `/widget/audio`. Locked to 0.0.x line (maintained by FastAPI team); watch for 1.0 release.
- **Origin allow-list MUST be populated** in `.env.prod` before public rollout. Empty = every cross-origin connection rejected.

---

# Phase 7.5 — Widget rewrite (React + TypeScript + Vite 8 + Tailwind v4)

**Plan:** `/home/pruthvi/.claude/plans/sorted-forging-sundae.md` (20-task TDD plan, approved 2026-04-21).
**Completed:** 2026-04-21.
**DoD receipt:** `docs/phase7_5_dod.md`.

## Sub-phases completed

- [x] 7.5a — pnpm workspace + TS 5.9 strict tsconfig + Vite 8 + Tailwind v4 plugin + ESLint 9 flat + Prettier + Vitest 4 + `cn()` TDD bootstrap
- [x] 7.5b — `protocol.ts` discriminated unions mirroring `app/api/schemas/widget.py`; `session.ts` localStorage+sessionStorage fallback; `ws-client.ts` full-jitter backoff with `maxRetries`/`onGiveUp`; `audio-client.ts` multipart uploader with `AudioUploadError`
- [x] 7.5c — `useWidgetWs` React hook
- [x] 7.5d — shadcn primitives (Button, Input) + MessageList/Message/ConnectionStatus
- [x] 7.5e — `useVoiceRecorder` feature-detect + MicButton + Composer + IdentifyForm + PlantivaWidget root + main.tsx bootstrap
- [x] 7.5f — Playwright config + happy-path E2E + axe-core a11y E2E + Dockerfile `frontend-builder` stage (node:22.12-alpine) with `pnpm build → /widget-dist → /app/app/widget/static/`
- [x] 7.5g — CSP tightened (`script-src 'self'`, `frame-ancestors 'self'`, nosniff, Referrer-Policy) + `WIDGET_FRAME_ANCESTORS` env + 4 new backend CSP tests + DoD receipt + residual-risks closure

## Gate summary

```
Frontend
  pnpm lint                        clean
  pnpm format:check                clean
  pnpm test                        54 passed in 9.31s (12 test files)
  pnpm build                       73 KB gzipped (budget: 80 KB)
  pnpm test:e2e                    3 passed in 5.9s (happy path + a11y)
  zero DeprecationWarning          enforced under tsc + vite build + vitest + playwright

Backend (contract unchanged)
  ruff check .                     clean
  mypy --strict                    121 files, 0 errors
  pytest                           287 passed (4 new widget CSP tests; all 18 prior widget backend tests still green)

Docker image
  docker compose build app         frontend-builder stage compiles React widget
                                   into /widget-dist, runtime image COPYs into
                                   /app/app/widget/static/. Single image.

Live smoke
  /widget/static/index.html        200 (React bundle with hashed asset URLs)
  /widget/static/assets/*.js       200
  CSP header                       default-src 'self'; script-src 'self';
                                   frame-ancestors 'self' (Phase-7 `*` closed)
  X-Content-Type-Options           nosniff
  Referrer-Policy                  strict-origin-when-cross-origin
```

## Notes for Phase 8 (staff dashboard)

- **React + TS + Vite + Tailwind v4 stack is now established.** Phase 8 dashboard can reuse the toolchain (copy `frontend/widget/` tsconfig + vite.config + tailwind setup) in a sibling `frontend/dashboard/` workspace.
- **shadcn/ui primitives** live in `frontend/widget/src/components/ui/`. Phase 8 can add more (Dialog, Tabs, Table) via the shadcn CLI against the same Tailwind v4 theme tokens.
- **Design tokens** centralized in `frontend/widget/src/styles/globals.css`. Phase 8 dashboard should import / replicate the `@theme` block to keep the brand consistent.
- **Playwright config** can be reused for dashboard E2E with a different `testDir`.

---

# Phase 8 — Staff Dashboard (DONE — 2026-04-21)

Spec: `hey_plantiva.md` §768–802. DoD: `docs/phase8_dod.md`.

## Gate summary

```
Backend
  ruff check .                     All checks passed
  mypy --strict app/               Success: 69 source files
  pytest tests/                    324 passed (+41 from Phase 7.5)
    staff-specific tests           41 (auth 8 + orders 13 + customers 11 + actions 5 + csp 4)

Frontend dashboard (frontend/dashboard/)
  pnpm lint                        0 errors
  pnpm test                        26 tests passed
  pnpm build                       361 KB raw → 114 KB gzipped (budget: 150 KB)

Docker
  docker build .                   multi-stage: widget-builder + dashboard-builder + builder + runtime
  /staff/static/index.html         mounted under StaticFiles
  Caddyfile @staff handle block    proxies /staff + /staff/* → app:8000
```

## Sub-phases shipped

- **8a** — bcrypt 5.0 + `staff_basic_auth_credentials: SecretStr` + `require_staff_basic`
  (constant-time username compare + dummy `bcrypt.checkpw` on unknown-user)
- **8b** — `GET /staff/orders/by-date`, `GET /staff/orders/{id}`, `PATCH /staff/orders/{id}/status`
  (`transition_pack_deliver` guards `confirmed→packed→delivered`)
- **8c** — `GET /staff/customers`, `GET /staff/customers/{id}`
  (`list_paginated` with SQL-injection-safe whitelisted sort keys)
- **8d** — `POST /staff/actions/crm-recompute` + `POST /staff/actions/reengagement`
  (delegate to existing service wrappers — single source of truth)
- **8e** — `frontend/dashboard/` workspace scaffold (Vite 8, TS 5.9, Tailwind v4)
- **8f** — shadcn primitives (button/input/badge/table/tabs/dialog/select) + TanStack Query/Table data layer
- **8g** — LoginForm + OpsTab + CustomersTab + CustomerDrawer + PlantivaDashboard root (Radix Tabs + URL sync `?tab=ops|customers`)
- **8h** — Playwright E2E (login/customers/a11y with axe-core) + Dockerfile `dashboard-builder` stage + Caddyfile `@staff` handle + DoD receipt + residual-risks update

## Key design decisions

- **HTTP Basic per spec** (despite research saying JWT is better). Documented `no-server-side-logout` as residual risk; creds in `sessionStorage` (not `localStorage`).
- **30-second polling** per spec §797. `refetchInterval: 30_000` + `refetchOnWindowFocus: true`.
- **Skipped React Router** — 2 tabs don't justify an extra dep. `?tab=ops|customers` URL-synced via `history.replaceState`.
- **Single bundle** — `cssCodeSplit: false` so the dashboard ships one CSS file. Rolldown minifier + tree-shaking keeps the entry at 114 KB gzipped.

## Residual risks (see `docs/residual_risks.md`)

- HTTP Basic has no server-side logout (`mitigated` — sessionStorage only)
- On-demand staff actions have no rate limit (`open`)
- Playwright E2E not in CI (`open`)
- Dashboard browser compat tested on Chromium only (`open`)
- Dashboard SPA requires JavaScript (`open` — accepted)

## Notes for Phase 9 (MCP server)

- Phase 9 prerequisite (Phase 6 complete) is already satisfied; no Phase 8 blockers added.
- Phase 8 bcrypt dep + constant-time pattern in `require_staff_basic` is a **template** for Phase 9's MCP bearer-token auth. The `MCP_API_KEYS` env var can reuse the same comma-separated `id:bcrypt_hash` format.
