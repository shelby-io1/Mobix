"""Customer and supplier repositories."""

from __future__ import annotations

from sqlalchemy import func, or_, select

from ..models.customer import Customer
from ..models.supplier import Supplier
from .base import BaseRepository


class CustomerRepository(BaseRepository[Customer]):
    model = Customer

    def get_by_code(self, code: str) -> Customer | None:
        return self.session.scalar(
            select(Customer).where(Customer.customer_code == code.strip())
        )

    def find_by_name(self, name: str) -> Customer | None:
        """Exact, case-insensitive lookup by customer name."""
        name = name.strip()
        return self.session.scalar(
            select(Customer).where(func.lower(Customer.name) == name.lower())
        )

    def search(self, term: str, limit: int = 50) -> list[Customer]:
        term = term.strip()
        stmt = (
            select(Customer)
            .where(
                or_(
                    Customer.name.ilike(f"%{term}%"),
                    Customer.phone.ilike(f"%{term}%"),
                    Customer.customer_code.ilike(f"%{term}%"),
                )
            )
            .order_by(Customer.name)
            .limit(limit)
        )
        return list(self.session.scalars(stmt).all())


class SupplierRepository(BaseRepository[Supplier]):
    model = Supplier

    def search(self, term: str, limit: int = 50) -> list[Supplier]:
        term = term.strip()
        stmt = (
            select(Supplier)
            .where(
                or_(
                    Supplier.name.ilike(f"%{term}%"),
                    Supplier.phone.ilike(f"%{term}%"),
                    Supplier.supplier_code.ilike(f"%{term}%"),
                )
            )
            .order_by(Supplier.name)
            .limit(limit)
        )
        return list(self.session.scalars(stmt).all())
