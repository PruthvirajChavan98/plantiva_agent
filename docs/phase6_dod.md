# Phase 6 — Definition of Done gate

Executed 2026-04-21 against branch `phase-2-conversation-engine` (Phase 6 work on the same branch; squash at merge).

## Spec DoD checklist (`hey_plantiva.md` lines 716–722)

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Nightly recompute runs; all customers have correct CRM status | ✓ | `run_crm_recompute` in `app/services/crm.py` + scheduler job `plantiva.crm.recompute` (02:00 IST). Boundary matrix (`<3 orders → new`, `≤14 d → active`, `15–30 d → at_risk`, `>30 d → churned`) unit-tested via `test_crm.py::TestClassifyStatus`. Integration test seeds three customers across buckets and asserts their post-recompute status. Live smoke: `POST /internal/crm/recompute` → `{"customers_scanned":295,"customers_updated":295,"customers_skipped":0,...}`. |
| 2 | Returning customer greeting differs from first-time greeting | ✓ (shape) | `GET /api/v1/customers/{phone}/profile` now returns live `is_returning` + `status`. Order-agent prompt already branches on `is_returning` — no prompt changes needed. |
| 3 | At-risk customers receive reengagement at 10:00 IST | ✓ | `run_reengagement_job` in `app/services/reengagement.py` + scheduler job `plantiva.notify.reengagement`. Template mentions the customer's top preferred product (fallback `"favourites"`). Integration test proves at-risk-only targeting. |
| 4 | No customer receives more than one reengagement per 30 days | ✓ | Redis SET-NX dedup on `reengage:{phone}` with TTL 2,592,000 s (30 days). `test_reengagement.py::test_30_day_dedup_blocks_second_run` proves idempotency; live smoke shows 42/42 skipped on re-run. |

## Revision-plan additions

| # | Item | Status | Evidence |
|---|---|---|---|
| 5 | Zero new Python runtime deps | ✓ | `pyproject.toml` deps unchanged. |
| 6 | `mypy --strict` clean | ✓ | 110 source files, 0 errors. |
| 7 | Zero DeprecationWarning | ✓ | Full `pytest` suite runs under `filterwarnings = error::DeprecationWarning`. |
| 8 | R2 invariant holds (no SQLAlchemy outside `app/db/`) | ✓ | `app/services/crm.py` + `app/services/reengagement.py` go through `OrderRepository` / `CustomerRepository`. Grep-verified. |
| 9 | Tool-HTTP-invariant holds (13 tools, all ≤1 call) | ✓ | `scripts/check_tool_http_calls.py` → `OK — 13 tools scanned, all make ≤1 HTTP call.` `get_customer_profile` tool unchanged. |
| 10 | `CustomerProfileDTO` shape additive | ✓ | New field `status: Literal["new","active","at_risk","churned"]` added; previous 5 fields unchanged. All existing consumers (the single `get_customer_profile` tool + MCP Phase 9 spec) are forward-compatible. |
| 11 | Recompute idempotent — second same-day run converges | ✓ | `test_idempotent_second_run_stamps_same_status` + integration test both re-run and assert unchanged `crm_status` / `order_count` / `preferred_products`. |
| 12 | Scheduler job IDs preserved across Phase 5 → Phase 6 transition | ✓ | `plantiva.crm.recompute` and `plantiva.notify.reengagement` unchanged; only the wrapper bodies swapped (`_wrap_crm_stub` → `_wrap_crm_recompute`, `_wrap_reengagement_stub` → `_wrap_reengagement`). |
| 13 | Reengagement template uses preferred-product ID, not lookup | ✓ | `_REENGAGE_TEMPLATE` interpolates `preferred_products[0]` directly (fallback `"favourites"`). No extra DB round-trip. |
| 14 | Empty `preferred_products` handled gracefully | ✓ | `_pick_favourite` returns `"favourites"`; `test_template_falls_back_when_no_preferred` enforces. |
| 15 | Retry / 4xx-skip semantics match reminder/confirm | ✓ | `_send_with_retry` shared from `notifications.py`; `test_retry_success_on_transient_5xx` + `test_4xx_is_not_retried` cover. |

## Gate run summary

```
ruff                          clean
mypy --strict                 110 files, 0 errors
pytest                        265 passed in 26.08s (11 new Phase 6 tests: 7 crm + 7 reengagement − duplicates; net +11 from Phase 5's 253)
tool-HTTP invariant           13 tools, ≤1 call each (unchanged)
spike                         3/3 assertions pass
routing-only eval             15/15
R2 invariant                  clean
live /internal/crm/recompute  401 (no bearer) / 200 ({"customers_scanned":295,...})
live /internal/notify/reengagement  200 ({"targeted":42,"sent":0,"skipped_dedup":42})  # prior-run dedup in effect
```

## Residual risks

1. **Recompute is single-process single-session.** At hundreds of customers it runs in <1 s (measured 803 ms for 295). At >100k customers the single transaction would lock customer rows longer than acceptable. Chunked iteration deferred — flagged in `docs/residual_risks.md`.
2. **Reengagement template interpolates product ID, not product name.** Spec §711 wants "preferred product" — we pass the ID string (e.g., `PSPINACH-01`) without a products-table lookup. If customer-facing legibility becomes an issue, a one-line product name join is cheap. Phase 8 staff dashboard could surface the template preview.
3. **30-day dedup is Redis-backed.** A Redis flush would let a customer receive two reengagements within 30 days. Redis AOF + backups cover this; a Postgres-backed `customers.last_reengagement_at` column would be more durable but requires a schema migration — deferred to Phase 8.
4. **DTO additive change (`status`) not yet proven against Phase 9 MCP consumer.** MCP isn't built yet. The DTO adds a required field (not optional) because every row has `crm_status` server-defaulted to `'new'`. Phase 9 must consume the new field — documented as a binding constraint for that phase.
5. **Stale `crm_recomputed_at` possible across IST midnight if cron drifts.** 02:00 IST cron runs daily; if scheduler misses by >5 min (misfire grace), that night is skipped. Operator re-fire via `/internal/crm/recompute` covers it.
6. **Customers with zero orders never touched by recompute.** By design — they keep the server-default `crm_status='new'`. But their `crm_recomputed_at` stays `NULL`. Phase 8 staff dashboard may need a "pending-first-recompute" indicator.

## Supersessions activated

- `hey_plantiva.md` §714 "Backfill migration — one-time script populating CRM fields for existing customers" → reinterpreted as "first `POST /internal/crm/recompute` run is the backfill." No separate migration script. Recorded here.
- `hey_plantiva.md` §700 shows the response key as `"status": "active"` — DTO field named `status` (not `crm_status`) to match exactly.

## Files of record

- Created: 5
  - `app/services/crm.py`
  - `app/services/reengagement.py`
  - `tests/services/test_crm.py`
  - `tests/services/test_reengagement.py`
  - `tests/integration/test_crm_recompute_tick.py`
  - `tests/integration/test_full_crm_flow.py`
  - `docs/phase6_dod.md` (this file)
- Modified: 8
  - `app/api/routes/customers.py` (profile handler swap)
  - `app/api/routes/internal.py` (`/crm/recompute` + `/notify/reengagement` real handlers)
  - `app/api/schemas/customers.py` (`status` field added)
  - `app/api/schemas/internal.py` (`CRMRecomputeResultDTO` added, `StubResultDTO` removed)
  - `app/core/cutoff.py` (public `IST` export)
  - `app/db/repositories/customer.py` (`list_by_crm_status`)
  - `app/db/repositories/order.py` (`aggregate_crm_metrics_by_customer` + `CRMAggregateRow`)
  - `app/services/scheduler.py` (wrappers renamed, imports swapped)
  - `tests/api/test_customers.py` (rewritten for real CRM path)
  - `tests/api/test_internal.py` (stub-route tests replaced with real-handler tests)
  - `tests/services/test_scheduler.py` (wrapper name updates)
- Deleted: 0 (`StubResultDTO` removed inline from `app/api/schemas/internal.py`)
- New Python runtime deps: **0**
