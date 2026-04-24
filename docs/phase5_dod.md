# Phase 5 — Definition of Done gate

Executed 2026-04-20 against branch `phase-2-conversation-engine` (Phase 5 work on the same branch; squash at merge).

## Spec DoD checklist (`hey_plantiva.md` lines 637–673)

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | In-process scheduler runs without a separate worker | ✓ | `AsyncIOScheduler` constructed in `app/main.py` lifespan; one process. |
| 2 | 19:00 IST reminder — basket-not-ordered customers get a nudge | ✓ | `run_reminder_job` + `plantiva.notify.reminder` cron (`CronTrigger(hour=19, timezone="Asia/Kolkata")`). Tested `TestReminderJob`. |
| 3 | 07:00 IST confirm — confirmed orders for today get a greeting | ✓ | `run_confirm_job` + `plantiva.notify.confirm` cron. Covers confirmed-only filter + default today-IST delivery date. |
| 4 | 10:00 IST reengagement — at-risk customers get a re-engagement message | ✓ (stub) | `_wrap_reengagement_stub` logs `scheduler.reengagement.stub`; route `/internal/notify/reengagement` returns `{status: stub, phase: 6}`. Phase 6 replaces. |
| 5 | 02:00 IST CRM recompute — nightly batch | ✓ (stub) | `_wrap_crm_stub` + `/internal/crm/recompute` stub. Phase 6 replaces. |
| 6 | Scheduler survives process restarts — no double-send today | ✓ | Redis SET-NX dedup key `notify:{kind}:{phone}:{ist_date}` (per-order for confirm). Reminder test `test_dedup_blocks_second_run_same_day` enforces this. |
| 7 | Job failures don't crash the scheduler | ✓ | Every wrapper wraps `run_*` in `try/except Exception` + logs `scheduler.job_error`. `TestJobWrappersSwallowExceptions` enforces. |
| 8 | Per-send retry on transient 5xx | ✓ | `_send_with_retry` — up to 3 attempts with exponential backoff (1 s, 2 s). 4xx surfaces immediately. Tests: retry-success, retry-exhaust, 4xx-not-retried. |
| 9 | `/internal/notify/*` + `/internal/crm/*` routes for manual re-fire | ✓ | Four routes mounted at `/internal/*` behind `require_internal_auth` (same Bearer as `/api/v1/*`). Auth 401/401/200 verified live. |

## Revision-plan additions

| # | Item | Status | Evidence |
|---|---|---|---|
| 10 | No new Python runtime deps | ✓ | APScheduler 3.11.2 already pinned; zero changes to `pyproject.toml` deps section. |
| 11 | Zero DeprecationWarning under `-W error::DeprecationWarning` | ✓ | Pre-flight `AsyncIOScheduler.start(paused=True)` clean; full `pytest` suite runs under `filterwarnings = error::DeprecationWarning` and passes. |
| 12 | R2 invariant holds (no SQLAlchemy outside `app/db/`) | ✓ | Scheduler + notifications go through `BasketRepository.list_customers_with_baskets` + `OrderRepository.get_confirmed_for_date` + `CustomerRepository.get_by_id`. Grep verified. |
| 13 | Scheduler shutdown ordered BEFORE WAHA/Redis/DB teardown | ✓ | `app/main.py` lifespan `finally` block: `scheduler.shutdown(wait=False)` first, then `waha_client.aclose()`, `dedup_redis.aclose()`, `http_client.aclose()`, `engine.dispose()`. Prevents a firing job from hitting closed resources. |
| 14 | `SCHEDULER_ENABLED` env flag disables cron for CI | ✓ | `Settings.scheduler_enabled: bool = True`; lifespan gates `build_scheduler` + `scheduler.start()` on it. `.env.example` documents. |
| 15 | `today_ist()` helper for dedup keys | ✓ | `app/core/cutoff.py::today_ist()` returns `date` in Asia/Kolkata so 19:00 → 07:00 IST span lands on the same dedup date even across UTC midnight. |
| 16 | Per-customer reminder template includes basket item count | ✓ | `_REMINDER_TEMPLATE` fills `{n}` from `list_for_customer(customer.id)`. |
| 17 | Confirm-job dedup is order-specific | ✓ | Dedup key embeds `order_id` so a customer with two confirmed orders for today gets two confirmations. |

## Gate run summary

```
ruff                         clean
mypy --strict                104 files, 0 errors
pytest                       234 passed in 15.90s (30 new Phase 5 tests)
tool-HTTP invariant          13 tools, all ≤1 HTTP call
spike                        3/3 assertions pass
routing-only eval            15/15
R2 invariant                 clean
live app (/health)           postgres + redis healthy; waha unhealthy in dev (expected)
live /internal/notify/reminder  no bearer → 401; valid bearer → 200
live /internal stubs            {"ok":true,"data":{"status":"stub","phase":6}}
scheduler live log           scheduler.started  job_ids=[…4 ids…]
secret-leak scan (2 min)     0 hits
APScheduler DeprecationWarning pre-flight  clean
```

## Residual risks

1. **Scheduler holds ONE process.** If the Plantiva app is horizontally scaled in Phase 5+, two replicas would both fire the 19:00 reminder. Dedup catches the double-send at the per-customer level (Redis SET-NX), but the repository round-trips + log volume double unnecessarily. Single-replica is fine for current scale; add a Redis lock around `run_*_job` when scaling past one container.
2. **Missed cron window during prolonged downtime.** `misfire_grace_time=300` means a job that misses its fire by more than 5 minutes is skipped entirely (spec-aligned — we don't want a 07:00 confirmation fired at 13:00). Operators re-fire via `/internal/notify/*` with `?delivery_date=…`.
3. **APScheduler 4.x migration deferred.** 4.x is in beta as of 2026-04-20. 3.11.2 is stable + emits zero deprecation warnings today; migration optional until a security advisory lands.
4. **Reengagement + CRM recompute are stubs.** Intentional — Phase 6 wires them. `/internal/*` routes already return `{status: stub, phase: 6}` so Phase 6 can test the live path without changing the route shape.

## Supersessions activated

- `hey_plantiva.md` line 640 — "4 notifications" → implemented as 2 real + 2 stubs. Stubs replaced in Phase 6.
- `hey_plantiva.md` line 657 — reminder template → implemented verbatim ("Hi! You left {n} item(s) in your basket. Place your order by 8 PM today to get delivery tomorrow morning.")

## Files of record

- Created: 6
  - `app/services/notifications.py`
  - `app/services/scheduler.py`
  - `app/api/routes/internal.py`
  - `app/api/schemas/internal.py`
  - `tests/services/test_notifications.py`
  - `tests/services/test_scheduler.py`
  - `tests/api/test_internal.py`
  - `tests/integration/test_scheduler_tick.py`
  - `docs/phase5_dod.md` (this file)
- Modified: 8
  - `app/main.py` (scheduler in lifespan, internal router mount)
  - `app/core/config.py` (`scheduler_enabled` flag)
  - `app/core/cutoff.py` (`today_ist()` helper)
  - `app/db/repositories/basket.py` (`list_customers_with_baskets`)
  - `app/services/dedup.py` (per-call TTL override)
  - `.env.example` + `.env` (`SCHEDULER_ENABLED`)
  - `tests/db/test_basket.py` (+3 tests for new repo method)
  - `tests/test_lifespan.py` (scheduler assertions)
  - `pyproject.toml` (apscheduler mypy stub-missing override)
- Deleted: 0
- New Python runtime deps: **0** (APScheduler already pinned)
