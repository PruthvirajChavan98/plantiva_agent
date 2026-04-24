"""Observability primitives — structured telemetry + per-request measurement.

Kept thin and import-cheap so agent-graph modules can depend on it without
pulling the full FastAPI / SQLAlchemy surface.
"""
