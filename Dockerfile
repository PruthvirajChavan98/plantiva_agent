# syntax=docker/dockerfile:1.7
#
# Plantiva app container — multi-stage build on python:3.11-slim-bookworm.
# Stage 1 installs deps with uv against the committed uv.lock (frozen).
# Stage 2 copies the venv + source into a lean runtime image with a
# non-root user. TZ is UTC; app converts to IST at service boundaries.

# ---------- builder ----------
FROM python:3.11.10-slim-bookworm AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# uv is pulled from Astral's official image. Pinned tag.
COPY --from=ghcr.io/astral-sh/uv:0.9.8 /uv /uvx /bin/

# IMPORTANT: builder WORKDIR is /app (not /build). uv-generated venv
# scripts bake absolute shebangs like `#!/app/.venv/bin/python`; if
# builder and runtime disagree on the venv path, every entry point
# (uvicorn, alembic, ...) breaks with "no such file or directory".
WORKDIR /app

# Layer-cache dep install by copying only metadata first.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-install-project --no-dev

# Copy project source. These directories are created in sub-phases 1c–1f;
# `docker compose build` against a partial tree is not expected until 1f.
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

# uv in runtime so `uv run alembic`, `uv run python seed.py` work per the
# Phase 1 DoD gate commands.
COPY --from=ghcr.io/astral-sh/uv:0.9.8 /uv /uvx /bin/

# Non-root user.
RUN groupadd --gid 1000 plantiva \
    && useradd --uid 1000 --gid plantiva --create-home --shell /bin/bash plantiva

WORKDIR /app

COPY --from=builder --chown=plantiva:plantiva /app/.venv /app/.venv
COPY --from=builder --chown=plantiva:plantiva /app/app /app/app
COPY --from=builder --chown=plantiva:plantiva /app/migrations /app/migrations
COPY --from=builder --chown=plantiva:plantiva /app/alembic.ini /app/seed.py /app/pyproject.toml /app/uv.lock /app/README.md /app/

USER plantiva

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
