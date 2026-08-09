"""Product repository."""

from __future__ import annotations

from sqlalchemy import or_, select

from ..models.product import Product
from .base import BaseRepository


class ProductRepository(BaseRepository[Product]):
    model = Product

    def search(self, term: str, limit: int = 50) -> list[Product]:
        """Search by name, SKU, barcode or brand name (for POS lookup)."""
        term = term.strip()
        stmt = (
            select(Product)
            .outerjoin(Product.brand)
            .where(
                or_(
                    Product.name.ilike(f"%{term}%"),
                    Product.sku.ilike(f"%{term}%"),
                    Product.barcode.ilike(f"%{term}%"),
                )
            )
            .order_by(Product.name)
            .limit(limit)
        )
        return list(self.session.scalars(stmt).all())

    def get_by_sku(self, sku: str) -> Product | None:
        return self.session.scalar(
            select(Product).where(Product.sku == sku.strip())
        )

    def get_by_barcode(self, barcode: str) -> Product | None:
        return self.session.scalar(
            select(Product).where(Product.barcode == barcode.strip())
        )
