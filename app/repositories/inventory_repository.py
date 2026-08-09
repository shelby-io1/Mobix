"""Inventory and product-unit repository."""

from __future__ import annotations

from sqlalchemy import select

from ..models.enums import UnitStatus
from ..models.inventory import Inventory, InventoryMovement
from ..models.product_unit import ProductUnit
from .base import BaseRepository


class InventoryRepository(BaseRepository[Inventory]):
    model = Inventory

    def get_by_product(self, product_id: int) -> Inventory | None:
        return self.session.scalar(
            select(Inventory).where(Inventory.product_id == product_id)
        )

    def quantity(self, product_id: int) -> int:
        inv = self.get_by_product(product_id)
        return inv.quantity if inv else 0


class InventoryMovementRepository(BaseRepository[InventoryMovement]):
    model = InventoryMovement


class ProductUnitRepository(BaseRepository[ProductUnit]):
    model = ProductUnit

    def get_by_imei(self, imei: str) -> ProductUnit | None:
        return self.session.scalar(
            select(ProductUnit).where(ProductUnit.imei1 == imei.strip())
        )

    def get_by_serial(self, serial: str) -> ProductUnit | None:
        return self.session.scalar(
            select(ProductUnit).where(ProductUnit.serial_number == serial.strip())
        )

    def available_for_product(self, product_id: int) -> list[ProductUnit]:
        stmt = (
            select(ProductUnit)
            .where(
                ProductUnit.product_id == product_id,
                ProductUnit.status == UnitStatus.IN_STOCK,
            )
            .order_by(ProductUnit.id)
        )
        return list(self.session.scalars(stmt).all())
