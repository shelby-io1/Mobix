"""Inventory service: stock, movements, adjustments and alerts.

Every stock change MUST create an InventoryMovement record. For serialized
products the available stock is derived from IN_STOCK product units, so
quantity adjustments are rejected in favour of unit status changes.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select

from ..core.constants import AUDIT_STOCK_ADJUSTED
from ..core.exceptions import (
    BusinessRuleError,
    InsufficientStockError,
    ValidationError,
)
from ..models.enums import MovementType, ProductType, UnitStatus
from ..models.inventory import Inventory, InventoryMovement
from ..models.product import Product
from ..models.product_unit import ProductUnit
from ..repositories.inventory_repository import (
    InventoryRepository,
    InventoryMovementRepository,
    ProductUnitRepository,
)
from ..services.settings_service import SettingsService
from .audit_service import AuditService
from .base import ServiceBase


class InventoryService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.inv_repo = InventoryRepository(self.session)
        self.movement_repo = InventoryMovementRepository(self.session)
        self.unit_repo = ProductUnitRepository(self.session)

    # ---- Read side ----
    def stock_for_product(self, product: Product) -> int:
        self.require_permission("INVENTORY_VIEW")
        if product.product_type == ProductType.SERIALIZED:
            return len(self.unit_repo.available_for_product(product.id))
        return self.inv_repo.quantity(product.id)

    def stock_for_products(self, products: list[Product]) -> dict[int, int]:
        self.require_permission("INVENTORY_VIEW")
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

    def low_stock(self, limit: int = 200) -> list[tuple[Product, int]]:
        self.require_permission("INVENTORY_VIEW")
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

    def out_of_stock(self, limit: int = 200) -> list[tuple[Product, int]]:
        self.require_permission("INVENTORY_VIEW")
        products = self.session.scalars(
            select(Product).where(Product.active.is_(True))
        ).all()
        stock = self.stock_for_products(list(products))
        oos = [(p, 0) for p in products if stock[p.id] == 0]
        return oos[:limit]

    # ---- Movements ----
    def list_movements(
        self,
        product_id: int | None = None,
        movement_type: MovementType | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
    ) -> list[InventoryMovement]:
        self.require_permission("INVENTORY_VIEW")
        stmt = select(InventoryMovement).order_by(
            InventoryMovement.timestamp.desc(), InventoryMovement.id.desc()
        )
        if product_id:
            stmt = stmt.where(InventoryMovement.product_id == product_id)
        if movement_type:
            stmt = stmt.where(InventoryMovement.movement_type == movement_type)
        if start:
            stmt = stmt.where(InventoryMovement.timestamp >= start)
        if end:
            stmt = stmt.where(InventoryMovement.timestamp <= end)
        return list(self.session.scalars(stmt.limit(limit)).all())

    # ---- Write side (internal helpers used by other services) ----
    def movement(
        self,
        product: Product,
        quantity_delta: int,
        movement_type: MovementType,
        reference: str | None = None,
        reason: str | None = None,
        user_id: int | None = None,
    ) -> InventoryMovement:
        """Log a stock movement WITHOUT touching the Inventory row.

        Used for serialized products whose stock is derived from IN_STOCK
        units (unit status changes are recorded by their owning service).
        """
        record = InventoryMovement(
            product_id=product.id,
            movement_type=movement_type,
            quantity=quantity_delta,
            reference=reference,
            reason=reason,
            user_id=user_id,
        )
        self.session.add(record)
        self.session.flush()
        return record

    def _apply_movement(
        self,
        product: Product,
        quantity_delta: int,
        movement_type: MovementType,
        reference: str | None = None,
        reason: str | None = None,
        user_id: int | None = None,
    ) -> int:
        """Change stock for a NON-SERIALIZED product and log a movement.

        Returns the new quantity. Callers must wrap in a transaction.
        """
        if product.product_type == ProductType.SERIALIZED:
            raise BusinessRuleError(
                "Serialized stock is tracked per unit; use IMEI management."
            )
        inv = self.inv_repo.get_by_product(product.id)
        if inv is None:
            inv = Inventory(product_id=product.id, quantity=0)
            self.session.add(inv)
        new_quantity = inv.quantity + quantity_delta
        if new_quantity < 0 and not self._negative_stock_allowed():
            raise InsufficientStockError(
                f"Insufficient stock for '{product.name}' (available: {inv.quantity})."
            )
        inv.quantity = new_quantity
        self.session.add(
            InventoryMovement(
                product_id=product.id,
                movement_type=movement_type,
                quantity=quantity_delta,
                reference=reference,
                reason=reason,
                user_id=user_id,
            )
        )
        self.session.flush()
        return new_quantity

    def _set_stock(
        self,
        product: Product,
        target_quantity: int,
        movement_type: MovementType,
        reference: str | None = None,
        reason: str | None = None,
        user_id: int | None = None,
    ) -> int:
        current = self.inv_repo.quantity(product.id)
        return self._apply_movement(
            product,
            target_quantity - current,
            movement_type,
            reference,
            reason,
            user_id,
        )

    def _negative_stock_allowed(self) -> bool:
        return SettingsService(self.session).get_bool("allow_negative_stock")

    # ---- Public adjustment API ----
    def adjust_stock(
        self,
        product: Product,
        new_quantity: int,
        reason: str = "",
        reference: str | None = None,
    ) -> int:
        """Set a NON-SERIALIZED product to an absolute quantity (logged)."""
        self.require_permission("INVENTORY_ADJUST")
        if product.product_type == ProductType.SERIALIZED:
            raise ValidationError(
                "Use IMEI management to adjust serialized inventory."
            )
        if new_quantity < 0:
            raise ValidationError("Stock cannot be negative.")
        result = self._set_stock(
            product,
            new_quantity,
            MovementType.ADJUSTMENT,
            reference,
            reason.strip() or "Manual adjustment",
            self.current_user.id if self.current_user else None,
        )
        self.session.flush()
        AuditService(self.session, self.current_user).log(
            AUDIT_STOCK_ADJUSTED,
            "Product",
            product.id,
            f"Stock adjusted to {new_quantity} for {product.name}",
        )
        return result
