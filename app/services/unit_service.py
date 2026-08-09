"""Product unit service: IMEI/serial registration, lookup and status changes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import or_, select

from ..core.exceptions import (
    BusinessRuleError,
    DuplicateError,
    NotFoundError,
    ValidationError,
)
from ..models.enums import MovementType, ProductType, UnitStatus
from ..models.inventory import InventoryMovement
from ..models.product import Product
from ..models.product_unit import ProductUnit
from ..repositories.inventory_repository import ProductUnitRepository
from .base import ServiceBase
from .inventory_service import InventoryService


@dataclass
class UnitData:
    imei1: str | None = None
    imei2: str | None = None
    serial_number: str | None = None
    purchase_price: float | None = None
    selling_price: float | None = None
    warranty_start: date | None = None
    warranty_end: date | None = None


def validate_imei(imei: str) -> str:
    """Basic IMEI format validation: 15 digits, optionally spaced."""
    cleaned = "".join(ch for ch in imei.strip() if ch.isdigit())
    if len(cleaned) != 15:
        raise ValidationError("IMEI must be exactly 15 digits.")
    return cleaned


class ProductUnitService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = ProductUnitRepository(self.session)
        self.inventory = InventoryService(self.session, self.current_user)

    def _validate_unit(self, product: Product, data: UnitData) -> None:
        if product.product_type != ProductType.SERIALIZED:
            raise BusinessRuleError(
                f"'{product.name}' is not a serialized product."
            )
        if not data.imei1 and not data.serial_number:
            raise ValidationError("Each unit needs an IMEI or a serial number.")
        if data.imei1:
            cleaned = validate_imei(data.imei1)
            if self.repo.get_by_imei(cleaned) is not None:
                raise DuplicateError(f"IMEI '{cleaned}' already exists.")
        if data.serial_number and self.repo.get_by_serial(data.serial_number):
            raise DuplicateError(f"Serial '{data.serial_number}' already exists.")

    def register_units(
        self,
        product: Product,
        units: list[UnitData],
        purchase_id: int | None = None,
        purchase_item_id: int | None = None,
        reason: str = "Unit registration",
        require_permission: bool = True,
    ) -> list[ProductUnit]:
        if require_permission:
            self.require_permission("INVENTORY_ADJUST")
        created: list[ProductUnit] = []
        for data in units:
            self._validate_unit(product, data)
            imei1 = validate_imei(data.imei1) if data.imei1 else None
            warranty_start = data.warranty_start
            warranty_end = data.warranty_end
            if product.warranty_enabled and product.warranty_duration_days and not warranty_end:
                warranty_start = warranty_start or date.today()
                warranty_end = warranty_start + timedelta(
                    days=product.warranty_duration_days
                )
            unit = ProductUnit(
                product_id=product.id,
                imei1=imei1,
                imei2=data.imei2,
                serial_number=data.serial_number,
                purchase_id=purchase_id,
                purchase_item_id=purchase_item_id,
                status=UnitStatus.IN_STOCK,
                purchase_price=data.purchase_price,
                selling_price=data.selling_price,
                warranty_start=warranty_start,
                warranty_end=warranty_end,
            )
            self.session.add(unit)
            self.session.flush()
            created.append(unit)

        if created:
            self.session.add(
                InventoryMovement(
                    product_id=product.id,
                    movement_type=MovementType.PURCHASE,
                    quantity=len(created),
                    reference=f"PUR-{purchase_id}" if purchase_id else None,
                    reason=reason,
                    user_id=self.current_user.id if self.current_user else None,
                )
            )
            self.session.flush()
        return created

    def get(self, unit_id: int) -> ProductUnit:
        return self.repo.get_or_404(unit_id)

    def get_by_imei(self, imei: str) -> ProductUnit | None:
        return self.repo.get_by_imei(imei)

    def list_units(
        self,
        search: str = "",
        product_id: int | None = None,
        status: UnitStatus | None = None,
        limit: int = 500,
    ) -> list[ProductUnit]:
        stmt = select(ProductUnit).order_by(ProductUnit.id.desc())
        if product_id:
            stmt = stmt.where(ProductUnit.product_id == product_id)
        if status:
            stmt = stmt.where(ProductUnit.status == status)
        if search.strip():
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    ProductUnit.imei1.ilike(term),
                    ProductUnit.imei2.ilike(term),
                    ProductUnit.serial_number.ilike(term),
                )
            )
        return list(self.session.scalars(stmt.limit(limit)).all())

    def change_status(
        self,
        unit: ProductUnit,
        new_status: UnitStatus,
        reason: str = "",
    ) -> ProductUnit:
        self.require_permission("INVENTORY_ADJUST")
        if unit.status == new_status:
            return unit

        old_in_stock = unit.status == UnitStatus.IN_STOCK
        new_in_stock = new_status == UnitStatus.IN_STOCK

        if unit.status == UnitStatus.SOLD and new_status not in (
            UnitStatus.RETURNED,
            UnitStatus.REPAIRED,
        ):
            raise BusinessRuleError(
                "Sold units can only move to RETURNED or REPAIRED status."
            )

        unit.status = new_status
        self.session.flush()

        # Serialized stock is derived from IN_STOCK units; log the change.
        if old_in_stock != new_in_stock:
            if new_status == UnitStatus.DAMAGED:
                movement_type = MovementType.DAMAGE
            elif new_status == UnitStatus.LOST:
                movement_type = MovementType.LOSS
            elif new_status == UnitStatus.RETURNED:
                movement_type = MovementType.RETURN
            elif new_in_stock:
                movement_type = MovementType.ADJUSTMENT
            else:
                movement_type = MovementType.ADJUSTMENT
            self.session.add(
                InventoryMovement(
                    product_id=unit.product_id,
                    movement_type=movement_type,
                    quantity=-1 if not new_in_stock else 1,
                    reference=f"UNIT-{unit.id}",
                    reason=reason.strip() or f"Status: {unit.status.value}",
                    user_id=self.current_user.id if self.current_user else None,
                )
            )
            self.session.flush()
        return unit
