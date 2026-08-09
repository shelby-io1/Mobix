"""Inventory service: current stock and low-stock helpers.

Full movement logging and adjustments arrive in Phase 4; this phase only
needs read-side stock queries for the catalog UI.
"""

from __future__ import annotations

from sqlalchemy import func, select

from ..models.enums import ProductType, UnitStatus
from ..models.inventory import Inventory
from ..models.product import Product
from ..models.product_unit import ProductUnit
from ..repositories.inventory_repository import (
    InventoryRepository,
    ProductUnitRepository,
)
from .base import ServiceBase


class InventoryService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.inv_repo = InventoryRepository(self.session)
        self.unit_repo = ProductUnitRepository(self.session)

    def stock_for_product(self, product: Product) -> int:
        if product.product_type == ProductType.SERIALIZED:
            return len(self.unit_repo.available_for_product(product.id))
        return self.inv_repo.quantity(product.id)

    def stock_for_products(self, products: list[Product]) -> dict[int, int]:
        """Batch stock lookup for a list of products."""
        if not products:
            return {}
        ids = [p.id for p in products]
        result: dict[int, int] = {}

        non_serialized_ids = [
            p.id for p in products if p.product_type == ProductType.NON_SERIALIZED
        ]
        if non_serialized_ids:
            rows = self.session.execute(
                select(Inventory.product_id, Inventory.quantity).where(
                    Inventory.product_id.in_(non_serialized_ids)
                )
            ).all()
            result.update({row[0]: row[1] for row in rows})

        serialized_ids = [
            p.id for p in products if p.product_type == ProductType.SERIALIZED
        ]
        if serialized_ids:
            rows = self.session.execute(
                select(ProductUnit.product_id, func.count(ProductUnit.id))
                .where(
                    ProductUnit.product_id.in_(serialized_ids),
                    ProductUnit.status == UnitStatus.IN_STOCK,
                )
                .group_by(ProductUnit.product_id)
            ).all()
            result.update({row[0]: row[1] for row in rows})

        return {pid: result.get(pid, 0) for pid in ids}

    def low_stock(self, limit: int = 100) -> list[tuple[Product, int]]:
        """Products whose available stock is at or below their minimum."""
        products = self.session.scalars(
            select(Product).where(Product.active.is_(True))
        ).all()
        stock = self.stock_for_products(list(products))
        low = [
            (p, stock[p.id])
            for p in products
            if (p.minimum_stock or 0) > 0 and stock[p.id] <= p.minimum_stock
        ]
        low.sort(key=lambda item: item[1] - item[0].minimum_stock)
        return low[:limit]
