"""Phase 6 tests: atomic POS sales, serialized units, split/credit payments, voids."""

from __future__ import annotations

import pytest

from app.core.exceptions import (
    BalanceExceededError,
    BusinessRuleError,
    InsufficientStockError,
    ValidationError,
)
from app.models.enums import (
    MovementType,
    PaymentMethod,
    ProductType,
    SaleStatus,
    UnitStatus,
)
from app.models.inventory import InventoryMovement
from app.models.product_unit import ProductUnit
from app.models.sale import Sale
from app.models.sale_item import SaleItem
from app.services.customer_service import CustomerData, CustomerService
from app.services.inventory_service import InventoryService
from app.services.product_service import ProductData, ProductService
from app.services.purchase_service import (
    PurchaseData,
    PurchaseItemData,
    PurchaseService,
)
from app.services.sale_service import (
    CartItemData,
    SaleData,
    SalePaymentData,
    SaleService,
)
from app.services.settings_service import SettingsService
from app.services.unit_service import UnitData


def make_customer(code="CUS-1", name="Bilal", **overrides) -> CustomerData:
    values = dict(customer_code=code, name=name, phone="03330001111", credit_limit=0)
    values.update(overrides)
    return CustomerData(**values)


def create_customer(session, code="CUS-1", **overrides) -> object:
    return CustomerService(session).create(make_customer(code=code, **overrides))


def make_product(sku="SKU-P6-1", **overrides) -> ProductData:
    values = dict(
        sku=sku,
        name="Test Phone",
        product_type=ProductType.NON_SERIALIZED,
        selling_price=15000,
        cost_price=12000,
    )
    values.update(overrides)
    return ProductData(**values)


def create_product(session, sku="SKU-P6-1", product_type=ProductType.NON_SERIALIZED, **overrides) -> object:
    overrides.setdefault("product_type", product_type)
    return ProductService(session).create(make_product(sku=sku, **overrides))


def stock_up(session, product_id: int, quantity: int) -> None:
    PurchaseService(session).create_purchase(
        PurchaseData(
            supplier_id=None,
            items=[PurchaseItemData(product_id=product_id, quantity=quantity, cost_price=1000)],
        )
    )


def stock_up_serialized(session, product_id: int, imeis: list[str]) -> None:
    PurchaseService(session).create_purchase(
        PurchaseData(
            supplier_id=None,
            items=[
                PurchaseItemData(
                    product_id=product_id,
                    quantity=len(imeis),
                    cost_price=1000,
                    units=[UnitData(imei1=i) for i in imeis],
                )
            ],
        )
    )


# ---- Cash sale (non-serialized) ----
def test_cash_sale_deducts_stock_and_logs_movement(session):
    product = create_product(session)
    stock_up(session, product.id, 5)
    service = SaleService(session)

    sale = service.create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=2)],
            payments=[SalePaymentData(amount=30000)],
        )
    )
    assert sale.invoice_number.startswith("INV-")
    assert sale.subtotal == 30000
    assert sale.total == 30000
    assert sale.paid == 30000
    assert sale.balance == 0
    assert InventoryService(session).stock_for_product(product) == 3
    assert sale.status == SaleStatus.COMPLETED

    movement = service.inventory.list_movements(product_id=product.id)[0]
    assert movement.movement_type == MovementType.SALE
    assert movement.quantity == -2
    assert movement.reference == sale.invoice_number


# ---- Cash sale with change (overpayment returned to customer) ----
def test_cash_sale_records_change(session):
    product = create_product(session)
    stock_up(session, product.id, 5)
    service = SaleService(session)

    sale = service.create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=2)],
            payments=[SalePaymentData(amount=30000)],
            change=10,
        )
    )
    assert sale.paid == 30000
    assert round(float(sale.change), 2) == 10
    assert sale.balance == 0


def test_invoice_numbers_are_unique_and_incrementing(session):
    product = create_product(session)
    stock_up(session, product.id, 5)
    service = SaleService(session)
    first = service.create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1)],
            payments=[SalePaymentData(amount=15000)],
        )
    )
    second = service.create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1)],
            payments=[SalePaymentData(amount=15000)],
        )
    )
    assert first.invoice_number != second.invoice_number
    assert int(first.invoice_number.split("-")[1]) < int(second.invoice_number.split("-")[1])


# ---- Payments ----
def test_split_payment_sums_to_total(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    service = SaleService(session)
    sale = service.create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1)],
            payments=[
                SalePaymentData(amount=8000, method=PaymentMethod.CASH),
                SalePaymentData(amount=7000, method=PaymentMethod.CARD),
            ],
        )
    )
    assert sale.paid == 15000
    assert sale.balance == 0
    assert len(sale.payments) == 2


def test_over_payment_rejected(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    service = SaleService(session)
    with pytest.raises(ValidationError):
        service.create_sale(
            SaleData(
                items=[CartItemData(product_id=product.id, quantity=1)],
                payments=[SalePaymentData(amount=99999)],
            )
        )


def test_partial_payment_requires_customer(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    service = SaleService(session)
    with pytest.raises(ValidationError):
        service.create_sale(
            SaleData(
                items=[CartItemData(product_id=product.id, quantity=1)],
                payments=[SalePaymentData(amount=5000)],
            )
        )


def test_partial_payment_creates_balance_for_customer(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    customer = create_customer(session)
    service = SaleService(session)
    sale = service.create_sale(
        SaleData(
            customer_id=customer.id,
            items=[CartItemData(product_id=product.id, quantity=1)],
            payments=[SalePaymentData(amount=5000)],
        )
    )
    assert sale.paid == 5000
    assert sale.balance == 10000
    assert CustomerService(session).outstanding(customer.id) == 10000


def test_credit_sale_no_payment_requires_customer(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    service = SaleService(session)
    with pytest.raises(ValidationError):
        service.create_sale(SaleData(items=[CartItemData(product_id=product.id, quantity=1)]))


def test_credit_sale_full_balance(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    customer = create_customer(session)
    service = SaleService(session)
    sale = service.create_sale(
        SaleData(customer_id=customer.id, items=[CartItemData(product_id=product.id, quantity=1)])
    )
    assert sale.paid == 0
    assert sale.balance == 15000
    assert CustomerService(session).outstanding(customer.id) == 15000


def test_credit_limit_enforced(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    customer = create_customer(session, credit_limit=10000)
    service = SaleService(session)
    with pytest.raises(BalanceExceededError):
        service.create_sale(
            SaleData(customer_id=customer.id, items=[CartItemData(product_id=product.id, quantity=1)])
        )


# ---- Stock validation ----
def test_insufficient_stock_rejected_atomically(session):
    product = create_product(session)
    stock_up(session, product.id, 1)
    service = SaleService(session)
    with pytest.raises(InsufficientStockError):
        service.create_sale(
            SaleData(items=[CartItemData(product_id=product.id, quantity=2)])
        )
    # The SAVEPOINT rolled back the sale; the earlier stock-up is untouched.
    assert InventoryService(session).stock_for_product(product) == 1
    assert service.list_sales() == []


def test_empty_cart_rejected(session):
    service = SaleService(session)
    with pytest.raises(ValidationError):
        service.create_sale(SaleData(items=[]))


def test_negative_discount_rejected(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    service = SaleService(session)
    with pytest.raises(ValidationError):
        service.create_sale(
            SaleData(
                items=[CartItemData(product_id=product.id, quantity=1)],
                discount=-5,
            )
        )


def test_discount_cannot_exceed_subtotal(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    service = SaleService(session)
    with pytest.raises(ValidationError):
        service.create_sale(
            SaleData(
                items=[CartItemData(product_id=product.id, quantity=1)],
                discount=99999,
            )
        )


def test_discount_applied_to_total(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    service = SaleService(session)
    sale = service.create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1)],
            discount=1000,
            payments=[SalePaymentData(amount=14000)],
        )
    )
    assert sale.subtotal == 15000
    assert sale.discount == 1000
    assert sale.total == 14000


def test_tax_computed_when_enabled(session):
    SettingsService(session).set("tax_enabled", "1", category="pos")
    SettingsService(session).set("tax_rate", "10", category="pos")
    session.flush()
    product = create_product(session, sku="SKU-P6-TAX")
    stock_up(session, product.id, 2)
    service = SaleService(session)
    sale = service.create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1)],
            payments=[SalePaymentData(amount=16500)],
        )
    )
    assert sale.tax == 1500
    assert sale.total == 16500


# ---- Serialized sales ----
def test_sale_rolls_back_stock_on_payment_failure(session):
    """A failure during the payment phase must undo already-applied stock."""
    product = create_product(session)
    stock_up(session, product.id, 3)
    customer = create_customer(session)
    service = SaleService(session)
    with pytest.raises(ValidationError):
        service.create_sale(
            SaleData(
                customer_id=customer.id,
                items=[CartItemData(product_id=product.id, quantity=2)],
                payments=[SalePaymentData(amount=0)],  # rejected in apply phase
            )
        )
    assert InventoryService(session).stock_for_product(product) == 3
    assert service.list_sales() == []


def test_serialized_sale_marks_units_sold(session):
    product = create_product(session, sku="SKU-P6-S1", product_type=ProductType.SERIALIZED)
    stock_up_serialized(session, product.id, ["351234567890101", "351234567890102"])
    service = SaleService(session)

    sale = service.create_sale(
        SaleData(
            items=[
                CartItemData(
                    product_id=product.id,
                    quantity=1,
                    unit_ids=[service.inventory.unit_repo.available_for_product(product.id)[0].id],
                )
            ],
            payments=[SalePaymentData(amount=15000)],
        )
    )
    assert InventoryService(session).stock_for_product(product) == 1
    unit = service.inventory.unit_repo.available_for_product(product.id)
    assert len(unit) == 1
    sold_units = session.query(ProductUnit).filter(
        ProductUnit.status == UnitStatus.SOLD, ProductUnit.sale_id == sale.id
    ).all()
    assert len(sold_units) == 1
    assert sold_units[0].selling_price == 15000


def test_serialized_sale_records_imei_on_item(session):
    product = create_product(session, sku="SKU-P6-S2", product_type=ProductType.SERIALIZED)
    stock_up_serialized(session, product.id, ["351234567890201"])
    service = SaleService(session)
    unit_id = service.inventory.unit_repo.available_for_product(product.id)[0].id
    sale = service.create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1, unit_ids=[unit_id])],
            payments=[SalePaymentData(amount=15000)],
        )
    )
    item = sale.items[0]
    assert item.product_unit_id == unit_id
    assert item.unit.imei1 == "351234567890201"


def test_serialized_sale_rejects_unavailable_unit_atomically(session):
    product = create_product(session, sku="SKU-P6-S3", product_type=ProductType.SERIALIZED)
    stock_up_serialized(session, product.id, ["351234567890301"])
    service = SaleService(session)
    with pytest.raises(ValidationError):
        service.create_sale(
            SaleData(
                items=[
                    CartItemData(product_id=product.id, quantity=1, unit_ids=[999999]),
                ]
            )
        )
    assert service.list_sales() == []
    assert InventoryService(session).stock_for_product(product) == 1


def test_serialized_sale_requires_matching_unit_count(session):
    product = create_product(session, sku="SKU-P6-S4", product_type=ProductType.SERIALIZED)
    stock_up_serialized(session, product.id, ["351234567890401", "351234567890402"])
    service = SaleService(session)
    unit_id = service.inventory.unit_repo.available_for_product(product.id)[0].id
    with pytest.raises(ValidationError):
        service.create_sale(
            SaleData(
                items=[
                    CartItemData(product_id=product.id, quantity=2, unit_ids=[unit_id]),
                ]
            )
        )


def test_mixed_cart_atomic_failure_rolls_back_everything(session):
    """A sale with a good line and a bad line must not partially commit."""
    phone = create_product(session, sku="SKU-P6-M1", product_type=ProductType.SERIALIZED)
    stock_up_serialized(session, phone.id, ["351234567890501"])
    charger = create_product(session, sku="SKU-P6-M2")
    stock_up(session, charger.id, 3)

    service = SaleService(session)
    unit_id = service.inventory.unit_repo.available_for_product(phone.id)[0].id
    # Sold-out unit triggers the failure while the charger line is valid.
    with pytest.raises(ValidationError):
        service.create_sale(
            SaleData(
                items=[
                    CartItemData(product_id=charger.id, quantity=1),
                    CartItemData(product_id=phone.id, quantity=1, unit_ids=[999999]),
                ]
            )
        )
    assert service.list_sales() == []
    assert InventoryService(session).stock_for_product(charger) == 3
    assert InventoryService(session).stock_for_product(phone) == 1


# ---- Void ----
def test_void_sale_restores_non_serialized_stock(session):
    product = create_product(session)
    stock_up(session, product.id, 5)
    service = SaleService(session)
    sale = service.create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=2)],
            payments=[SalePaymentData(amount=30000)],
        )
    )
    assert InventoryService(session).stock_for_product(product) == 3

    service.void_sale(sale.id, reason="Test void")
    session.flush()
    assert sale.status == SaleStatus.VOIDED
    assert InventoryService(session).stock_for_product(product) == 5

    movement = service.inventory.list_movements(product_id=product.id)[0]
    assert movement.movement_type == MovementType.ADJUSTMENT
    assert movement.quantity == 2


def test_void_serialized_sale_returns_units_to_stock(session):
    product = create_product(session, sku="SKU-P6-V1", product_type=ProductType.SERIALIZED)
    stock_up_serialized(session, product.id, ["351234567890601"])
    service = SaleService(session)
    unit_id = service.inventory.unit_repo.available_for_product(product.id)[0].id
    sale = service.create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1, unit_ids=[unit_id])],
            payments=[SalePaymentData(amount=15000)],
        )
    )
    service.void_sale(sale.id, reason="Void serialized")
    session.flush()
    unit = session.get(ProductUnit, unit_id)
    assert unit.status == UnitStatus.IN_STOCK
    assert unit.sale_id is None
    assert InventoryService(session).stock_for_product(product) == 1


def test_cannot_void_twice(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    service = SaleService(session)
    sale = service.create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1)],
            payments=[SalePaymentData(amount=15000)],
        )
    )
    service.void_sale(sale.id)
    with pytest.raises(BusinessRuleError):
        service.void_sale(sale.id)


def test_void_sale_with_returns_blocked(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    service = SaleService(session)
    sale = service.create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1)],
            payments=[SalePaymentData(amount=15000)],
        )
    )
    # Simulate an existing return record blocking the void.
    from datetime import datetime

    from app.models.enums import ReturnType
    from app.models.returns import Return
    session.add(
        Return(
            return_number=f"RET-{sale.id}",
            sale_id=sale.id,
            return_date=datetime.now(),
            return_type=ReturnType.FULL,
            notes="simulated",
        )
    )
    session.flush()
    with pytest.raises(BusinessRuleError):
        service.void_sale(sale.id)


# ---- History listing ----
def test_list_sales_filtering(session):
    product = create_product(session)
    stock_up(session, product.id, 10)
    customer = create_customer(session)
    service = SaleService(session)
    service.create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1)],
            payments=[SalePaymentData(amount=15000)],
        )
    )
    service.create_sale(
        SaleData(
            customer_id=customer.id,
            items=[CartItemData(product_id=product.id, quantity=1)],
        )
    )
    assert len(service.list_sales()) == 2
    assert len(service.list_sales(customer_id=customer.id)) == 1
    assert len(service.list_sales(search=customer.name)) == 1


def test_sale_item_records_cost_and_selling_price(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    service = SaleService(session)
    sale = service.create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1, selling_price=16000)],
            payments=[SalePaymentData(amount=16000)],
        )
    )
    item = sale.items[0]
    assert float(item.cost_price) == 12000
    assert float(item.selling_price) == 16000
    assert float(item.line_total) == 16000
