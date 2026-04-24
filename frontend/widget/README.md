# @plantiva/widget

React 19 + Vite 8 + TypeScript 5.9 + Tailwind CSS v4 rewrite of the Plantiva
web widget. Compiles to `../../app/widget/static/`, which FastAPI serves via
its existing `StaticFiles` mount. Zero backend contract change.

## Prerequisites

- Node ≥ 22.12.0 (see `.nvmrc`)
- pnpm ≥ 10.0.0

## Scripts

```bash
pnpm install --frozen-lockfile   # reproducible install from pnpm-lock.yaml
pnpm dev                         # Vite dev server on :5173
pnpm build                       # tsc --noEmit + vite build → app/widget/static/
pnpm lint                        # ESLint 9 flat config
pnpm format:check                # Prettier verify
pnpm test                        # Vitest 4 (jsdom + Testing Library)
pnpm test:coverage               # v8 coverage, thresholds enforced
pnpm test:e2e                    # Playwright 1.59 (chromium + webkit)
```

## Dev workflow

1. `pnpm dev` for iteration on `http://localhost:5173` against a mocked WS.
2. For real-backend smoke, run `docker compose up -d`, then `pnpm build`, then
   open `http://localhost:8000/widget/static/demo.html`.

## Contract with the backend

The WebSocket + `/widget/audio` shapes are fixed by
`app/api/schemas/widget.py` and `app/api/schemas/widget_audio.py`. Do not
change the frame types / field names without a backend PR in lockstep.

## Version pins

All dep versions are pinned via `package.json` + committed `pnpm-lock.yaml`.
Upgrades go through the AGENTS.md dependency intelligence gate.
