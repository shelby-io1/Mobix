"""Regression tests for ReturnService repair (Task 01).

Covers:
1. Valid full return.
2. Valid partial return.
3. Duplicate return lines.
4. Excessive return quantity.
5. Repeated partial returns.
6. Refund plus credit exceeding refundable amount.
7. Invalid deduction percentage.
8. Negative deduction (and deduction exceeding returned value).
9. Duplicate IMEI.
10. Invalid IMEI.
11. Discounted products (line-level and sale-level).
12. Taxed products (including combined discount + tax and 3-way split).
13. Credit sales (unpaid and partially paid).
14. Failed transaction rollback across return, inventory, IMEI, refund, and customer updates.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytest

from app.core.exceptions import ValidationError
from app.models.enums import (
    MovementType,
    PaymentMethod,
    ProductType,
    RefundType,
    ReturnType,
    SaleStatus,
    UnitStatus,
    WarrantyStatus,
)
from app.models.inventory import InventoryMovement
from app.models.payment import Payment
from app.models.product_unit import ProductUnit
from app.models.returns import Return, ReturnItem
from app.models.sale import Sale
from app.models.warranty import Warranty
from app.services.audit_service import AuditService
from app.services.cash_register_service import CashRegisterService
from app.services.customer_service import CustomerData, CustomerService
from app.services.inventory_service import InventoryService
from app.services.product_service import ProductData, ProductService
from app.services.purchase_service import (
    PurchaseData,
    PurchaseItemData,
    PurchaseService,
)
from app.services.report_service import ReportService
from app.services.return_service import (
    ReturnData,
    ReturnItemData,
    ReturnService,
)
from app.services.sale_service import (
    CartItemData,
    SaleData,
    SalePaymentData,
    SaleService,
)
from app.services.settings_service import SettingsService
from app.services.unit_service import UnitData


# ---- Helpers ----
def _customer(session, code="RET-C1", name="Test Customer"):
    return CustomerService(session).create(
        CustomerData(customer_code=code, name=name, phone="03001112222", credit_limit=0)
    )


def _product(
    session,
    sku="RET-P1",
    product_type=ProductType.NON_SERIALIZED,
    price=10000.0,
    cost=7000.0,
):
    return ProductService(session).create(
        ProductData(
            sku=sku,
            name=f"Product {sku}",
            product_type=product_type,
            selling_price=price,
            cost_price=cost,
        )
    )


def _stock(session, product_id: int, qty: int, cost: float = 7000.0):
    PurchaseService(session).create_purchase(
        PurchaseData(
            supplier_id=None,
            items=[PurchaseItemData(product_id=product_id, quantity=qty, cost_price=cost)],
        )
    )


def _stock_serialized(session, product_id: int, imeis: list[str], cost: float = 7000.0):
    PurchaseService(session).create_purchase(
        PurchaseData(
            supplier_id=None,
            items=[
                PurchaseItemData(
                    product_id=product_id,
                    quantity=len(imeis),
                    cost_price=cost,
                    units=[UnitData(imei1=i) for i in imeis],
                )
            ],
        )
    )


# ---- 1. Valid full return ----
def test_valid_full_return(session):
    product = _product(session, "RET-FULL-1", price=10000)
    _stock(session, product.id, 5)
    sale = SaleService(session).create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=2, selling_price=10000)],
            payments=[SalePaymentData(amount=20000)],
        )
    )

    ret = ReturnService(session).create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=2)],
            refund_type=RefundType.CASH,
            refund_amount=20000,
        )
    )
    session.flush()

    assert ReturnType(ret.return_type) == ReturnType.FULL
    assert SaleStatus(sale.status) == SaleStatus.RETURNED_FULL
    assert float(ret.refund_amount) == pytest.approx(20000)
    assert float(sale.subtotal) == pytest.approx(0)
    assert float(sale.total) == pytest.approx(0)
    assert float(sale.paid) == pytest.approx(0)
    assert float(sale.balance) == pytest.approx(0)
    assert InventoryService(session).stock_for_product(product) == 5


# ---- 2. Valid partial return ----
def test_valid_partial_return(session):
    product = _product(session, "RET-PART-1", price=10000)
    _stock(session, product.id, 6)
    sale = SaleService(session).create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=4, selling_price=10000)],
            payments=[SalePaymentData(amount=40000)],
        )
    )

    ret = ReturnService(session).create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=10000,
        )
    )
    session.flush()

    assert ReturnType(ret.return_type) == ReturnType.PARTIAL
    assert SaleStatus(sale.status) == SaleStatus.RETURNED_PARTIAL
    assert float(sale.subtotal) == pytest.approx(30000)
    assert float(sale.total) == pytest.approx(30000)
    assert float(sale.paid) == pytest.approx(30000)
    assert float(sale.balance) == pytest.approx(0)
    assert InventoryService(session).stock_for_product(product) == 3


# ---- 3. Duplicate return lines ----
def test_duplicate_return_lines_exceeding_available_rejected(session):
    product = _product(session, "RET-DUP-1", price=5000)
    _stock(session, product.id, 5)
    sale = SaleService(session).create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=2, selling_price=5000)],
            payments=[SalePaymentData(amount=10000)],
        )
    )
    sale_item_id = sale.items[0].id

    # Each line is <= 2, but combined quantity is 3 > 2.
    with pytest.raises(ValidationError):
        ReturnService(session).create_return(
            ReturnData(
                sale_id=sale.id,
                items=[
                    ReturnItemData(sale_item_id=sale_item_id, quantity=2),
                    ReturnItemData(sale_item_id=sale_item_id, quantity=1),
                ],
                refund_type=RefundType.CASH,
                refund_amount=10000,
            )
        )

    assert InventoryService(session).stock_for_product(product) == 3
    assert session.query(Return).count() == 0


def test_duplicate_return_lines_within_available_aggregated(session):
    product = _product(session, "RET-DUP-2", price=5000)
    _stock(session, product.id, 5)
    sale = SaleService(session).create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=3, selling_price=5000)],
            payments=[SalePaymentData(amount=15000)],
        )
    )
    sale_item_id = sale.items[0].id

    ret = ReturnService(session).create_return(
        ReturnData(
            sale_id=sale.id,
            items=[
                ReturnItemData(sale_item_id=sale_item_id, quantity=1),
                ReturnItemData(sale_item_id=sale_item_id, quantity=2),
            ],
            refund_type=RefundType.CASH,
            refund_amount=15000,
        )
    )
    session.flush()

    assert ReturnType(ret.return_type) == ReturnType.FULL
    assert sum(ri.quantity for ri in ret.items) == 3
    assert InventoryService(session).stock_for_product(product) == 5


# ---- 4. Excessive return quantity ----
def test_excessive_and_nonpositive_return_quantity_rejected(session):
    product = _product(session, "RET-EXC-1", price=8000)
    _stock(session, product.id, 5)
    sale = SaleService(session).create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=2, selling_price=8000)],
            payments=[SalePaymentData(amount=16000)],
        )
    )
    sale_item_id = sale.items[0].id

    for bad_qty in (3, 0, -1):
        with pytest.raises(ValidationError):
            ReturnService(session).create_return(
                ReturnData(
                    sale_id=sale.id,
                    items=[ReturnItemData(sale_item_id=sale_item_id, quantity=bad_qty)],
                    refund_type=RefundType.CASH,
                    refund_amount=0,
                )
            )


# ---- 5. Repeated partial returns ----
def test_repeated_partial_returns_and_prior_credit_accounting(session):
    product = _product(session, "RET-REP-1", price=10000)
    _stock(session, product.id, 5)
    customer = _customer(session, "RET-REP-C1")
    sale = SaleService(session).create_sale(
        SaleData(
            customer_id=customer.id,
            items=[CartItemData(product_id=product.id, quantity=3, selling_price=10000)],
            payments=[SalePaymentData(amount=30000)],
        )
    )
    sale_item_id = sale.items[0].id
    svc = ReturnService(session)

    # Return 1: 1 unit for store credit (10000)
    r1 = svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
            refund_type=RefundType.STORE_CREDIT,
            store_credit=10000,
        )
    )
    session.flush()
    assert ReturnType(r1.return_type) == ReturnType.PARTIAL
    assert CustomerService(session).store_credit_balance(customer.id) == pytest.approx(10000)

    # Return 2: 1 unit for cash refund (10000)
    r2 = svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=10000,
        )
    )
    session.flush()
    assert ReturnType(r2.return_type) == ReturnType.PARTIAL
    assert float(sale.total) == pytest.approx(10000)
    assert float(sale.paid) == pytest.approx(20000)
    assert float(sale.balance) == pytest.approx(0)

    # Return 3: remaining 1 unit; available_paid = 20000 - 10000 prior credit = 10000.
    # Attempting cash 10001 fails, cash 10000 succeeds.
    with pytest.raises(ValidationError):
        svc.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
                refund_type=RefundType.CASH,
                refund_amount=10001,
            )
        )

    r3 = svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=10000,
        )
    )
    session.flush()
    assert ReturnType(r3.return_type) == ReturnType.FULL
    assert SaleStatus(sale.status) == SaleStatus.RETURNED_FULL
    assert float(sale.total) == pytest.approx(0)
    assert float(sale.balance) == pytest.approx(0)
    assert InventoryService(session).stock_for_product(product) == 5

    # Further return must fail
    with pytest.raises(ValidationError):
        svc.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
            )
        )


# ---- 6. Refund plus credit exceeding refundable amount ----
def test_combined_refund_and_credit_exceeding_net_refundable_rejected(session):
    product = _product(session, "RET-COMB-1", price=10000)
    _stock(session, product.id, 3)
    customer = _customer(session, "RET-COMB-C1")
    sale = SaleService(session).create_sale(
        SaleData(
            customer_id=customer.id,
            items=[CartItemData(product_id=product.id, quantity=1, selling_price=10000)],
            payments=[SalePaymentData(amount=10000)],
        )
    )
    sale_item_id = sale.items[0].id
    svc = ReturnService(session)

    # Combined 7000 + 4000 = 11000 > 10000 -> rejected
    with pytest.raises(ValidationError):
        svc.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
                refund_type=RefundType.CASH,
                refund_amount=7000,
                store_credit=4000,
            )
        )

    # With 10% deduction, net refundable is 9000; 5000 + 4500 = 9500 > 9000 -> rejected
    with pytest.raises(ValidationError):
        svc.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
                refund_type=RefundType.CASH,
                refund_amount=5000,
                store_credit=4500,
                refund_deduction_pct=10,
            )
        )

    # Valid split within net refundable (9000): 5000 cash + 4000 store credit
    ret = svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=5000,
            store_credit=4000,
            refund_deduction_pct=10,
        )
    )
    session.flush()
    assert float(ret.refund_amount) == pytest.approx(5000)
    assert float(ret.store_credit) == pytest.approx(4000)
    assert float(ret.warranty_deduction) == pytest.approx(1000)
    assert CustomerService(session).store_credit_balance(customer.id) == pytest.approx(4000)
    assert float(sale.total) == pytest.approx(0)
    assert float(sale.paid) == pytest.approx(5000)
    assert float(sale.balance) == pytest.approx(0)


# ---- 7. Invalid deduction percentage ----
def test_invalid_deduction_percentage_rejected(session):
    product = _product(session, "RET-DED-1", price=10000)
    _stock(session, product.id, 3)
    sale = SaleService(session).create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1, selling_price=10000)],
            payments=[SalePaymentData(amount=10000)],
        )
    )
    sale_item_id = sale.items[0].id
    svc = ReturnService(session)

    for bad_pct in (-1, -0.01, 100.01, 150):
        with pytest.raises(ValidationError):
            svc.create_return(
                ReturnData(
                    sale_id=sale.id,
                    items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
                    refund_type=RefundType.CASH,
                    refund_amount=0,
                    refund_deduction_pct=bad_pct,
                )
            )

    # Also validate configured deduction setting when warranty is expired
    session.add(
        Warranty(
            product_id=product.id,
            sale_id=sale.id,
            warranty_start=date.today() - timedelta(days=400),
            warranty_end=date.today() - timedelta(days=30),
            status=WarrantyStatus.EXPIRED,
        )
    )
    session.flush()
    SettingsService(session).set("return_deduction_pct", "120")
    with pytest.raises(ValidationError):
        svc.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
                refund_type=RefundType.CASH,
                refund_amount=0,
            )
        )


# ---- 8. Negative deduction and excessive deduction ----
def test_negative_and_excessive_deduction_amount_rejected(session):
    product = _product(session, "RET-DED-2", price=10000)
    _stock(session, product.id, 3)
    sale = SaleService(session).create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1, selling_price=10000)],
            payments=[SalePaymentData(amount=10000)],
        )
    )
    sale_item_id = sale.items[0].id
    svc = ReturnService(session)

    # Negative deduction amount
    with pytest.raises(ValidationError):
        svc.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
                refund_type=RefundType.CASH,
                refund_amount=10000,
                deduction_amount=-50,
            )
        )

    # Deduction exceeding returned value
    with pytest.raises(ValidationError):
        svc.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
                refund_type=RefundType.CASH,
                refund_amount=0,
                deduction_amount=10001,
            )
        )

    # Valid deduction amount (2500 -> net refundable 7500)
    ret = svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=7500,
            deduction_amount=2500,
        )
    )
    session.flush()
    assert float(ret.warranty_deduction) == pytest.approx(2500)
    assert float(ret.refund_amount) == pytest.approx(7500)


# ---- 9. Duplicate IMEI ----
def test_duplicate_imei_in_same_return_rejected(session):
    product = _product(
        session, "RET-IMEI-1", product_type=ProductType.SERIALIZED, price=15000
    )
    _stock_serialized(session, product.id, ["359990000000001", "359990000000002"])
    units = InventoryService(session).unit_repo.available_for_product(product.id)
    sale = SaleService(session).create_sale(
        SaleData(
            items=[
                CartItemData(
                    product_id=product.id,
                    quantity=1,
                    unit_ids=[units[0].id],
                    selling_price=15000,
                ),
                CartItemData(
                    product_id=product.id,
                    quantity=1,
                    unit_ids=[units[1].id],
                    selling_price=15000,
                ),
            ],
            payments=[SalePaymentData(amount=30000)],
        )
    )

    with pytest.raises(ValidationError):
        ReturnService(session).create_return(
            ReturnData(
                sale_id=sale.id,
                items=[
                    ReturnItemData(
                        sale_item_id=sale.items[0].id,
                        quantity=1,
                        product_unit_id=units[0].id,
                    ),
                    ReturnItemData(
                        sale_item_id=sale.items[0].id,
                        quantity=1,
                        product_unit_id=units[0].id,
                    ),
                ],
                refund_type=RefundType.CASH,
                refund_amount=30000,
            )
        )

    assert UnitStatus(units[0].status) == UnitStatus.SOLD
    assert session.query(Return).count() == 0


# ---- 10. Invalid IMEI ----
def test_invalid_imei_rejected(session):
    product = _product(
        session, "RET-IMEI-2", product_type=ProductType.SERIALIZED, price=15000
    )
    _stock_serialized(
        session,
        product.id,
        ["359990000000011", "359990000000012", "359990000000013"],
    )
    units = InventoryService(session).unit_repo.available_for_product(product.id)
    sale = SaleService(session).create_sale(
        SaleData(
            items=[
                CartItemData(
                    product_id=product.id,
                    quantity=1,
                    unit_ids=[units[0].id],
                    selling_price=15000,
                ),
                CartItemData(
                    product_id=product.id,
                    quantity=1,
                    unit_ids=[units[1].id],
                    selling_price=15000,
                ),
            ],
            payments=[SalePaymentData(amount=30000)],
        )
    )
    svc = ReturnService(session)

    # Non-existent unit ID
    with pytest.raises(ValidationError):
        svc.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[
                    ReturnItemData(
                        sale_item_id=sale.items[0].id,
                        quantity=1,
                        product_unit_id=999999,
                    )
                ],
                refund_type=RefundType.CASH,
                refund_amount=15000,
            )
        )

    # Unsold unit from same product
    with pytest.raises(ValidationError):
        svc.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[
                    ReturnItemData(
                        sale_item_id=sale.items[0].id,
                        quantity=1,
                        product_unit_id=units[2].id,
                    )
                ],
                refund_type=RefundType.CASH,
                refund_amount=15000,
            )
        )

    # Unit sold on same sale, but belonging to a different SaleItem
    with pytest.raises(ValidationError):
        svc.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[
                    ReturnItemData(
                        sale_item_id=sale.items[0].id,
                        quantity=1,
                        product_unit_id=units[1].id,
                    )
                ],
                refund_type=RefundType.CASH,
                refund_amount=15000,
            )
        )


# ---- 11. Discounted products ----
def test_discounted_products_line_and_header_reconciliation(session):
    product = _product(session, "RET-DISC-1", price=10000)
    _stock(session, product.id, 10)

    # Sale with line discount (1000) AND header discount (1000):
    # 2 items @ 10000 = 20000; line_discount = 1000 -> subtotal = 19000;
    # header discount = 1000 -> total = 18000 (9000 net per unit).
    sale = SaleService(session).create_sale(
        SaleData(
            discount=1000,
            items=[
                CartItemData(
                    product_id=product.id,
                    quantity=2,
                    selling_price=10000,
                    discount=1000,
                )
            ],
            payments=[SalePaymentData(amount=18000)],
        )
    )
    svc = ReturnService(session)
    sale_item_id = sale.items[0].id

    # Refunding undiscounted/gross 9500 for 1 unit must be rejected (max is 9000)
    with pytest.raises(ValidationError):
        svc.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
                refund_type=RefundType.CASH,
                refund_amount=9500,
            )
        )

    # Partial return of 1 unit -> net refundable 9000
    r1 = svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=9000,
        )
    )
    session.flush()
    assert float(r1.refund_amount) == pytest.approx(9000)
    assert float(sale.total) == pytest.approx(9000)
    assert float(sale.paid) == pytest.approx(9000)
    assert float(sale.balance) == pytest.approx(0)
    assert float(sale.discount) == pytest.approx(1000)  # original header discount preserved

    # Report net revenue should equal 9000 (not double-counted)
    report_partial = ReportService(session).sales_report()
    assert report_partial["net_revenue"] == pytest.approx(9000)

    # Second return of remaining 1 unit -> net refundable 9000
    r2 = svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=9000,
        )
    )
    session.flush()
    assert ReturnType(r2.return_type) == ReturnType.FULL
    assert float(sale.subtotal) == pytest.approx(0)
    assert float(sale.total) == pytest.approx(0)
    assert float(sale.paid) == pytest.approx(0)
    assert float(sale.balance) == pytest.approx(0)

    report_full = ReportService(session).sales_report()
    assert report_full["net_revenue"] == pytest.approx(0)


# ---- 12. Taxed products ----
def test_taxed_products_partial_and_full_reconciliation(session):
    SettingsService(session).set("tax_enabled", "true")
    SettingsService(session).set("tax_rate", "10")

    product = _product(session, "RET-TAX-1", price=35.00, cost=20.00)
    _stock(session, product.id, 10, cost=20.00)

    # 3 items @ 35 = 105.00; discount = 5.00; taxable = 100.00; tax (10%) = 10.00; total = 110.00
    sale = SaleService(session).create_sale(
        SaleData(
            discount=5.00,
            items=[CartItemData(product_id=product.id, quantity=3, selling_price=35.00)],
            payments=[SalePaymentData(amount=110.00)],
        )
    )
    assert float(sale.tax) == pytest.approx(10.00)
    assert float(sale.total) == pytest.approx(110.00)

    svc = ReturnService(session)
    sale_item_id = sale.items[0].id

    # Return 1 of 3: 36.66
    r1 = svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=36.66,
        )
    )
    session.flush()
    assert float(sale.tax) == pytest.approx(6.67)
    assert float(sale.total) == pytest.approx(73.34)

    # Return 2 of 3: 36.67
    r2 = svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=36.67,
        )
    )
    session.flush()
    assert float(sale.tax) == pytest.approx(3.33)
    assert float(sale.total) == pytest.approx(36.67)

    # Return 3 of 3: exact remainder 36.67 (sum = 110.00)
    r3 = svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=36.67,
        )
    )
    session.flush()
    assert ReturnType(r3.return_type) == ReturnType.FULL
    assert float(sale.subtotal) == pytest.approx(0)
    assert float(sale.tax) == pytest.approx(0)
    assert float(sale.total) == pytest.approx(0)
    assert float(sale.paid) == pytest.approx(0)
    assert float(sale.balance) == pytest.approx(0)
    assert float(r1.refund_amount) + float(r2.refund_amount) + float(r3.refund_amount) == pytest.approx(110.00)


# ---- 13. Credit sales ----
def test_credit_sale_partial_and_full_returns(session):
    product = _product(session, "RET-CRED-1", price=10000)
    _stock(session, product.id, 5)
    customer = _customer(session, "RET-CRED-C1")

    # 2 items @ 10000 = 20000; paid 4000; balance 16000
    sale = SaleService(session).create_sale(
        SaleData(
            customer_id=customer.id,
            items=[CartItemData(product_id=product.id, quantity=2, selling_price=10000)],
            payments=[SalePaymentData(amount=4000)],
        )
    )
    svc = ReturnService(session)
    sale_item_id = sale.items[0].id

    # Combined cash + store credit exceeding paid (4000) must fail
    with pytest.raises(ValidationError):
        svc.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
                refund_type=RefundType.CASH,
                refund_amount=2500,
                store_credit=2000,
            )
        )

    # Partial return of 1 item with 0 refund -> reduces balance from 16000 to 6000
    svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=0,
        )
    )
    session.flush()
    assert float(sale.total) == pytest.approx(10000)
    assert float(sale.paid) == pytest.approx(4000)
    assert float(sale.balance) == pytest.approx(6000)
    assert CustomerService(session).outstanding(customer.id) == pytest.approx(6000)

    # Second return of remaining item with 4000 cash refund -> fully settled
    svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=4000,
        )
    )
    session.flush()
    assert SaleStatus(sale.status) == SaleStatus.RETURNED_FULL
    assert float(sale.total) == pytest.approx(0)
    assert float(sale.paid) == pytest.approx(0)
    assert float(sale.balance) == pytest.approx(0)
    assert CustomerService(session).outstanding(customer.id) == pytest.approx(0)


def test_unpaid_credit_sale_rejects_store_credit_but_clears_balance(session):
    product = _product(session, "RET-CRED-2", price=10000)
    _stock(session, product.id, 3)
    customer = _customer(session, "RET-CRED-C2")

    sale = SaleService(session).create_sale(
        SaleData(
            customer_id=customer.id,
            items=[CartItemData(product_id=product.id, quantity=1, selling_price=10000)],
        )
    )
    svc = ReturnService(session)

    # Cannot issue store credit on an unpaid sale
    with pytest.raises(ValidationError):
        svc.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
                refund_type=RefundType.STORE_CREDIT,
                store_credit=1000,
            )
        )

    # Returning with 0 refund/credit clears the debt
    svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=0,
        )
    )
    session.flush()
    assert CustomerService(session).outstanding(customer.id) == pytest.approx(0)


# ---- 14. Failed transaction rollback ----
def test_rollback_on_return_creation_failure(session):
    product = _product(session, "RET-RB-1", price=10000)
    _stock(session, product.id, 5)
    sale = SaleService(session).create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1, selling_price=10000)],
            payments=[SalePaymentData(amount=10000)],
        )
    )
    svc = ReturnService(session)

    with patch.object(svc.repo, "add", side_effect=RuntimeError("db failure")):
        with pytest.raises(RuntimeError, match="db failure"):
            svc.create_return(
                ReturnData(
                    sale_id=sale.id,
                    items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
                    refund_type=RefundType.CASH,
                    refund_amount=10000,
                )
            )

    assert session.query(Return).count() == 0
    assert session.query(ReturnItem).count() == 0
    assert InventoryService(session).stock_for_product(product) == 4
    assert SaleStatus(sale.status) == SaleStatus.COMPLETED
    assert float(sale.total) == pytest.approx(10000)
    assert float(sale.paid) == pytest.approx(10000)


def test_rollback_on_inventory_restoration_failure(session):
    product = _product(session, "RET-RB-2", price=10000)
    _stock(session, product.id, 5)
    sale = SaleService(session).create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1, selling_price=10000)],
            payments=[SalePaymentData(amount=10000)],
        )
    )
    svc = ReturnService(session)

    with patch.object(
        svc.inventory, "_apply_movement", side_effect=RuntimeError("inventory failure")
    ):
        with pytest.raises(RuntimeError, match="inventory failure"):
            svc.create_return(
                ReturnData(
                    sale_id=sale.id,
                    items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
                    refund_type=RefundType.CASH,
                    refund_amount=10000,
                )
            )

    assert session.query(Return).count() == 0
    assert session.query(ReturnItem).count() == 0
    assert InventoryService(session).stock_for_product(product) == 4
    assert SaleStatus(sale.status) == SaleStatus.COMPLETED
    assert float(sale.total) == pytest.approx(10000)


def test_rollback_on_imei_restoration_failure(session):
    product = _product(
        session, "RET-RB-3", product_type=ProductType.SERIALIZED, price=15000
    )
    _stock_serialized(session, product.id, ["359990000000099"])
    unit = InventoryService(session).unit_repo.available_for_product(product.id)[0]
    sale = SaleService(session).create_sale(
        SaleData(
            items=[
                CartItemData(
                    product_id=product.id,
                    quantity=1,
                    unit_ids=[unit.id],
                    selling_price=15000,
                )
            ],
            payments=[SalePaymentData(amount=15000)],
        )
    )
    svc = ReturnService(session)

    with patch.object(
        svc.inventory, "movement", side_effect=RuntimeError("imei movement failure")
    ):
        with pytest.raises(RuntimeError, match="imei movement failure"):
            svc.create_return(
                ReturnData(
                    sale_id=sale.id,
                    items=[
                        ReturnItemData(
                            sale_item_id=sale.items[0].id,
                            quantity=1,
                            product_unit_id=unit.id,
                        )
                    ],
                    refund_type=RefundType.CASH,
                    refund_amount=15000,
                )
            )

    session.refresh(unit)
    assert UnitStatus(unit.status) == UnitStatus.SOLD
    assert unit.sale_id == sale.id
    assert session.query(Return).count() == 0
    assert SaleStatus(sale.status) == SaleStatus.COMPLETED
    assert float(sale.total) == pytest.approx(15000)


def test_rollback_on_refund_creation_failure(session):
    product = _product(session, "RET-RB-4", price=10000)
    _stock(session, product.id, 5)
    CashRegisterService(session).open_session(opening_cash=50000)
    sale = SaleService(session).create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1, selling_price=10000)],
            payments=[SalePaymentData(amount=10000)],
        )
    )
    initial_payments = session.query(Payment).count()
    initial_movements = session.query(InventoryMovement).count()
    svc = ReturnService(session)

    with patch.object(
        CashRegisterService,
        "record_cash_refund",
        side_effect=RuntimeError("register failure"),
    ):
        with pytest.raises(RuntimeError, match="register failure"):
            svc.create_return(
                ReturnData(
                    sale_id=sale.id,
                    items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
                    refund_type=RefundType.CASH,
                    refund_amount=10000,
                )
            )

    session.refresh(sale)
    assert session.query(Return).count() == 0
    assert session.query(ReturnItem).count() == 0
    assert session.query(Payment).count() == initial_payments
    assert session.query(InventoryMovement).count() == initial_movements
    assert InventoryService(session).stock_for_product(product) == 4
    assert SaleStatus(sale.status) == SaleStatus.COMPLETED
    assert float(sale.total) == pytest.approx(10000)
    assert float(sale.paid) == pytest.approx(10000)


def test_rollback_on_customer_balance_update_failure(session):
    product = _product(session, "RET-RB-5", price=10000)
    _stock(session, product.id, 5)
    customer = _customer(session, "RET-RB-C5")
    sale = SaleService(session).create_sale(
        SaleData(
            customer_id=customer.id,
            items=[CartItemData(product_id=product.id, quantity=1, selling_price=10000)],
            payments=[SalePaymentData(amount=10000)],
        )
    )
    svc = ReturnService(session)

    # Failure after customer.store_credit is incremented (during AuditService.log)
    with patch.object(AuditService, "log", side_effect=RuntimeError("audit failure")):
        with pytest.raises(RuntimeError, match="audit failure"):
            svc.create_return(
                ReturnData(
                    sale_id=sale.id,
                    items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
                    refund_type=RefundType.STORE_CREDIT,
                    store_credit=10000,
                )
            )

    session.refresh(customer)
    session.refresh(sale)
    assert float(customer.store_credit or 0) == pytest.approx(0)
    assert session.query(Return).count() == 0
    assert InventoryService(session).stock_for_product(product) == 4
    assert SaleStatus(sale.status) == SaleStatus.COMPLETED
    assert float(sale.total) == pytest.approx(10000)
    assert float(sale.balance) == pytest.approx(0)


# ---- 15. Remaining risk fixes ----
def test_preview_return_summary_matches_discounted_taxed_and_prior_credit(session):
    SettingsService(session).set("tax_enabled", "true")
    SettingsService(session).set("tax_rate", "10")

    product = _product(session, "RET-PREV-1", price=10000)
    _stock(session, product.id, 5)
    customer = _customer(session, "RET-PREV-C1")

    # 2 items @ 10000 = 20000; header discount 2000 -> taxable 18000; tax 10% = 1800; total = 19800
    sale = SaleService(session).create_sale(
        SaleData(
            customer_id=customer.id,
            discount=2000,
            items=[CartItemData(product_id=product.id, quantity=2, selling_price=10000)],
            payments=[SalePaymentData(amount=19800)],
        )
    )
    svc = ReturnService(session)
    sale_item_id = sale.items[0].id

    # Preview 1 of 2 items with 10% deduction:
    # returned_value = 9900, deduction = 990, net_value = 8910, available_paid = 19800, refund_cap = 8910
    summary = svc.preview_return_summary(
        sale.id,
        [ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
        deduction_pct=10,
    )
    assert summary["returned_value"] == pytest.approx(9900.0)
    assert summary["deduction"] == pytest.approx(990.0)
    assert summary["net_value"] == pytest.approx(8910.0)
    assert summary["available_paid"] == pytest.approx(19800.0)
    assert summary["refund_cap"] == pytest.approx(8910.0)

    # Issue store credit for 1st item (9900)
    svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
            refund_type=RefundType.STORE_CREDIT,
            store_credit=9900,
        )
    )
    session.flush()

    # Preview remaining item: available_paid must reflect prior store credit (19800 - 9900 = 9900)
    summary2 = svc.preview_return_summary(
        sale.id,
        [ReturnItemData(sale_item_id=sale_item_id, quantity=1)],
        deduction_pct=0,
    )
    assert summary2["returned_value"] == pytest.approx(9900.0)
    assert summary2["available_paid"] == pytest.approx(9900.0)
    assert summary2["refund_cap"] == pytest.approx(9900.0)


def test_multi_unit_serialized_sale_creates_per_unit_sale_items_and_returns_individually(session):
    product = _product(
        session, "RET-MULTI-S1", product_type=ProductType.SERIALIZED, price=15000
    )
    _stock_serialized(session, product.id, ["359990000000101", "359990000000102"])
    units = InventoryService(session).unit_repo.available_for_product(product.id)

    # Single CartItemData with quantity=2 and 2 serialized units + 1000 line discount
    sale = SaleService(session).create_sale(
        SaleData(
            items=[
                CartItemData(
                    product_id=product.id,
                    quantity=2,
                    unit_ids=[units[0].id, units[1].id],
                    selling_price=15000,
                    discount=1000,
                )
            ],
            payments=[SalePaymentData(amount=29000)],
        )
    )
    session.flush()

    assert len(sale.items) == 2
    assert {si.product_unit_id for si in sale.items} == {units[0].id, units[1].id}
    assert all(si.quantity == 1 for si in sale.items)
    assert sum(float(si.line_total) for si in sale.items) == pytest.approx(29000)

    svc = ReturnService(session)
    returnable = svc.returnable_items(sale.id)
    assert len(returnable) == 2
    assert {u.id for _, _, _, u in returnable} == {units[0].id, units[1].id}

    # Mismatched unit on first SaleItem is rejected
    first_item = next(si for si in sale.items if si.product_unit_id == units[0].id)
    with pytest.raises(ValidationError):
        svc.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[
                    ReturnItemData(
                        sale_item_id=first_item.id,
                        quantity=1,
                        product_unit_id=units[1].id,
                    )
                ],
                refund_type=RefundType.CASH,
                refund_amount=14500,
            )
        )

    # Valid return of first unit only
    svc.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[
                ReturnItemData(
                    sale_item_id=first_item.id,
                    quantity=1,
                    product_unit_id=units[0].id,
                )
            ],
            refund_type=RefundType.CASH,
            refund_amount=14500,
        )
    )
    session.flush()
    assert UnitStatus(units[0].status) == UnitStatus.IN_STOCK
    assert UnitStatus(units[1].status) == UnitStatus.SOLD
    assert len(svc.returnable_items(sale.id)) == 1


def test_return_persists_decimal_without_float_drift(session):
    from decimal import Decimal

    product = _product(session, "RET-DEC-1", price=19.99, cost=10.00)
    _stock(session, product.id, 5, cost=10.00)
    sale = SaleService(session).create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=3, selling_price=19.99)],
            payments=[SalePaymentData(amount=59.97)],
        )
    )

    ret = ReturnService(session).create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=19.99,
        )
    )
    session.flush()

    assert Decimal(str(ret.refund_amount)) == Decimal("19.99")
    assert Decimal(str(sale.total)) == Decimal("39.98")
    assert Decimal(str(sale.paid)) == Decimal("39.98")
    assert Decimal(str(sale.balance)) == Decimal("0.00")
