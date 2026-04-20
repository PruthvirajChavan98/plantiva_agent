"""Repository pattern — single gateway to the ORM.

Load-bearing invariant (`CLAUDE.md`): domain code imports repositories
from here; it never imports ``sqlalchemy`` directly. Enforced by grep
guard in verification.
"""

from app.db.repositories.basket import BasketRepository
from app.db.repositories.customer import CustomerRepository
from app.db.repositories.order import OrderRepository
from app.db.repositories.payment import PaymentRepository
from app.db.repositories.product import ProductRepository

__all__ = [
    "BasketRepository",
    "CustomerRepository",
    "OrderRepository",
    "PaymentRepository",
    "ProductRepository",
]
