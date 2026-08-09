"""Phase 4 tests: inventory, stock movements and IMEI unit management."""

from __future__ import annotations

import pytest

from app.core.exceptions import (
    BusinessRuleError,
    DuplicateError,
    ValidationError,
)
from app.models.enums import MovementType, ProductType, UnitStatus
from app.models.inventory import Inventory, InventoryMovement
from app.models.product_unit import ProductUnit
from app.services.inventory_service import InventoryService
from app.services.notification_service import NotificationService
from app.services.product_service import ProductData, ProductService
from app.services.unit_service import ProductUnitService, UnitData


def make_product(sku="SKU-INV-1", **overrides) -> ProductData:
    values = dict(
        sku=sku,
        name="Wireless Charger",
        product_type=ProductType.NON_SERIALIZED,
        selling_price=5000,
        cost_price=3800,
        minimum_stock=3,
    )
    values.update(overrides)
    return ProductData(**values)


def create_product(session, sku="SKU-INV-1", product_type=ProductType.NON_SERIALIZED, **overrides) -> object:
    overrides.setdefault("product_type", product_type)
    return ProductService(session).create(make_product(sku=sku, **overrides))


def unit_data(imei1="351234567890123") -> UnitData:
    return UnitData(imei1=imei1, purchase_price=60000, selling_price=75000)


# ---- Stock adjustments ----
def test_stock_adjustment_updates_quantity_and_logs(session):
    product = create_product(session)
    service = InventoryService(session)
    new_qty = service.adjust_stock(product, 10, reason="Opening stock")
    assert new_qty == 10
    inventory = session.query(Inventory).filter_by(product_id=product.id).one()
    assert inventory.quantity == 10

    service.adjust_stock(product, 13, reason="Count fix")
    assert session.query(Inventory).filter_by(product_id=product.id).one().quantity == 13

    movements = service.list_movements(product_id=product.id)
    assert len(movements) == 2
    assert movements[0].movement_type == MovementType.ADJUSTMENT
    assert movements[0].quantity == 3
    assert movements[1].quantity == 10
    assert movements[1].reason == "Opening stock"


def test_negative_stock_rejected(session):
    product = create_product(session)
    service = InventoryService(session)
    service.adjust_stock(product, 5)
    with pytest.raises(ValidationError):
        service.adjust_stock(product, -1)


def test_serialized_product_cannot_be_adjusted_by_quantity(session):
    product = create_product(session, sku="SKU-INV-SER", product_type=ProductType.SERIALIZED)
    service = InventoryService(session)
    with pytest.raises(ValidationError):
        service.adjust_stock(product, 5)


# ---- Serialized units (IMEI) ----
def test_register_units_stock_and_movement(session):
    product = create_product(session, sku="SKU-INV-S1", product_type=ProductType.SERIALIZED)
    service = ProductUnitService(session)
    units = service.register_units(
        product,
        [unit_data("351234567890001"), unit_data("351234567890002")],
        reason="Stock in",
    )
    assert len(units) == 2
    assert all(u.status == UnitStatus.IN_STOCK for u in units)

    inventory = InventoryService(session)
    assert inventory.stock_for_product(product) == 2
    assert len(service.repo.available_for_product(product.id)) == 2

    movement = session.query(InventoryMovement).filter_by(product_id=product.id).one()
    assert movement.movement_type == MovementType.PURCHASE
    assert movement.quantity == 2


def test_imei_format_validated(session):
    product = create_product(session, sku="SKU-INV-S2", product_type=ProductType.SERIALIZED)
    service = ProductUnitService(session)
    with pytest.raises(ValidationError):
        service.register_units(product, [unit_data("12345")])


def test_duplicate_imei_rejected(session):
    product = create_product(session, sku="SKU-INV-S3", product_type=ProductType.SERIALIZED)
    service = ProductUnitService(session)
    service.register_units(product, [unit_data("351234567890010")])
    with pytest.raises(DuplicateError):
        service.register_units(product, [unit_data("351234567890010")])


def test_duplicate_serial_rejected(session):
    product = create_product(session, sku="SKU-INV-S4", product_type=ProductType.SERIALIZED)
    service = ProductUnitService(session)
    first = UnitData(imei1="351234567890011", serial_number="SN-0001")
    second = UnitData(imei1="351234567890012", serial_number="SN-0001")
    service.register_units(product, [first])
    with pytest.raises(DuplicateError):
        service.register_units(product, [second])


def test_unit_status_change_logs_damage(session):
    product = create_product(session, sku="SKU-INV-S5", product_type=ProductType.SERIALIZED)
    service = ProductUnitService(session)
    unit = service.register_units(product, [unit_data("351234567890020")])[0]
    assert InventoryService(session).stock_for_product(product) == 1

    service.change_status(unit, UnitStatus.DAMAGED, reason="Screen cracked")
    assert unit.status == UnitStatus.DAMAGED
    assert InventoryService(session).stock_for_product(product) == 0

    movement = service.inventory.list_movements(product_id=product.id)[0]
    assert movement.movement_type == MovementType.DAMAGE
    assert movement.quantity == -1


def test_sold_unit_only_returned_or_repaired(session):
    product = create_product(session, sku="SKU-INV-S6", product_type=ProductType.SERIALIZED)
    service = ProductUnitService(session)
    unit = service.register_units(product, [unit_data("351234567890021")])[0]
    unit.status = UnitStatus.SOLD
    session.flush()
    with pytest.raises(BusinessRuleError):
        service.change_status(unit, UnitStatus.DAMAGED)

    service.change_status(unit, UnitStatus.RETURNED, reason="Customer returned")
    assert unit.status == UnitStatus.RETURNED


# ---- Alerts ----
def test_low_stock_and_out_of_stock_detected(session):
    low = create_product(session, sku="SKU-INV-LOW")
    oos = create_product(session, sku="SKU-INV-OOS", minimum_stock=1)
    service = InventoryService(session)
    service.adjust_stock(low, 2)  # min 3 -> low
    service.adjust_stock(oos, 0)  # zero -> out of stock

    low_names = {p.name for p, _q in service.low_stock()}
    assert low.name in low_names
    oos_names = {p.name for p, _q in service.out_of_stock()}
    assert oos.name in oos_names


def test_stock_alerts_created_once(session):
    product = create_product(session, sku="SKU-INV-ALERT", minimum_stock=4)
    InventoryService(session).adjust_stock(product, 1)
    notifications = NotificationService(session).generate_stock_alerts()
    titles = [n.title for n in notifications]
    assert f"Low stock: {product.name}" in titles

    assert NotificationService(session).generate_stock_alerts() == []
    assert NotificationService(session).unread_count() == 1
    NotificationService(session).mark_all_read()
    assert NotificationService(session).unread_count() == 0


# ---- Lookups ----
def test_list_units_search_by_imei(session):
    product = create_product(session, sku="SKU-INV-S7", product_type=ProductType.SERIALIZED)
    service = ProductUnitService(session)
    service.register_units(
        product,
        [unit_data("351234567890030"), unit_data("351234567890031")],
    )
    found = service.list_units(search="890030")
    assert len(found) == 1
    assert found[0].imei1 == "351234567890030"

    by_status = service.list_units(product_id=product.id, status=UnitStatus.IN_STOCK)
    assert len(by_status) == 2
