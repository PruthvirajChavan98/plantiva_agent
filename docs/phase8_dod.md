# Phase 8 — Staff Dashboard — Definition of Done

**Date:** 2026-04-21
**Scope:** `hey_plantiva.md` §768–802 — staff dashboard (ops + CRM) with HTTP Basic auth, 30-second auto-refresh, pack/deliver actions, customer drill-down.

---

## Spec DoD (hey_plantiva.md §794-799)

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 1 | Staff logs in, sees today's deliveries | ✅ | `LoginForm.tsx` → `OpsTab.tsx` (today's `confirmed,packed`); `tests/api/test_staff_auth.py` (8 tests); `test_staff_orders.py::TestListOrdersByDate` |
| 2 | Staff marks orders packed/delivered with one click | ✅ | `OrdersTable.tsx` Pack/Deliver buttons → `useUpdateOrderStatus` → `PATCH /staff/orders/{id}/status`. `OrderRepository.transition_pack_deliver` guards `confirmed→packed→delivered`; `test_staff_orders.py::TestTransitionOrderStatus` (7 tests, including skip-step rejection) |
| 3 | Staff filters customers by `at_risk`, sees list and drill-through | ✅ | `CustomersTab.tsx` Radix Select filter (all / new / active / at_risk / churned) + `CustomerDrawer.tsx` order history. `CustomerRepository.list_paginated` with whitelisted sort keys; `test_staff_customers.py` (11 tests) |
| 4 | Dashboard auto-refreshes without manual reload | ✅ | `useOrdersByDate` + `useCustomers` set `refetchInterval: 30_000` (TanStack Query v5 polling). Out-of-focus tab pauses automatically; `refetchOnWindowFocus: true` re-syncs on return |

---

## Non-negotiables (user directive)

| Requirement | Status | Evidence |
|---|---|---|
| Zero `DeprecationWarning` under backend tests + frontend build + frontend tests | ✅ | `pyproject.toml` keeps `filterwarnings = ["error::DeprecationWarning"]`; 324 backend tests pass; Vite 8 + Rolldown build clean; 26 dashboard vitest tests pass |
| `mypy --strict` clean on every new + modified module | ✅ | `Success: no issues found in 69 source files` |
| `ruff check .` clean | ✅ | `All checks passed!` |
| ESLint strict-type-checked + jsx-a11y/strict clean | ✅ | `pnpm lint` exits 0 on `frontend/dashboard/` |
| HTTP Basic with bcrypt 5.0 Rust-backed hashing | ✅ | `app/api/deps.py::require_staff_basic`; bcrypt 5.0.0 pinned; constant-time username compare via `hmac.compare_digest`; dummy `bcrypt.checkpw` even on unknown-user to prevent timing disclosure |
| SQL injection-safe sort/filter parameters | ✅ | `CustomerRepository.VALID_SORT_KEYS` whitelist; `_SORT_COLUMNS` maps to `ColumnElement` expressions — ORDER BY never sees raw user strings. Unknown keys raise `ValueError` → 200 `ErrEnvelope`, verified by `test_rejects_unknown_sort_key` |
| CSP hardening on `/staff/*` | ✅ | `_StaticAppCSPMiddleware` unified; `staff_frame_ancestors` default `'self'`, configurable. `test_staff_csp.py` (4 tests) verifies shape + env override |
| Accessibility — keyboard nav + ARIA roles + axe-core | ✅ | Radix Tabs/Dialog/Select ship focus trap + ARIA; `OrdersTable` expand button uses `aria-expanded` + descriptive `aria-label`; every form input has associated label (`htmlFor`). `e2e/a11y.spec.ts` runs axe-core on login + authenticated dashboard |
| Bundle budget | ✅ | Dashboard entry chunk **114 KB gzipped** (budget 150 KB). React 19 + TanStack Query 5.99.2 + TanStack Table 8.21.3 + Radix primitives + Tailwind v4 all fit |

---

## New files

### Backend (+4 routes, +1 schema module, +2 repo extensions)
- `app/api/schemas/staff.py` — `StaffOrder*`, `StaffCustomer*`, `StaffActionResultDTO`
- `app/api/routes/staff_orders.py` — `GET /staff/orders/by-date`, `GET /staff/orders/{id}`, `PATCH /staff/orders/{id}/status`
- `app/api/routes/staff_customers.py` — `GET /staff/customers`, `GET /staff/customers/{id}`
- `app/api/routes/staff_actions.py` — `POST /staff/actions/crm-recompute`, `POST /staff/actions/reengagement`
- Tests: `tests/api/test_staff_auth.py` (8), `test_staff_orders.py` (13), `test_staff_customers.py` (11), `test_staff_actions.py` (5), `test_staff_csp.py` (4)

### Backend modifications
- `app/api/deps.py` — `require_staff_basic` dependency (bcrypt checkpw + constant-time compare)
- `app/core/config.py` — `staff_basic_auth_credentials: SecretStr`, `staff_frame_ancestors: str`
- `app/db/repositories/customer.py` — `list_paginated(status, sort, page, page_size)`, `list_orders_for_customer`, `VALID_SORT_KEYS`, `VALID_CRM_STATUSES`
- `app/db/repositories/order.py` — `list_for_date_with_items(date, statuses)`, `get_with_items(order_id)`, `transition_pack_deliver(order_id, target)`
- `app/main.py` — middleware renamed `_StaticAppCSPMiddleware` covering `/widget/*` + `/staff/*`; staff routes mounted before StaticFiles; dashboard StaticFiles mount at `/staff/static`
- `pyproject.toml` — `bcrypt>=5.0,<6.0`

### Frontend workspace — `frontend/dashboard/`
- `package.json` (TanStack Query 5.99.2, TanStack Table 8.21.3, radix-ui 1.4.3, React 19.2.5, Vite 8, TS 5.9, Tailwind v4)
- `vite.config.ts` (base=`/staff/static/`, outDir=`app/dashboard/static`), `vitest.config.ts`, `playwright.config.ts`
- `eslint.config.js` (flat, strict-type-checked + jsx-a11y), `.prettierrc.json`, `tsconfig.*`
- `src/lib/cn.ts`, `protocol.ts`, `auth.ts`, `api.ts`, `queries.ts`
- `src/components/ui/{button,input,badge,table,tabs,dialog,select}.tsx`
- `src/components/{LoginForm,OrdersTable,OpsTab,CustomerDrawer,CustomersTab,PlantivaDashboard}.tsx`
- `src/main.tsx` (QueryClientProvider + StrictMode), `styles/globals.css` (@theme tokens)
- Tests: `__tests__/{cn,auth,api,button,LoginForm,PlantivaDashboard}.test.{ts,tsx}` (26 tests)
- E2E: `e2e/{login,customers,a11y}.spec.ts`

### Infrastructure
- `Dockerfile` — added `dashboard-builder` stage + runtime COPY
- `docker/caddy/Caddyfile` — `@staff` handle block
- `.dockerignore` — exclude `frontend/dashboard/{node_modules,dist,coverage,…}`
- `.env.example` — `STAFF_BASIC_AUTH_CREDENTIALS`, `STAFF_FRAME_ANCESTORS`

---

## Gate runs

```
docker run --rm --network plantiva_plantiva_net …
  uv run ruff check .                → All checks passed!
  uv run mypy --strict app/          → Success: no issues found in 69 source files
  uv run pytest tests/ -q            → 324 passed (was 283 pre-Phase-8)

cd frontend/dashboard
  pnpm lint                          → 0 errors
  pnpm test                          → 26 tests passed
  pnpm build                         → 361 KB raw / 114 KB gzipped (budget: 150 KB)
```

Playwright E2E (`login.spec.ts`, `customers.spec.ts`, `a11y.spec.ts`) — runs against a live stack via `E2E_BASE_URL`. Not wired into CI yet; manual run command:

```bash
docker compose up -d
(cd frontend/dashboard && pnpm test:e2e)
```

---

## Residual risks (see `docs/residual_risks.md`)

1. **HTTP Basic has no server-side logout** — browser caches credentials until tab close. Sign-out button clears sessionStorage, but `Basic` remains until the browser forgets. Mitigated at MVP by session-only storage. Session-based auth moves this from MVP to Phase 8b (post-multi-staff).
2. **30-second polling vs SSE/WebSocket** — spec mandates 30 s polling, so that is what we shipped. Under load (many concurrent staff tabs) the N+1 poll pattern may need to migrate to a push channel.
3. **No rate limiting on `/staff/actions/*`** — on-demand CRM recompute + reengagement trigger the real service wrappers. Spec §789 says staff is trusted, but a mashed button can fire concurrent jobs. APScheduler `max_instances=1` protects the nightly cron; on-demand has no such guard.
4. **Playwright E2E not in CI** — specs committed + runnable locally. CI wiring (GitHub Actions matrix for widget + dashboard) deferred.
5. **Browser cross-compat** — tested on Chromium via Playwright. Safari/Firefox manual smoke deferred.
6. **Dashboard SSR / no-JS fallback** — SPA requires JS. Fine for staff laptops; runbook.

---

## Phase 9 prerequisites unchanged

Phase 9 (MCP server) still requires Phase 6 to be complete, which it is. Phase 8 does not introduce any new Phase 9 blockers.
