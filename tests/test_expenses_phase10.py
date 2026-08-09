"""Phase 10 tests: expenses, cash register and financial calculations."""

from __future__ import annotations

import pytest

from app.core.exceptions import BusinessRuleError, ValidationError
from app.models.audit_log import AuditLog
from app.models.cash_register import (
    CashRegisterSession,
    CashRegisterTransaction,
)
from app.models.enums import (
    CashSessionStatus,
    CashTransactionType,
    PaymentMethod,
    ProductType,
    RefundType,
)
from app.models.expense import Expense
from app.services.cash_register_service import CashRegisterService
from app.services.customer_service import CustomerData, CustomerService
from app.services.expense_service import ExpenseData, ExpenseService
from app.services.product_service import ProductData, ProductService
from app.services.purchase_service import PurchaseData, PurchaseItemData, PurchaseService
from app.services.return_service import ReturnData, ReturnItemData, ReturnService
from app.services.sale_service import CartItemData, SaleData, SalePaymentData, SaleService
from app.services.unit_service import UnitData


def make_customer(session, code="CUS-P10", name="Bilal"):
    return CustomerService(session).create(
        CustomerData(customer_code=code, name=name, phone="03001234567", credit_limit=0)
    )


def create_product(session, sku="SKU-P10", cost=6000, price=10000):
    return ProductService(session).create(
        ProductData(
            sku=sku,
            name=sku,
            selling_price=price,
            cost_price=cost,
            product_type=ProductType.NON_SERIALIZED,
        )
    )


def stock_up(session, product_id, quantity, cost=6000):
    PurchaseService(session).create_purchase(
        PurchaseData(
            supplier_id=None,
            items=[PurchaseItemData(product_id=product_id, quantity=quantity, cost_price=cost)],
        )
    )


def sell_cash(session, product_id, qty=1, price=10000):
    return SaleService(session).create_sale(
        SaleData(
            items=[CartItemData(product_id=product_id, quantity=qty, selling_price=price)],
            payments=[SalePaymentData(amount=price * qty)],
        )
    )


# ---- Cash register sessions ----
def test_open_and_close_with_variance(session):
    service = CashRegisterService(session)
    opened = service.open_session(opening_cash=50_000)
    assert CashSessionStatus(opened.status) == CashSessionStatus.OPEN
    assert service.current_session().id == opened.id

    service.record_cash_sale(300_000, reference="INV-1")
    service.record_cash_expense(15_000, reference="EXP-1")
    service.record_cash_refund(20_000, reference="RET-1")

    assert service.expected_closing(opened) == 315_000

    closed = service.close_session(opened.id, actual_closing=314_000)
    assert float(closed.expected_closing) == 315_000
    assert float(closed.actual_closing) == 314_000
    assert float(closed.difference) == -1_000
    assert CashSessionStatus(closed.status) == CashSessionStatus.CLOSED
    assert service.current_session() is None


def test_double_close_rejected(session):
    service = CashRegisterService(session)
    opened = service.open_session(opening_cash=1000)
    service.close_session(opened.id, actual_closing=1000)
    with pytest.raises(BusinessRuleError):
        service.close_session(opened.id, actual_closing=1000)


def test_cannot_open_while_session_open(session):
    service = CashRegisterService(session)
    service.open_session(opening_cash=100)
    with pytest.raises(BusinessRuleError):
        service.open_session(opening_cash=200)


def test_expected_excludes_opening_transaction(session):
    service = CashRegisterService(session)
    opened = service.open_session(opening_cash=10_000)
    service.record_cash_sale(5_000)
    assert service.expected_closing(opened) == 15_000
    assert len(service.transactions(opened.id)) == 2


def test_adjustment_changes_expected_and_requires_reason(session):
    service = CashRegisterService(session)
    opened = service.open_session(opening_cash=0)
    service.adjust_cash(opened.id, 500, "Change float")
    service.adjust_cash(opened.id, -200, "Petty cash")
    assert service.expected_closing(opened) == 300
    closed = service.close_session(opened.id, actual_closing=300)
    assert float(closed.difference) == 0


def test_hooks_record_cash_sale_on_sale(session):
    product = create_product(session)
    stock_up(session, product.id, 3)
    service = CashRegisterService(session)
    service.open_session(opening_cash=0)

    sale = sell_cash(session, product.id, qty=2, price=10_000)
    txn_types = [
        CashTransactionType(t.transaction_type)
        for t in service.transactions(service.current_session().id)
    ]
    assert CashTransactionType.CASH_SALE in txn_types
    sale_txns = [
        t for t in service.transactions(service.current_session().id)
        if CashTransactionType(t.transaction_type) == CashTransactionType.CASH_SALE
    ]
    assert sum(float(t.amount) for t in sale_txns) == 20_000
    assert sale_txns[0].reference == sale.invoice_number


def test_no_session_no_recording(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    service = CashRegisterService(session)
    sell_cash(session, product.id)
    assert service.current_session() is None
    assert service.list_sessions() == []


def test_cash_expense_auto_recorded_from_expense(session):
    service = CashRegisterService(session)
    service.open_session(opening_cash=50_000)
    ExpenseService(session).create(
        ExpenseData(category="Rent", amount=15_000, payment_method=PaymentMethod.CASH)
    )
    assert service.expected_closing(service.current_session()) == 35_000


def test_cash_refund_auto_recorded_from_return(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    sale = sell_cash(session, product.id, price=10_000)

    service = CashRegisterService(session)
    service.open_session(opening_cash=50_000)

    sale_item = sale.items[0]
    ReturnService(session).create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale_item.id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=10_000,
        )
    )
    assert service.expected_closing(service.current_session()) == 40_000


# ---- Expenses ----
def test_create_expense_and_summary(session):
    service = ExpenseService(session)
    service.create(ExpenseData(category="Rent", amount=15_000, description="Shop rent"))
    service.create(ExpenseData(category="Electricity", amount=5_000))
    service.create(ExpenseData(category="Rent", amount=2_000))

    expenses = service.list()
    assert len(expenses) == 3
    summary = service.summary()
    assert summary["by_category"]["Rent"] == 17_000
    assert summary["by_category"]["Electricity"] == 5_000
    assert summary["total"] == 22_000


def test_expense_validation(session):
    service = ExpenseService(session)
    with pytest.raises(ValidationError):
        service.create(ExpenseData(category="", amount=100))
    with pytest.raises(ValidationError):
        service.create(ExpenseData(category="Rent", amount=0))


def test_expense_filter_by_category_and_search(session):
    service = ExpenseService(session)
    service.create(ExpenseData(category="Rent", amount=10_000, description="Monthly rent"))
    service.create(ExpenseData(category="Salary", amount=40_000))
    assert len(service.list(category="Rent")) == 1
    assert len(service.list(search="monthly")) == 1


def test_expense_categories_from_spec(session):
    categories = ExpenseService.categories()
    for expected in ["Rent", "Electricity", "Salary", "Internet", "Transportation",
                     "Maintenance", "Repair Expense", "Miscellaneous"]:
        assert expected in categories


def test_expense_written_to_audit_log(session):
    service = ExpenseService(session)
    expense = service.create(ExpenseData(category="Rent", amount=10_000))
    entries = session.query(AuditLog).filter(AuditLog.entity == "Expense").all()
    assert any(e.entity_id == str(expense.id) for e in entries)


# ---- Profit calculation (module 26) ----
def test_profit_uses_cost_stored_at_sale_time(session):
    product = create_product(session, sku="SKU-PROFIT", cost=6_000, price=10_000)
    stock_up(session, product.id, 1)
    sale = sell_cash(session, product.id, price=10_000)

    sale_item = sale.items[0]
    assert float(sale_item.cost_price) == 6_000
    assert float(sale_item.selling_price) == 10_000
    assert float(sale_item.discount) == 0
    assert float(sale_item.selling_price) - float(sale_item.cost_price) == 4_000

    # Later price changes must not affect the historical transaction.
    ProductService(session).update(
        product.id,
        ProductData(sku=product.sku, name=product.name, selling_price=12_000, cost_price=8_000),
    )
    session.flush()
    assert float(sale_item.cost_price) == 6_000
    assert float(sale_item.selling_price) - float(sale_item.cost_price) == 4_000


def test_profit_applies_stored_discount(session):
    product = create_product(session, sku="SKU-PROFIT2", cost=6_000, price=10_000)
    stock_up(session, product.id, 1)
    sale = SaleService(session).create_sale(
        SaleData(
            items=[CartItemData(product_id=product.id, quantity=1,
                                selling_price=10_000, discount=500)],
            payments=[SalePaymentData(amount=10_000)],
        )
    )
    sale_item = sale.items[0]
    profit = float(sale_item.selling_price) - float(sale_item.cost_price) - float(sale_item.discount)
    assert profit == 3_500
