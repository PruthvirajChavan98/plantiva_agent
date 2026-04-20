"""Tool surface for the Plantiva agent graph.

Each tool is a `@tool`-decorated async function that:
1. Accepts ``config: RunnableConfig`` as its last parameter.
2. Opens an ``AsyncSession`` via ``db_session_factory`` from ``config["configurable"]``.
3. Uses a repository from ``app.db.repositories`` — no direct SQLAlchemy.
4. Returns a JSON-serializable dict with a canonical envelope:
   - ``{"ok": True, "data": {...}}`` on success
   - ``{"ok": False, "error": "<human-readable phrase>"}`` on expected failure
5. Raises on unexpected failures — the specialist's ReAct loop handles.

Re-exports every public tool for easy import in `app/agents/nodes/specialists.py`.
Order + payment tool groups land in later sub-phases.
"""

from app.agents.tools.crm import get_customer_profile
from app.agents.tools.order import (
    add_to_basket,
    cancel_order,
    check_order_cutoff,
    get_order_status,
    get_pending_order,
    place_order,
    remove_from_basket,
    view_basket,
)
from app.agents.tools.payment import check_payment_status, generate_payment_link
from app.agents.tools.product import get_delivery_info, get_product_catalog

__all__ = [
    "add_to_basket",
    "cancel_order",
    "check_order_cutoff",
    "check_payment_status",
    "generate_payment_link",
    "get_customer_profile",
    "get_delivery_info",
    "get_order_status",
    "get_pending_order",
    "get_product_catalog",
    "place_order",
    "remove_from_basket",
    "view_basket",
]
