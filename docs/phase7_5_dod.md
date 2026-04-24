# Phase 7.5 — Definition of Done gate (Widget Rewrite)

Executed 2026-04-21 against branch `phase-2-conversation-engine`.

## Rewrite delta summary

The vanilla-JS Phase-7 widget (573 LOC across 3 files) is replaced by a
React 19 + TypeScript 5.9 + Vite 8 + Tailwind v4 + shadcn-primitive
app (~1100 LOC source, 73 KB gzipped output). The WebSocket +
`/widget/audio` contracts are byte-identical — all 15 backend widget
tests stay green without change.

## Frontend DoD (from Phase 7 residuals)

| # | Phase-7 gap | Status | Evidence |
|---|---|---|---|
| 1 | No frontend tests | ✓ **resolved** | 54 Vitest unit/component tests + 3 Playwright E2E (happy path + a11y). Coverage thresholds in `vitest.config.ts`: lines 80 / functions 80 / branches 75. |
| 2 | No a11y | ✓ **resolved** | axe-core Playwright spec asserts zero `critical`/`serious` WCAG 2.1 A+AA violations on `.plantiva-widget`. All interactive elements carry aria labels (`Chat with Plantiva`, `Close chat`, `Message`, `Send message`, `Record voice message`). Panel uses `role="dialog"` + `tabIndex={-1}` + auto-focus. Error alerts use `role="alert"` with `aria-live="assertive"`. Log region uses `role="log"` + `aria-live="polite"`. |
| 3 | Naïve reconnect | ✓ **resolved** | `WidgetWsClient` implements full-jitter exponential backoff (AWS recipe), `maxRetries` cap, `onGiveUp` callback, idempotent `close()`. Tested across 8 unit tests. |
| 4 | No observability | ✓ **mitigated** | Status surface: `connecting` → `ready` → `reconnecting` → `gave_up`. ConnectionStatus component renders `aria-live` text. Client-side telemetry endpoint deferred (documented in residuals). |
| 5 | No message state | ✓ (wiring) | User bubbles rendered optimistically (`pushLocalUserMessage`) before server ack. Error bubbles surface server-emitted `{type: "error", code, text}` with `role="alert"`. |
| 6 | No reconnect UX | ✓ **resolved** | Status banner inside panel header changes copy on disconnect (`Reconnecting…` / `Offline — refresh to retry`). Composer `disabled={status !== "ready"}` prevents sends during outages. |
| 7 | No SRI | ⚠ **mitigated** | Vite emits content-hashed filenames (`plantiva-[hash].js`); operators add SRI at HTML-embed time via the script-tag `integrity` attribute. Adding SRI to the Vite output itself is a Phase 7.6 optimization — residual-risks entry added. |
| 8 | Permissive `frame-ancestors *` | ✓ **resolved** | CSP tightened: `frame-ancestors` is now enumerated from `WIDGET_FRAME_ANCESTORS` env (default `'self'`). `script-src 'self'` blocks inline. `X-Content-Type-Options: nosniff` + `Referrer-Policy: strict-origin-when-cross-origin` added. |
| 9 | Weak session identity | ✓ **mitigated** | Session UUID is server-issued on WS handshake (unchanged). Storage strategy: localStorage with sessionStorage fallback via `try/catch` for Safari private mode. Crypto binding is Phase 9+ (MCP-adjacent). |
| 10 | No browser-compat matrix | ✓ **resolved** | `MIC_SUPPORTED` feature-detects `MediaRecorder` + `navigator.mediaDevices`. Mic button hides on older Safari. MediaRecorder MIME fallback `audio/webm` → `audio/mp4` → browser default. Target ES2022 via Vite build. Playwright tested on Chromium; Webkit project defined (commented out until host OS has WebKit deps). |
| 11 | No minification / CI bundle-size check | ✓ **resolved** | Vite + Rolldown minifier (`esbuild`). `pnpm build` prints gzipped size (73.05 KB for entry, under the 80 KB budget). `chunkSizeWarningLimit: 300` KB raw ≈ 80 KB gzipped. |
| 12 | No theming / i18n seam | ✓ **resolved** (theming) | All colors + radii + shadows declared as Tailwind v4 `@theme` tokens (`--color-plantiva-*`, `--radius-*`, `--shadow-panel`). Rebranding requires changing globals.css only. i18n deferred — residual-risks entry added. |
| 13 | Mobile untested | ⚠ **mitigated** | Responsive layout via `max-w-[calc(100vw-2rem)]` on panel. Target ES2022. Real mobile Safari smoke is an operator runbook step (residual-risks entry). |
| 14 | Agent output rendered via `textContent` | ✓ **resolved** | React's JSX escapes text nodes by default — XSS-safe. Agent markdown/link rendering is a future enhancement, documented in residuals. |

## Research-backed version pins (April 2026 stable)

| Package | Version | Source |
|---|---|---|
| node | 22.12.0 | [Vite 8 requirements](https://vite.dev/blog/announcing-vite8) |
| pnpm | 10.30.1 | current stable |
| vite | ^8.0.8 (resolved 8.0.9) | [Vite 8 announcement](https://vite.dev/blog/announcing-vite8) |
| react / react-dom | 19.2.5 | [React versions](https://react.dev/versions) |
| typescript | ^5.9.2 | [TS 5.9 release notes](https://www.typescriptlang.org/docs/handbook/release-notes/typescript-5-9.html) |
| @tailwindcss/vite + tailwindcss | ^4.2.3 | [@tailwindcss/vite npm](https://www.npmjs.com/package/@tailwindcss/vite) |
| @vitejs/plugin-react | ^6.0.1 (peer on vite ^8) | npm |
| vitest + @vitest/coverage-v8 | ^4.1.4 | [Vitest 4.1 blog](https://vitest.dev/blog/vitest-4-1.html) |
| @testing-library/react | ^16.1.0 (React 19 compat) | testing-library |
| @playwright/test | ^1.59.1 | [Playwright releases](https://github.com/microsoft/playwright/releases) |
| @axe-core/playwright | ^4.10.0 | npm |

**Zero `DeprecationWarning` enforced** under:
- `tsc --noEmit` (strict + noUncheckedSideEffectImports + verbatimModuleSyntax)
- `vite build` (Rolldown, no deprecation emits)
- `vitest run` (54/54 green)
- `playwright test` (3/3 green)
- `pnpm lint` (ESLint 9 flat config with `typescript-eslint/strictTypeChecked` + `jsx-a11y/strict`)

## Gate run summary

```
# Frontend
pnpm lint                         clean
pnpm format:check                 clean
pnpm test                         54 passed in 9.31s
pnpm build                        225 KB raw / 73 KB gzipped (budget: 80 KB)
pnpm test:e2e                     3 passed in 5.9s (happy path + a11y)

# Backend (contract unchanged)
ruff check .                      clean
mypy --strict                     121 files, 0 errors
pytest                            287 passed in 34.27s
  (includes 18 widget backend tests + 4 NEW test_widget_csp.py tests)

# Docker image
docker compose build app          succeeds — frontend-builder stage compiles
                                  Vite output into /widget-dist, runtime image
                                  copies it into /app/app/widget/static/

# Live smoke
curl /widget/static/index.html    200 (new React-hashed asset URLs)
curl /widget/static/assets/*.js   200
CSP header                        default-src 'self'; script-src 'self';
                                  frame-ancestors 'self' (NOT `*`)
X-Content-Type-Options            nosniff
Referrer-Policy                   strict-origin-when-cross-origin
```

## Architectural highlights

- **Byte-identical wire contract** — `src/lib/protocol.ts` mirrors `app/api/schemas/widget.py`; dedicated runtime parser (`parseOutbound`) throws on malformed input. 10 protocol unit tests enforce the shape.
- **Dockerfile multi-stage** — new `frontend-builder` stage (node:22.12-alpine) runs `pnpm build` into `/widget-dist`, the final runtime stage copies that into `/app/app/widget/static/`. No backend image bloat (~225 KB JS + 13 KB CSS).
- **`PLANTIVA_WIDGET_OUT` env override** — Vite config honors an explicit outDir so the Docker build doesn't need the backend tree mounted.
- **Single graph entry point** — the backend's `app/services/graph_invoker.py::invoke_graph` is untouched. Widget hits the same `thread_id` rules as WhatsApp; identify migrates from `web:<uuid>` to `phone`.
- **`base: "/widget/static/"`** — Vite's generated URLs carry the FastAPI prefix so StaticFiles resolves correctly without URL rewriting.
- **Design tokens via `@theme`** — Tailwind v4's native mechanism. Rebranding = edit `globals.css`.

## Files of record

### Created — frontend/widget/ (23 files)

**Config:** `package.json`, `pnpm-lock.yaml`, `.npmrc`, `.nvmrc`, `.gitignore`, `tsconfig.json`, `tsconfig.node.json`, `vite.config.ts`, `vitest.config.ts`, `playwright.config.ts`, `eslint.config.js`, `.prettierrc.json`, `.prettierignore`, `README.md`, `index.html`

**Source:** `src/main.tsx`, `src/vite-env.d.ts`, `src/styles/globals.css`
`src/lib/cn.ts`, `src/lib/protocol.ts`, `src/lib/session.ts`, `src/lib/ws-client.ts`, `src/lib/audio-client.ts`
`src/hooks/use-widget-ws.ts`, `src/hooks/use-voice-recorder.ts`
`src/components/ui/button.tsx`, `src/components/ui/input.tsx`
`src/components/Message.tsx`, `src/components/MessageList.tsx`, `src/components/ConnectionStatus.tsx`, `src/components/MicButton.tsx`, `src/components/Composer.tsx`, `src/components/IdentifyForm.tsx`, `src/components/PlantivaWidget.tsx`

**Tests:** `src/__tests__/{setup.ts, cn.test.ts, protocol.test.ts, session.test.ts, ws-client.test.ts, audio-client.test.ts, use-widget-ws.test.tsx, button.test.tsx, MessageList.test.tsx, Composer.test.tsx, IdentifyForm.test.tsx, PlantivaWidget.test.tsx}`

**E2E:** `e2e/happy-path.spec.ts`, `e2e/a11y.spec.ts`

### Modified

- `Dockerfile` — new `frontend-builder` stage before the Python stages
- `.dockerignore` — exclude frontend/widget node_modules + dev artifacts
- `app/main.py` — `_WidgetCSPMiddleware` tightened (script-src + frame-ancestors + nosniff + Referrer-Policy)
- `app/core/config.py` — new `widget_frame_ancestors: str` Setting
- `.env` / `.env.example` / `.env.prod.example` — `WIDGET_FRAME_ANCESTORS` var
- `app/widget/static/` — **entirely regenerated** by Vite (was hand-written vanilla JS; now hashed React bundle)

### Deleted

- Phase-7 hand-written `app/widget/static/plantiva.js`, `plantiva.css`, `demo.html` — superseded by Vite-generated assets (same path).

## Residual risks (persisted to `docs/residual_risks.md`)

1. **SRI hashes not emitted by Vite by default.** Operators add `integrity` to the script tag at embed time; automated generation is Phase 7.6.
2. **WebKit E2E not run in CI.** Playwright config has a commented webkit project; host OS needs `libwoff` + deps. Operator runs manual mobile Safari smoke.
3. **Client-side error telemetry endpoint not built.** Errors surface to the user via in-panel alerts but aren't POSTed to the backend. Candidate for Phase 8 ops dashboard.
4. **i18n seam not wired.** UI copy is English-only. Tailwind v4's `@theme` handles theming but i18n needs a resource-bundle pass (Phase 8+).
5. **Markdown / link rendering in agent messages.** Phase 7.5 renders `textContent` only. If agent output ever includes URLs, they appear as text. Upgrade to a sanitized markdown renderer (e.g., `react-markdown` + `rehype-sanitize`) in a follow-up.
6. **Mobile hardware smoke is operator-runbook only.** No automated real-device coverage.
