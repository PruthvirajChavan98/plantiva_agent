# syntax=docker/dockerfile:1.7
#
# Plantiva app container — multi-stage build.
#
# Stages:
#   1. widget-builder    (node:22.12-alpine) — compiles the React/Vite
#      customer widget into `/widget-dist`.
#   2. dashboard-builder (node:22.12-alpine) — compiles the React/Vite
#      staff dashboard into `/dashboard-dist`.
#   3. builder           (python:3.11-slim-bookworm) — installs Python
#      deps via uv against the frozen lockfile, copies backend source.
#   4. runtime           (python:3.11-slim-bookworm) — lean image with
#      non-root user; pulls the Python venv from `builder` and both
#      compiled frontends.
#
# TZ is UTC; app converts to IST at service boundaries.

# ---------- widget-builder ----------
FROM node:22.12.0-alpine AS widget-builder

ENV PNPM_HOME=/pnpm \
    PATH=/pnpm:$PATH
# Install pnpm directly — corepack sig verification against newer pnpm
# versions on older Node base images is flaky. Pinned version matches
# `packageManager` in frontend/widget/package.json.
RUN npm install -g pnpm@10.30.1

WORKDIR /src
COPY frontend/widget/package.json frontend/widget/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile

COPY frontend/widget/. ./
# Vite config writes to `../../app/widget/static/`. From /src that
# resolves to `/app/widget/static/` which doesn't exist in this stage
# — override outDir here to a known absolute path we can COPY in the
# runtime stage. Done via env the vite config reads:
ENV PLANTIVA_WIDGET_OUT=/widget-dist
RUN mkdir -p /widget-dist && pnpm build

# ---------- dashboard-builder ----------
FROM node:22.12.0-alpine AS dashboard-builder

ENV PNPM_HOME=/pnpm \
    PATH=/pnpm:$PATH
RUN npm install -g pnpm@10.30.1

WORKDIR /src
COPY frontend/dashboard/package.json frontend/dashboard/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile

COPY frontend/dashboard/. ./
# Same absolute-path override trick as widget-builder.
ENV PLANTIVA_DASHBOARD_OUT=/dashboard-dist
RUN mkdir -p /dashboard-dist && pnpm build

# ---------- builder ----------
FROM python:3.11.10-slim-bookworm AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.9.8 /uv /uvx /bin/

# IMPORTANT: builder WORKDIR is /app. uv-generated venv scripts bake
# absolute shebangs like `#!/app/.venv/bin/python`; builder and runtime
# must agree on the venv path.
WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-install-project --no-dev

COPY app ./app
COPY migrations ./migrations
COPY alembic.ini seed.py ./

RUN uv sync --frozen --no-dev

# ---------- runtime ----------
FROM python:3.11.10-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=UTC \
    PATH=/app/.venv/bin:$PATH

COPY --from=ghcr.io/astral-sh/uv:0.9.8 /uv /uvx /bin/

RUN groupadd --gid 1000 plantiva \
    && useradd --uid 1000 --gid plantiva --create-home --shell /bin/bash plantiva

WORKDIR /app

COPY --from=builder --chown=plantiva:plantiva /app/.venv /app/.venv
COPY --from=builder --chown=plantiva:plantiva /app/app /app/app
COPY --from=builder --chown=plantiva:plantiva /app/migrations /app/migrations
COPY --from=builder --chown=plantiva:plantiva /app/alembic.ini /app/seed.py /app/pyproject.toml /app/uv.lock /app/README.md /app/

# Phase 7.5: the React widget bundle replaces the hand-written vanilla
# JS Phase 7 assets that `builder` copied via `COPY app ./app`. The
# final `app/widget/static/` directory is strictly Vite output.
COPY --from=widget-builder --chown=plantiva:plantiva \
     /widget-dist/. /app/app/widget/static/

# Phase 8: the React staff dashboard bundle. The `builder` stage
# copies in a placeholder `app/dashboard/static/.gitkeep`; we replace
# that directory entirely with the compiled artefact.
COPY --from=dashboard-builder --chown=plantiva:plantiva \
     /dashboard-dist/. /app/app/dashboard/static/

USER plantiva

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
