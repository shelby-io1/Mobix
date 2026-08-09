"""Warranty repositories: listing, expiry queries and claims."""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, or_, select

from ..models.customer import Customer
from ..models.enums import WarrantyStatus
from ..models.product import Product
from ..models.product_unit import ProductUnit
from ..models.sale import Sale
from ..models.warranty import Warranty, WarrantyClaim
from .base import BaseRepository


class WarrantyRepository(BaseRepository[Warranty]):
    model = Warranty

    def list_filtered(
        self,
        search: str = "",
        status: WarrantyStatus | None = None,
        expiring_within_days: int | None = None,
        limit: int = 500,
    ) -> list[Warranty]:
        today = date.today()
        stmt = (
            select(Warranty)
            .outerjoin(Product, Warranty.product_id == Product.id)
            .outerjoin(Customer, Warranty.customer_id == Customer.id)
            .order_by(Warranty.warranty_end.asc(), Warranty.id.desc())
        )
        if search.strip():
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    Product.name.ilike(term),
                    Product.sku.ilike(term),
                    Customer.name.ilike(term),
                    Customer.phone.ilike(term),
                )
            )
        if status is not None:
            stmt = stmt.where(Warranty.status == status.value)
        if expiring_within_days is not None:
            stmt = stmt.where(
                Warranty.status == WarrantyStatus.ACTIVE.value,
                Warranty.warranty_end <= today.fromordinal(today.toordinal() + expiring_within_days),
            )
        return list(self.session.scalars(stmt.limit(limit)).all())

    def expiring_within(self, days: int) -> list[Warranty]:
        return self.list_filtered(expiring_within_days=days, limit=200)

    def count_active(self) -> int:
        return (
            self.session.scalar(
                select(func.count())
                .select_from(Warranty)
                .where(Warranty.status == WarrantyStatus.ACTIVE.value)
            )
            or 0
        )


class WarrantyClaimRepository(BaseRepository[WarrantyClaim]):
    model = WarrantyClaim

    def list_for_warranty(self, warranty_id: int) -> list[WarrantyClaim]:
        stmt = select(WarrantyClaim).where(
            WarrantyClaim.warranty_id == warranty_id
        ).order_by(WarrantyClaim.claim_date.desc())
        return list(self.session.scalars(stmt).all())
