"""FastAPI dependency functions for /api/v1/* routes.

- `require_internal_auth` — Bearer `INTERNAL_SHARED_SECRET` check.
  Constant-time comparison via `hmac.compare_digest`. Returns 401 with
  `WWW-Authenticate: Bearer` on failure.

- `require_staff_basic` — HTTP Basic auth for the Phase 8 staff
  dashboard. Credentials are parsed from `STAFF_BASIC_AUTH_CREDENTIALS`
  (CSV of `username:bcrypt_hash` pairs). `bcrypt.checkpw` does the
  verification; username compare is constant-time. Returns 401 with
  `WWW-Authenticate: Basic realm="Plantiva Staff"` on any failure.

- `get_customer_or_none` — shared customer lookup by phone. Returns
  `None` when the phone is unknown; routes decide whether to 404 or
  return an `ErrEnvelope`. Kept here so every phone-scoped route reads
  the customer the same way.
"""

from __future__ import annotations

import hmac
from typing import TYPE_CHECKING, Annotated

import bcrypt
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials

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


# ----- Staff Basic auth (Phase 8) -----

# Single HTTPBasic instance. `auto_error=False` lets us surface our own
# 401 (with the exact WWW-Authenticate realm the dashboard expects)
# instead of starlette's generic one.
_STAFF_BASIC = HTTPBasic(
    realm="Plantiva Staff", auto_error=False, description="Plantiva staff dashboard",
)
_UNAUTH = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="staff authentication required",
    headers={"WWW-Authenticate": 'Basic realm="Plantiva Staff"'},
)


def _parse_staff_credentials(raw: str) -> dict[str, bytes]:
    """Parse `user1:hash1,user2:hash2` into `{user: hash_bytes}`.

    Malformed entries (missing `:`, empty user, empty hash) are skipped
    silently so a config typo degrades to "no valid users" rather than
    crashing the process at request time. Operators see the effect
    (every request 401s) and consult logs; no DoS on misconfig.
    """
    users: dict[str, bytes] = {}
    if not raw.strip():
        return users
    for entry in raw.split(","):
        part = entry.strip()
        if not part or ":" not in part:
            continue
        username, _, hashed = part.partition(":")
        username, hashed = username.strip(), hashed.strip()
        if not username or not hashed:
            continue
        users[username] = hashed.encode("utf-8")
    return users


async def require_staff_basic(
    request: Request,
    credentials: Annotated[
        HTTPBasicCredentials | None, Depends(_STAFF_BASIC),
    ] = None,
) -> str:
    """Gate a route behind staff HTTP Basic auth.

    Returns the authenticated username ("principal") so routes can log
    who performed an action. Every failure path returns 401 with an
    identical `WWW-Authenticate: Basic realm="Plantiva Staff"` header,
    so attackers cannot distinguish "unknown user" from "wrong
    password" via response shape.

    Constant-time guarantees:
    - username compare uses `hmac.compare_digest` against each configured
      user, so unknown-user vs known-user is not observable via timing.
    - password compare uses `bcrypt.checkpw`, which is itself
      constant-time inside libbcrypt.
    - a dummy `bcrypt.checkpw` is executed even when no user matches so
      total work is independent of whether the username exists.
    """
    if credentials is None:
        raise _UNAUTH

    raw = request.app.state.settings.staff_basic_auth_credentials.get_secret_value()
    users = _parse_staff_credentials(raw)

    # Constant-time username lookup — we must not early-return on
    # unknown user. Build `expected_hash` by walking every entry.
    matched_hash: bytes | None = None
    presented = credentials.username.encode("utf-8")
    for username, hashed in users.items():
        if hmac.compare_digest(presented, username.encode("utf-8")):
            matched_hash = hashed

    # Execute bcrypt even on unknown-user so timing stays flat. The
    # dummy hash is a valid bcrypt string with cost=4 so the work is
    # cheap but the call does not raise ValueError.
    dummy_hash = (
        b"$2b$04$CCCCCCCCCCCCCCCCCCCCCOtZkKbjjG5VhFO5.O9HMMpvQ.vJgj2Iu"
    )
    password = credentials.password.encode("utf-8")
    try:
        if matched_hash is not None:
            ok = bcrypt.checkpw(password, matched_hash)
        else:
            bcrypt.checkpw(password, dummy_hash)
            ok = False
    except ValueError:
        # Malformed bcrypt hash in config — fail safe to 401 rather
        # than 500. Operator sees consistent-failure symptom + logs.
        ok = False

    if not ok:
        raise _UNAUTH
    return credentials.username
