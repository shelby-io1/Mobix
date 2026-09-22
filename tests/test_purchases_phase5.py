"""Phase 5 tests: suppliers and atomic purchases with IMEI entry."""

from __future__ import annotations

import pytest

from app.core.exceptions import (
    BalanceExceededError,
    BusinessRuleError,
    DuplicateError,
    ValidationError,
)
from app.models.enums import MovementType, PaymentMethod, ProductType, PurchaseStatus
from app.models.inventory import Inventory
from app.models.product_unit import ProductUnit
from app.models.purchase import Purchase
from app.models.purchase_item import PurchasePayment
from app.services.inventory_service import InventoryService
from app.services.product_service import ProductData, ProductService
from app.services.purchase_service import (
    PurchaseData,
    PurchaseItemData,
    PurchasePaymentData,
    PurchaseService,
)
from app.services.supplier_service import SupplierData, SupplierService
from app.services.unit_service import UnitData


def make_supplier(code="SUP-1", name="Ali Traders") -> SupplierData:
    return SupplierData(
        supplier_code=code,
        name=name,
        phone="03001234567",
        address="Saddar, Karachi",
        payment_terms="Net 30",
    )


def create_supplier(session, code="SUP-1", **overrides) -> object:
    data = make_supplier(code=code, **overrides)
    return SupplierService(session).create(data)


def test_next_supplier_code_generates_unique(session):
    service = SupplierService(session)
    code = service.next_code()
    assert code.startswith("SUP-")
    create_supplier(session, code=code)
    assert service.next_code() != code


def make_product(sku="SKU-P5-1", **overrides) -> ProductData:
    values = dict(
        sku=sku,
        name="Test Product",
        product_type=ProductType.NON_SERIALIZED,
        selling_price=15000,
        cost_price=12000,
    )
    values.update(overrides)
    return ProductData(**values)


def create_product(session, sku="SKU-P5-1", product_type=ProductType.NON_SERIALIZED, **overrides) -> object:
    overrides.setdefault("product_type", product_type)
    return ProductService(session).create(make_product(sku=sku, **overrides))


# ---- Suppliers ----
def test_supplier_crud_roundtrip(session):
    service = SupplierService(session)
    supplier = service.create(make_supplier())
    assert supplier.id is not None
    updated = service.update(supplier.id, make_supplier(name="Ali Electronics"))
    assert updated.name == "Ali Electronics"
    assert service.get(supplier.id).id == supplier.id
    assert service.count() == 1
    assert len(service.list("ali")) == 1


def test_duplicate_supplier_code_rejected(session):
    service = SupplierService(session)
    service.create(make_supplier())
    with pytest.raises(DuplicateError):
        service.create(make_supplier())


def test_supplier_deactivate_excludes_from_list(session):
    service = SupplierService(session)
    supplier = service.create(make_supplier())
    assert supplier in service.list()
    service.deactivate(supplier.id)
    assert supplier not in service.list()
    assert supplier in service.list(include_inactive=True)


# ---- Purchases (non-serialized) ----
def test_purchase_updates_stock_and_totals(session):
    supplier = create_supplier(session)
    product = create_product(session)
    service = PurchaseService(session)

    purchase = service.create_purchase(
        PurchaseData(
            supplier_id=supplier.id,
            items=[PurchaseItemData(product_id=product.id, quantity=5, cost_price=12000)],
        )
    )
    assert purchase.total == 60000
    assert purchase.balance == 60000
    assert InventoryService(session).stock_for_product(product) == 5

    movement = service.inventory.list_movements(product_id=product.id)[0]
    assert movement.movement_type == MovementType.PURCHASE
    assert movement.quantity == 5
    assert len(service.list_purchases()) == 1


def test_purchase_full_payment_balance_zero(session):
    supplier = create_supplier(session)
    product = create_product(session)
    service = PurchaseService(session)
    purchase = service.create_purchase(
        PurchaseData(
            supplier_id=supplier.id,
            items=[PurchaseItemData(product_id=product.id, quantity=2, cost_price=1000)],
            payments=[PurchasePaymentData(amount=2000)],
        )
    )
    assert purchase.paid == 2000
    assert purchase.balance == 0


def test_payment_exceeding_total_rejected(session):
    supplier = create_supplier(session)
    product = create_product(session)
    service = PurchaseService(session)
    with pytest.raises(ValidationError):
        service.create_purchase(
            PurchaseData(
                supplier_id=supplier.id,
                items=[PurchaseItemData(product_id=product.id, quantity=1, cost_price=1000)],
                payments=[PurchasePaymentData(amount=5000)],
            )
        )


def test_empty_purchase_rejected(session):
    service = PurchaseService(session)
    with pytest.raises(ValidationError):
        service.create_purchase(PurchaseData(supplier_id=None, items=[]))


def test_duplicate_product_item_rejected(session):
    supplier = create_supplier(session)
    product = create_product(session)
    service = PurchaseService(session)
    with pytest.raises(ValidationError):
        service.create_purchase(
            PurchaseData(
                supplier_id=supplier.id,
                items=[
                    PurchaseItemData(product_id=product.id, quantity=1, cost_price=1000),
                    PurchaseItemData(product_id=product.id, quantity=1, cost_price=1000),
                ],
            )
        )


# ---- Purchases (serialized / IMEI) ----
def test_serialized_purchase_registers_units(session):
    supplier = create_supplier(session)
    product = create_product(session, sku="SKU-P5-S1", product_type=ProductType.SERIALIZED)
    service = PurchaseService(session)
    units = [
        UnitData(imei1="351234567890101"),
        UnitData(imei1="351234567890102"),
    ]
    purchase = service.create_purchase(
        PurchaseData(
            supplier_id=supplier.id,
            items=[
                PurchaseItemData(product_id=product.id, quantity=2, cost_price=60000, units=units)
            ],
            payments=[PurchasePaymentData(amount=120000)],
        )
    )
    assert purchase.total == 120000
    assert InventoryService(session).stock_for_product(product) == 2
    registered = service.units.repo.available_for_product(product.id)
    assert len(registered) == 2
    assert all(u.purchase_id == purchase.id for u in registered)


def test_serialized_purchase_requires_matching_imeis(session):
    supplier = create_supplier(session)
    product = create_product(session, sku="SKU-P5-S2", product_type=ProductType.SERIALIZED)
    service = PurchaseService(session)
    with pytest.raises(ValidationError):
        service.create_purchase(
            PurchaseData(
                supplier_id=supplier.id,
                items=[
                    PurchaseItemData(
                        product_id=product.id,
                        quantity=2,
                        cost_price=60000,
                        units=[UnitData(imei1="351234567890201")],
                    )
                ],
            )
        )


def test_purchase_atomic_on_duplicate_imei(session):
    supplier = create_supplier(session)
    product = create_product(session, sku="SKU-P5-S3", product_type=ProductType.SERIALIZED)
    service = PurchaseService(session)
    first = service.create_purchase(
        PurchaseData(
            supplier_id=supplier.id,
            items=[
                PurchaseItemData(
                    product_id=product.id,
                    quantity=1,
                    cost_price=60000,
                    units=[UnitData(imei1="351234567890301")],
                )
            ],
        )
    )
    assert first is not None

    with pytest.raises(DuplicateError):
        service.create_purchase(
            PurchaseData(
                supplier_id=supplier.id,
                items=[
                    PurchaseItemData(
                        product_id=product.id,
                        quantity=1,
                        cost_price=60000,
                        units=[UnitData(imei1="351234567890301")],
                    )
                ],
            )
        )
    assert session.query(Purchase).count() == 1
    assert InventoryService(session).stock_for_product(product) == 1


# ---- Payments ----
def test_record_payment_reduces_balance(session):
    supplier = create_supplier(session)
    product = create_product(session)
    service = PurchaseService(session)
    purchase = service.create_purchase(
        PurchaseData(
            supplier_id=supplier.id,
            items=[PurchaseItemData(product_id=product.id, quantity=10, cost_price=100)],
        )
    )
    assert purchase.balance == 1000
    service.record_payment(purchase.id, 600, method=PaymentMethod.BANK_TRANSFER)
    assert purchase.paid == 600
    assert purchase.balance == 400
    assert len(purchase.payments) == 1


def test_record_payment_over_balance_rejected(session):
    supplier = create_supplier(session)
    product = create_product(session)
    service = PurchaseService(session)
    purchase = service.create_purchase(
        PurchaseData(
            supplier_id=supplier.id,
            items=[PurchaseItemData(product_id=product.id, quantity=2, cost_price=100)],
        )
    )
    with pytest.raises(BalanceExceededError):
        service.record_payment(purchase.id, 9999)


# ---- Voiding ----
def test_void_purchase_reverses_stock(session):
    supplier = create_supplier(session)
    product = create_product(session)
    service = PurchaseService(session)
    purchase = service.create_purchase(
        PurchaseData(
            supplier_id=supplier.id,
            items=[PurchaseItemData(product_id=product.id, quantity=8, cost_price=100)],
            payments=[PurchasePaymentData(amount=800)],
        )
    )
    assert InventoryService(session).stock_for_product(product) == 8

    service.void_purchase(purchase.id, reason="Wrong stock")
    assert purchase.status == PurchaseStatus.VOIDED
    assert InventoryService(session).stock_for_product(product) == 0
    assert purchase not in service.list_purchases(status=PurchaseStatus.COMPLETED)


def test_void_serialized_purchase_removes_units(session):
    supplier = create_supplier(session)
    product = create_product(session, sku="SKU-P5-S4", product_type=ProductType.SERIALIZED)
    service = PurchaseService(session)
    purchase = service.create_purchase(
        PurchaseData(
            supplier_id=supplier.id,
            items=[
                PurchaseItemData(
                    product_id=product.id,
                    quantity=1,
                    cost_price=50000,
                    units=[UnitData(imei1="351234567890401")],
                )
            ],
        )
    )
    service.void_purchase(purchase.id)
    assert InventoryService(session).stock_for_product(product) == 0
    assert session.query(ProductUnit).filter_by(purchase_id=purchase.id).count() == 0


# ---- Supplier balances ----
def test_supplier_balances_aggregate(session):
    supplier = create_supplier(session)
    product = create_product(session)
    service = PurchaseService(session)
    service.create_purchase(
        PurchaseData(
            supplier_id=supplier.id,
            items=[PurchaseItemData(product_id=product.id, quantity=5, cost_price=100)],
        )
    )
    service.create_purchase(
        PurchaseData(
            supplier_id=supplier.id,
            items=[PurchaseItemData(product_id=product.id, quantity=3, cost_price=100)],
            payments=[PurchasePaymentData(amount=200)],
        )
    )
    balances = SupplierService(session).outstanding()
    assert balances[supplier.id] == pytest.approx(600)
    assert SupplierService(session).total_purchases(supplier.id) == pytest.approx(800)
