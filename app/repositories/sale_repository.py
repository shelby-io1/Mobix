"""Sale repository: listing, filtering and invoice numbering."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, or_, select

from ..models.customer import Customer
from ..models.enums import SaleStatus
from ..models.sale import Sale
from .base import BaseRepository


class SaleRepository(BaseRepository[Sale]):
    model = Sale

    def between(self, start: datetime, end: datetime) -> list[Sale]:
        stmt = (
            select(Sale)
            .where(Sale.sale_date >= start, Sale.sale_date < end)
            .order_by(Sale.sale_date.desc())
        )
        return list(self.session.scalars(stmt).all())

    def by_invoice(self, invoice_number: str) -> Sale | None:
        return self.session.scalar(
            select(Sale).where(Sale.invoice_number == invoice_number)
        )

    def next_sequence(self) -> int:
        current = self.session.scalar(select(func.max(Sale.id)))
        return (current or 0) + 1

    def list_filtered(
        self,
        search: str = "",
        customer_id: int | None = None,
        status: SaleStatus | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
    ) -> list[Sale]:
        stmt = select(Sale).outerjoin(Customer).order_by(
            Sale.sale_date.desc(), Sale.id.desc()
        )
        if search.strip():
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    Sale.invoice_number.ilike(term),
                    Customer.name.ilike(term),
                    Customer.phone.ilike(term),
                )
            )
        if customer_id:
            stmt = stmt.where(Sale.customer_id == customer_id)
        if status:
            stmt = stmt.where(Sale.status == status)
        if start:
            stmt = stmt.where(Sale.sale_date >= start)
        if end:
            stmt = stmt.where(Sale.sale_date <= end)
        return list(self.session.scalars(stmt.limit(limit)).all())
