"""Supplier and purchase repositories."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, or_, select

from ..models.enums import PurchaseStatus
from ..models.purchase import Purchase
from ..models.purchase_item import PurchaseItem, PurchasePayment
from ..models.supplier import Supplier
from .base import BaseRepository


class SupplierRepository(BaseRepository[Supplier]):
    model = Supplier

    def get_by_code(self, code: str) -> Supplier | None:
        return self.session.scalar(
            select(Supplier).where(Supplier.supplier_code == code.strip())
        )

    def search(self, term: str = "", include_inactive: bool = False) -> list[Supplier]:
        stmt = select(Supplier).order_by(Supplier.name)
        if term.strip():
            pattern = f"%{term.strip()}%"
            stmt = stmt.where(
                or_(
                    Supplier.name.ilike(pattern),
                    Supplier.supplier_code.ilike(pattern),
                    Supplier.phone.ilike(pattern),
                )
            )
        if not include_inactive:
            stmt = stmt.where(Supplier.active.is_(True))
        return list(self.session.scalars(stmt).all())

    def purchase_count(self) -> dict[int, int]:
        rows = self.session.execute(
            select(Purchase.supplier_id, func.count(Purchase.id))
            .where(Purchase.supplier_id.isnot(None))
            .group_by(Purchase.supplier_id)
        ).all()
        return {row[0]: row[1] for row in rows}


class PurchaseRepository(BaseRepository[Purchase]):
    model = Purchase

    def next_sequence(self) -> int:
        current = self.session.scalar(select(func.max(Purchase.id)))
        return (current or 0) + 1

    def list_filtered(
        self,
        search: str = "",
        supplier_id: int | None = None,
        status: PurchaseStatus | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
    ) -> list[Purchase]:
        stmt = select(Purchase).order_by(
            Purchase.purchase_date.desc(), Purchase.id.desc()
        )
        if search.strip():
            stmt = stmt.where(Purchase.purchase_number.ilike(f"%{search.strip()}%"))
        if supplier_id:
            stmt = stmt.where(Purchase.supplier_id == supplier_id)
        if status:
            stmt = stmt.where(Purchase.status == status)
        if start:
            stmt = stmt.where(Purchase.purchase_date >= start)
        if end:
            stmt = stmt.where(Purchase.purchase_date <= end)
        return list(self.session.scalars(stmt.limit(limit)).all())


class PurchaseItemRepository(BaseRepository[PurchaseItem]):
    model = PurchaseItem


class PurchasePaymentRepository(BaseRepository[PurchasePayment]):
    model = PurchasePayment
