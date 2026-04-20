"""PaymentRepository — persistence for the ``payments`` table.

Spec signatures: `hey_plantiva.md` lines 413-415.

Status transitions:
- ``pending`` — created by `create()` when we generate a Razorpay link
- ``completed`` — set by `mark_completed()` after Razorpay webhook with
  verified HMAC (Phase 3)
- ``failed`` — not yet implemented; Phase 3 payment failure handler
"""

from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Payment


class PaymentRepository:
    """Persistence operations for the ``Payment`` aggregate."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        order_id: str,
        razorpay_link_id: str,
        payment_link_url: str,
    ) -> Payment:
        """Insert a ``pending`` payment for the given order.

        One payment per order (``UNIQUE(order_id)``). A second `create`
        for the same order surfaces an integrity error on flush.
        """
        payment = Payment(
            order_id=order_id,
            razorpay_link_id=razorpay_link_id,
            payment_link_url=payment_link_url,
            status="pending",
        )
        self._session.add(payment)
        await self._session.flush()
        return payment

    async def get_by_order_id(self, order_id: str) -> Payment | None:
        """Return the single payment row for ``order_id``, or ``None``."""
        stmt = select(Payment).where(Payment.order_id == order_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def mark_completed(
        self,
        order_id: str,
        razorpay_payment_id: str,
    ) -> bool:
        """Idempotent transition of the payment for ``order_id`` to ``completed``.

        Returns ``True`` on a real state change, ``False`` if the
        payment was already ``completed`` (idempotent no-op — Razorpay
        webhook retries are normal). Raises ``LookupError`` if no
        payment row exists.
        """
        existing = await self.get_by_order_id(order_id)
        if existing is None:
            msg = f"payment not found for order_id={order_id!r}"
            raise LookupError(msg)
        if existing.status == "completed":
            return False
        stmt = (
            update(Payment)
            .where(Payment.order_id == order_id)
            .values(
                razorpay_payment_id=razorpay_payment_id,
                status="completed",
                paid_at=func.now(),
            )
        )
        await self._session.execute(stmt)
        await self._session.flush()
        return True
