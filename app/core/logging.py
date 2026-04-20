"""Structured JSON logging via ``structlog``.

Non-negotiable (`hey_plantiva.md` line 32): all production logs are JSON.
`print()` is forbidden in `app/**` (enforced by ruff rule ``T20``).

A redaction processor drops any context key whose name matches
``/.*(KEY|SECRET|TOKEN|PASSWORD).*/i`` — belt-and-braces on top of the
``SecretStr`` fields in `app.core.config`.

This module also bridges stdlib ``logging`` (Uvicorn, SQLAlchemy,
Alembic) into the same JSON stream so log shape is uniform.
"""

from __future__ import annotations

import logging
import re
import sys
from typing import Any

import structlog
from structlog.types import EventDict, WrappedLogger

_SECRET_KEY_PATTERN = re.compile(r".*(KEY|SECRET|TOKEN|PASSWORD).*", re.IGNORECASE)
_REDACTED: str = "***"


def _redact_secrets(
    _logger: WrappedLogger,
    _method_name: str,
    event_dict: EventDict,
) -> EventDict:
    """Drop any event-dict key whose name hints at a secret."""
    for key in list(event_dict.keys()):
        if _SECRET_KEY_PATTERN.match(str(key)):
            event_dict[key] = _REDACTED
    return event_dict


def _resolve_level(level: str) -> int:
    """Map a log-level name to its numeric value, defaulting to INFO."""
    return logging.getLevelNamesMapping().get(level.upper(), logging.INFO)


def configure_logging(level: str = "INFO") -> None:
    """Configure ``structlog`` + stdlib logging for JSON output.

    Call once per process, early in startup (the FastAPI ``lifespan``
    hook does this before any other initialisation).
    """
    numeric_level = _resolve_level(level)

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _redact_secrets,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    structlog.configure(
        processors=[*shared_processors, structlog.processors.JSONRenderer()],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )

    # Route stdlib-logging records through the same processor chain.
    formatter = structlog.stdlib.ProcessorFormatter(
        processor=structlog.processors.JSONRenderer(),
        foreign_pre_chain=shared_processors,
    )
    stream_handler = logging.StreamHandler(stream=sys.stdout)
    stream_handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.handlers = [stream_handler]
    root_logger.setLevel(numeric_level)

    # Quiet overly chatty libraries unless explicitly debugging.
    for noisy in ("uvicorn.access", "sqlalchemy.engine"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
