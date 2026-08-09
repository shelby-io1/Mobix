"""Category and brand repositories."""

from __future__ import annotations

from sqlalchemy import func, or_, select

from ..models.brand import Brand
from ..models.category import Category
from .base import BaseRepository


class CategoryRepository(BaseRepository[Category]):
    model = Category

    def search(self, term: str, limit: int = 100) -> list[Category]:
        term = term.strip()
        stmt = select(Category)
        if term:
            stmt = stmt.where(Category.name.ilike(f"%{term}%"))
        stmt = stmt.order_by(Category.name).limit(limit)
        return list(self.session.scalars(stmt).all())

    def get_by_name(self, name: str) -> Category | None:
        return self.session.scalar(select(Category).where(Category.name == name.strip()))

    def product_count(self) -> dict[int, int]:
        from ..models.product import Product

        rows = self.session.execute(
            select(Category.id, func.count(Product.id))
            .outerjoin(Product, Product.category_id == Category.id)
            .group_by(Category.id)
        ).all()
        return {row[0]: row[1] for row in rows}


class BrandRepository(BaseRepository[Brand]):
    model = Brand

    def search(self, term: str, limit: int = 100) -> list[Brand]:
        term = term.strip()
        stmt = select(Brand)
        if term:
            stmt = stmt.where(Brand.name.ilike(f"%{term}%"))
        stmt = stmt.order_by(Brand.name).limit(limit)
        return list(self.session.scalars(stmt).all())

    def get_by_name(self, name: str) -> Brand | None:
        return self.session.scalar(select(Brand).where(Brand.name == name.strip()))

    def product_count(self) -> dict[int, int]:
        from ..models.product import Product

        rows = self.session.execute(
            select(Brand.id, func.count(Product.id))
            .outerjoin(Product, Product.brand_id == Brand.id)
            .group_by(Brand.id)
        ).all()
        return {row[0]: row[1] for row in rows}
