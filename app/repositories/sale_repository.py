"""Sale and purchase repositories."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from ..models.purchase import Purchase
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


class PurchaseRepository(BaseRepository[Purchase]):
    model = Purchase

    def by_number(self, purchase_number: str) -> Purchase | None:
        return self.session.scalar(
            select(Purchase).where(Purchase.purchase_number == purchase_number)
        )
