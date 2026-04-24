"""Phase 7 web widget — static assets served from `static/`.

This package exists only so `StaticFiles(directory="app/widget/static")`
has a stable, install-safe path after `uv sync` / `pip install -e`.
No Python is imported from here at runtime.
"""
