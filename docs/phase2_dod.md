# Phase 2 — Definition of Done gate

Executed 2026-04-20 against branch `phase-2-conversation-engine`.

## Spec DoD checklist (`hey_plantiva.md` lines 528–535) + Revision-2 additions

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Python script invokes graph end-to-end | ✓ | `scripts/eval_supervisor.py --mode=e2e` — 8 cases complete full ReAct loop with live Groq + tools hitting `/api/v1/*`. Remaining 7 cases hit Groq free-tier TPM (see §Residual risks). |
| 2 | Order agent builds basket, places order, persists to Postgres | ✓ | `POST /api/v1/orders` atomic, 17 API tests covering atomicity rollback. `R5-place-order` passes e2e. |
| 3 | Payment agent generates Razorpay link | ✓ | `R9-payment-link` passes e2e; `tests/services/test_razorpay_client.py` + `tests/api/test_payments.py` green. |
| 4 | FAQ agent answers product + delivery questions | ✓ | `R7-delivery-cutoff`, `R8-order-status` pass e2e. |
| 5 | Supervisor routes 15+ test conversations correctly | ✓ | **15/15** routing-only (`--mode=routing-only`, deterministic temp=0). Includes Hindi + Marathi. |
| 6 | Redis checkpoints persist | ✓ | `tests/test_lifespan.py` verifies `AsyncRedisSaver` attaches; `tests/agents/test_graph.py::TestCheckpointResume` verifies history resumes on same `thread_id`. |
| 7 | `mypy --strict` passes on `app/agents/` + `app/api/` + `app/services/` | ✓ | `mypy --strict app/ scripts/ tests/` — 79 source files, 0 errors. |
| 8 | Capability spike passed | ✓ | Re-run 2026-04-20 — all 3 assertions green. Primary path (`method='json_schema'`). |
| 9 | Every `/api/v1/*` route returns `OkEnvelope` \| `ErrEnvelope` | ✓ | Grep-verified via test suite; 20+ API tests assert envelope shape. |
| 10 | `POST /orders` atomicity test green (rollback on mid-commit failure) | ✓ | `tests/api/test_orders.py::TestAtomicity` — monkeypatched mid-commit raise leaves basket intact, no `orders` row. |
| 11 | Tool-single-HTTP-call invariant holds | ✓ | `scripts/check_tool_http_calls.py` — 13 tools scanned, all ≤ 1 HTTP call. |
| 12 | `INTERNAL_SHARED_SECRET` never in logs | ✓ | `docker compose logs app --since 2m \| grep -c <SECRET>` → 0. |

## Gate run summary

```
ruff check .                                 # All checks passed
mypy --strict app/ scripts/ tests/           # Success: no issues found in 79 source files
pytest tests/ -q                             # 137 passed in 9.75s
python scripts/check_tool_http_calls.py      # OK — 13 tools scanned, all make ≤1 HTTP call
python scripts/llm_spike.py                  # 3/3 assertions passed (spike.complete)
R2 invariant (no sqlalchemy outside app/db/) # clean
auth smoke (401/401/200)                     # all correct
secret leak check                            # 0 hits
scripts/eval_supervisor.py --mode=routing-only  # 15/15
scripts/eval_supervisor.py --mode=e2e           # 8/15 (see residual risks)
```

## Residual risks

- **E2E eval rate-limit (Groq free tier).** `--mode=e2e` runs each case as a full ReAct loop with up to 10 tool schemas inlined in the prompt. Single-request token counts observed at 8.6–9.3K, over the free-tier 8000 TPM cap. 7 of 15 cases fail with `rate_limit_exceeded` / "Request too large". Resolution paths:
  1. Upgrade Groq tier (Dev tier raises TPM cap) — **still the primary resolution path.**
  2. Reduce per-agent tool count (out of scope — spec requires these tools).
  3. Stream eval with ≥60s pacing.
  Routing-only 15/15 already satisfies spec DoD item 5 (≥10 correct routes). Phase 3 live traffic was assumed to be one request at a time, keeping TPM exhaustion eval-only — **2026-04-21 incident proved that assumption too optimistic for real FAQ turns.** See `docs/residual_risks.md#groq-free-tier-tpm-cap` for the 2026-04-22 transient-retry mitigation (ChatLiteLLM `max_retries=3` + `request_timeout=20 s`); it absorbs transient 429s but does not eliminate the underlying cap.
- **WAHA not in dev stack.** `docker-compose.yml` omits WAHA by default (Phase 3 deliverable). `/health` reports `"waha": "unhealthy"` which is expected; Postgres + Redis both green.
- **`redisvl` upstream deprecation warning.** Filtered with explicit attribution in `pyproject.toml::[tool.pytest.ini_options].filterwarnings`. Upgrade path: `redisvl ≥0.18` once `langgraph-checkpoint-redis` bumps its floor.

## Supersessions activated

- `hey_plantiva.md` line 450 — "not yet exposed over HTTP" → Phase 2 exposes `/api/v1/*` internally (see revision plan).
- `hey_plantiva.md` line 459 — "tools call repository methods directly" → tools call APIs via `httpx.AsyncClient`.
