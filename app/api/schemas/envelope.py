"""Universal envelope types for /api/v1/* responses.

Every route returns either `OkEnvelope[T]` or `ErrEnvelope`. Tools and
the MCP server (Phase 9) consume identical shapes:

    {"ok": true,  "data": { ... }}
    {"ok": false, "error": "human-readable message"}

Business-level errors (unknown product, empty basket) are HTTP 200 with
`ok=false`. HTTP 4xx/5xx are reserved for envelope-level failures
(auth, malformed request, route not found, unexpected server error).
"""

from __future__ import annotations

from typing import Generic, Literal, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class OkEnvelope(BaseModel, Generic[T]):
    """Success envelope — `data` carries the domain DTO."""

    ok: Literal[True] = True
    data: T


class ErrEnvelope(BaseModel):
    """Expected-error envelope — `error` is a human-readable phrase."""

    ok: Literal[False] = False
    error: str
