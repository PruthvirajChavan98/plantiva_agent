"""FastAPI dependency functions for /api/v1/* routes.

- `require_internal_auth` — Bearer `INTERNAL_SHARED_SECRET` check.
  Constant-time comparison via `hmac.compare_digest`. Returns 401 with
  `WWW-Authenticate: Bearer` on failure.

- `get_customer_or_none` — shared customer lookup by phone. Returns
  `None` when the phone is unknown; routes decide whether to 404 or
  return an `ErrEnvelope`. Kept here so every phone-scoped route reads
  the customer the same way.
"""

from __future__ import annotations

import hmac
from typing import TYPE_CHECKING, Annotated

from fastapi import Header, HTTPException, Request, status

from app.db.repositories import CustomerRepository

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.db.models import Customer


async def require_internal_auth(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    """Reject requests without a valid Bearer `INTERNAL_SHARED_SECRET`."""
    expected = request.app.state.settings.internal_shared_secret.get_secret_value()
    if authorization is None or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    presented = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(presented, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid token",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def get_customer_or_none(
    phone: str, session: AsyncSession,
) -> Customer | None:
    """Return the customer with this phone, or `None`.

    Centralises the lookup so routes don't duplicate the pattern. Callers
    decide the error shape — typically `ErrEnvelope("Customer not found")`
    rather than HTTP 404, to keep the envelope contract uniform.
    """
    repo = CustomerRepository(session)
    return await repo.get_by_phone(phone)
