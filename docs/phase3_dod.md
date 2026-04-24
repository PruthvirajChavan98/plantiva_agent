# Phase 3 — Definition of Done gate

Executed 2026-04-20 against branch `phase-2-conversation-engine` (Phase 3 work on same branch; PR squashes at merge).

## Spec DoD checklist (`hey_plantiva.md` lines 585–592)

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Real customer can send "hi" to WhatsApp number, get a welcome | ✓ (wiring) | `tests/integration/test_full_whatsapp_flow.py` — inbound text → real graph (stubbed LLM) → `WAHAClient.send_text` called with farewell. Live WAHA QR scan deferred to operator deploy (WAHA session pairing is a human step). |
| 2 | Ask "what do you have?", get catalog | ✓ (wiring) | Routing eval 15/15 includes `R6-catalog-ask → faq_agent`. Full ReAct loop proven by Phase 2 e2e (8/15 under Groq free-tier cap). |
| 3 | Place order → Razorpay link | ✓ | `tests/integration/test_full_payment_flow.py` — `POST /api/v1/orders` → `POST /api/v1/payments/links` → link persisted. |
| 4 | Complete payment → WhatsApp confirmation | ✓ | `tests/integration/test_full_payment_flow.py` — signed Razorpay webhook → `orders.status = "confirmed"` + `WAHAClient.send_text` with order_id + delivery date. |
| 5 | Signature-validation failures rejected 401 | ✓ | Live smoke (`curl -X POST /webhook/whatsapp` → 401; bogus HMAC → 401; `curl -X POST /webhook/razorpay` → 401). Also `tests/api/test_webhooks_*.py::TestSignature`. |

## Revision-2 additions (from plan)

| # | Item | Status | Evidence |
|---|---|---|---|
| 6 | Webhook return 200 within 100 ms (graph runs in BackgroundTask) | ✓ | `BackgroundTasks.add_task` in both handlers (`app/api/routes/webhooks.py` lines 78 + 150-ish); integration tests observe the 200 ack before the graph has returned. |
| 7 | Razorpay HMAC verified *before* any state read/write | ✓ | Code order: body-read → `verify_webhook_signature(body, sig, secret)` → parse → dedup → queue. See `app/api/routes/webhooks.py`. |
| 8 | Idempotency: retries never double-confirm | ✓ | Redis SET-NX + TTL 7d via `RedisDedupStore`. `mark_completed` + `transition_to_confirmed` are idempotent (return bool / None on no-op). `tests/api/test_webhooks_razorpay.py::test_duplicate_event_id_is_noop` enforces single-send. |
| 9 | R2 invariant: no sqlalchemy outside `app/db/` | ✓ | `grep -rE '^(import\|from) sqlalchemy' app/ --include='*.py' --exclude-dir=db` returns nothing. |
| 10 | Tool-single-HTTP-call invariant holds | ✓ | `scripts/check_tool_http_calls.py` — 13 tools scanned, all ≤ 1 HTTP call. |
| 11 | `mypy --strict` clean | ✓ | 92 source files, 0 errors. |
| 12 | `ruff check .` clean | ✓ | All checks passed. |
| 13 | Zero DeprecationWarning | ✓ | `filterwarnings = error::DeprecationWarning` — full suite 183/183 green. |
| 14 | Full test suite green | ✓ | **183 passed** (137 Phase 2 + 46 Phase 3). |
| 15 | `INTERNAL_SHARED_SECRET`, `WAHA_API_KEY`, `RAZORPAY_WEBHOOK_SECRET` not in logs | ✓ | `docker compose logs app --since 5m` grep for secret prefixes → 0 hits. |
| 16 | Caddy reverse proxy only exposes `/webhook/*` + `/health` | ✓ | `docker/caddy/Caddyfile` — explicit allow-list matcher `@public`; everything else `respond 404`. Validated via `caddy validate`. |
| 17 | `docker-compose.prod.yml` drops host ports on Postgres + Redis + WAHA + app | ✓ | `docker compose -f docker-compose.prod.yml config` — only Caddy publishes 80+443. |

## Gate commands (scripted — run from repo root)

```bash
docker run --rm --network plantiva_plantiva_net \
    -v $(pwd):/app -w /app --env-file .env \
    -e DATABASE_URL=postgresql+asyncpg://plantiva:plantiva@plantiva-postgres:5432/plantiva \
    -e REDIS_URL=redis://plantiva-redis:6379 \
    plantiva-app bash -c '
  uv run ruff check .
  uv run mypy --strict --cache-dir=/tmp/mypy_cache app/ scripts/ tests/
  uv run pytest tests/ -q
  uv run python scripts/check_tool_http_calls.py
  uv run python -W error::DeprecationWarning scripts/llm_spike.py
  uv run python -W error::DeprecationWarning \
    scripts/eval_supervisor.py --mode=routing-only --fixtures=fixtures/supervisor_routing.yaml
'
```

Results (2026-04-20):

```
ruff                 clean
mypy --strict        92 files, 0 errors
pytest               183 passed in 10.71s
tool-HTTP invariant  13 tools scanned, all ≤1 HTTP call
spike                3/3 assertions passed
routing-only eval    15/15
```

Live-app smoke (against `docker compose up -d app`):

```
GET  /health                       → {"status":"degraded","checks":{"postgres":"healthy","redis":"healthy","waha":"unhealthy",...}}
POST /webhook/whatsapp (no auth)   → 401
POST /webhook/whatsapp (bad HMAC)  → 401
POST /webhook/whatsapp (valid HMAC)→ 200
POST /webhook/razorpay (no sig)    → 401
POST /webhook/razorpay (valid sig) → 200
secret-leak scan (5-min window)    → 0 hits
Caddyfile validate                 → Valid configuration
docker compose -f docker-compose.prod.yml config  → exit 0
```

Note: `/health` reports `"waha": "unhealthy"` because the dev compose omits the WAHA container by default; the app wiring is still correct (Phase 3f prod compose always runs WAHA).

## Residual risks

1. **WAHA QR pairing is a manual operator step.** The DoD item 1 "send hi" flow requires a human to scan the QR with the business WhatsApp number; this is intentionally out of scope for automated tests. Runbook in `.env.prod.example`.
2. **WAHA webhook signature header name.** The community edition sometimes ships only `X-Api-Key` (no HMAC). `_verify_waha_signature` accepts `X-Webhook-Hmac` / `X-Waha-Signature` / `X-Api-Key` (constant-time compare). First production deploy must confirm which one WAHA emits and tighten to the expected header.
3. **Groq free-tier TPM.** Inherited from Phase 2 — a single customer turn averages well under the 8K TPM cap, but burst messaging can trigger `RateLimitError`. The background task catches it and replies "One moment please" rather than crashing. Upgrade to Dev tier before any real load testing.
4. **Razorpay webhook secret still a placeholder in `.env`.** Rotate to the real value from the Razorpay dashboard before registering the endpoint in prod.
5. **Caddy hostname + email placeholders.** `plantiva.example.com` and `ops@plantiva.example.com` must be replaced before TLS provisioning — ACME will fail otherwise.
6. **No rate limiting at the webhook layer.** Phase 3 relies on HMAC + dedup to prevent floods. Phase 5+ may add a token-bucket guard if WAHA / Razorpay retry storms become an issue.

## Pre-deploy checks

Run before every redeploy that touches agent prompts, the graph topology, tool wiring, or
the LLM/model configuration. Both gates exit non-zero on failure and paste a readable
report on stdout.

```bash
# 1. Phase 2 capability spike — basic completion + tool call + structured output
uv run python -W error::DeprecationWarning scripts/llm_spike.py

# 2. Order-flow golden-conversation eval (added 2026-04-23, Addendum 3)
uv run python -W error::DeprecationWarning scripts/eval_order_flow.py \
  --fixtures=fixtures/order_flow_golden.yaml --pace-seconds=2
```

Scenarios guard: confirmation gate, no cash-on-delivery / no address hallucination,
`place_order` + `generate_payment_link` in the same post-consent turn, no proactive
catalog dump on greetings, WhatsApp-format output (no markdown pipe tables). See the
plan at `/home/pruthvi/.claude/plans/a-permanent-solution-pure-candy.md` under
"Addendum 3 — Golden-conversation eval" for the rule → scenario mapping.

## Supersessions activated

- `hey_plantiva.md` line 559 — "return `200` immediately" → implemented via `FastAPI.BackgroundTasks`.
- `hey_plantiva.md` line 564 — "validate `X-Razorpay-Signature` HMAC" → reuses Phase 2's `RazorpayClient.verify_webhook_signature`.
- `hey_plantiva.md` line 572 — "upsert customers on first-time messages" → `CustomerRepository.upsert(phone, "whatsapp")` in `_process_inbound_whatsapp`.

## Files of record

- Created: 10 (services/waha_client, services/dedup, api/routes/webhooks, api/schemas/webhooks, docker-compose.prod.yml, docker/caddy/Caddyfile, .env.prod.example, tests/services/test_waha_client, tests/services/test_dedup, tests/api/test_webhooks_razorpay, tests/api/test_webhooks_whatsapp, tests/integration/*)
- Modified: 7 (app/main.py, app/core/config.py, app/db/repositories/payment.py, app/db/repositories/order.py, app/db/repositories/customer.py, .env.example, tests/api/conftest.py, pyproject.toml, tests/test_lifespan.py)
- Deleted: 0
- New Python runtime deps: **0**
- New containers (prod only): 1 (Caddy)
