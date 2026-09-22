"""Phase 7 tests: customers, credit payments and receivables."""

from __future__ import annotations

import pytest

from app.core.exceptions import DuplicateError, ValidationError
from app.models.enums import PaymentMethod, ProductType
from app.services.customer_service import CustomerData, CustomerService
from app.services.product_service import ProductData, ProductService
from app.services.purchase_service import (
    PurchaseData,
    PurchaseItemData,
    PurchaseService,
)
from app.services.sale_service import CartItemData, SaleData, SalePaymentData, SaleService


def make_customer(code="CUS-1", name="Bilal", **overrides) -> CustomerData:
    values = dict(customer_code=code, name=name, phone="03330001111", credit_limit=0)
    values.update(overrides)
    return CustomerData(**values)


def create_customer(session, code="CUS-1", **overrides) -> object:
    return CustomerService(session).create(make_customer(code=code, **overrides))


def create_product(session, sku="SKU-P7-1") -> object:
    return ProductService(session).create(
        ProductData(
            sku=sku, name="Test Product",
            selling_price=10000, cost_price=7000,
        )
    )


def stock_up(session, product_id: int, quantity: int) -> None:
    PurchaseService(session).create_purchase(
        PurchaseData(
            supplier_id=None,
            items=[PurchaseItemData(product_id=product_id, quantity=quantity, cost_price=7000)],
        )
    )


def credit_sale(session, product_id: int, customer_id: int) -> object:
    return SaleService(session).create_sale(
        SaleData(customer_id=customer_id, items=[CartItemData(product_id=product_id, quantity=1)])
    )


# ---- CRUD ----
def test_customer_crud_roundtrip(session):
    service = CustomerService(session)
    customer = service.create(make_customer())
    assert customer.id is not None
    updated = service.update(customer.id, make_customer(name="Bilal Electronics"))
    assert updated.name == "Bilal Electronics"
    assert service.get(customer.id).id == customer.id
    assert service.count() == 1
    assert len(service.search("bilal")) == 1
    assert len(service.list()) == 1


def test_duplicate_customer_code_rejected(session):
    service = CustomerService(session)
    service.create(make_customer())
    with pytest.raises(DuplicateError):
        service.create(make_customer())


def test_customer_validation_required_fields(session):
    service = CustomerService(session)
    with pytest.raises(ValidationError):
        service.create(make_customer(customer_code=""))
    with pytest.raises(ValidationError):
        service.create(make_customer(name=""))


def test_negative_credit_limit_rejected(session):
    service = CustomerService(session)
    with pytest.raises(ValidationError):
        service.create(make_customer(credit_limit=-10))


def test_deactivate_excludes_from_active_list(session):
    service = CustomerService(session)
    customer = service.create(make_customer())
    assert len(service.list()) == 1
    service.deactivate(customer.id)
    assert len(service.list()) == 0
    assert len(service.list(include_inactive=True)) == 1
    service.activate(customer.id)
    assert len(service.list()) == 1


# ---- POS walk-in ----
def test_get_or_create_by_name_creates_unique_code(session):
    service = CustomerService(session)
    customer = service.get_or_create_by_name("Walk-in Ahmed")
    assert customer.name == "Walk-in Ahmed"
    assert customer.customer_code.startswith("CUS-")
    assert any(c.id == customer.id for c in service.search("Walk-in Ahmed"))


def test_next_code_generates_unique_customer_code(session):
    service = CustomerService(session)
    code = service.next_code()
    assert code.startswith("CUS-")
    service.create(make_customer(customer_code=code))
    assert service.next_code() != code


def test_get_or_create_by_name_reuses_existing_customer(session):
    service = CustomerService(session)
    first = service.get_or_create_by_name("Walk-in Bilal")
    second = service.get_or_create_by_name("walk-in bilal")
    assert first.id == second.id
    assert service.count() == 1


def test_get_or_create_by_name_blank_rejected(session):
    service = CustomerService(session)
    with pytest.raises(ValidationError):
        service.get_or_create_by_name("   ")


def test_get_or_create_by_name_codes_never_collide(session):
    service = CustomerService(session)
    service.create(make_customer(code="CUS-0001"))
    walkin = service.get_or_create_by_name("Walk-in Codes")
    assert walkin.customer_code != "CUS-0001"
    assert service.repo.get_by_code(walkin.customer_code) is walkin


# ---- Credit balances ----
def test_outstanding_accumulates_across_credit_sales(session):
    product = create_product(session)
    stock_up(session, product.id, 5)
    customer = create_customer(session)
    service = CustomerService(session)

    credit_sale(session, product.id, customer.id)
    credit_sale(session, product.id, customer.id)
    assert service.outstanding(customer.id) == 20000
    assert service.summary(customer.id).outstanding == 20000
    assert service.summary(customer.id).purchase_count == 2
    assert service.summary(customer.id).total_purchases == 20000
    assert service.total_receivables() == 20000
    assert service.outstanding_map() == {customer.id: 20000}


def test_paid_sales_excluded_from_outstanding(session):
    product = create_product(session)
    stock_up(session, product.id, 5)
    customer = create_customer(session)
    service = CustomerService(session)

    credit_sale(session, product.id, customer.id)
    SaleService(session).create_sale(
        SaleData(
            customer_id=customer.id,
            items=[CartItemData(product_id=product.id, quantity=1)],
            payments=[SalePaymentData(amount=10000)],
        )
    )
    assert service.outstanding(customer.id) == 10000


# ---- Payments ----
def test_record_payment_allocates_fifo_across_invoices(session):
    product = create_product(session)
    stock_up(session, product.id, 5)
    customer = create_customer(session)
    service = CustomerService(session)

    first = credit_sale(session, product.id, customer.id)   # 10000
    second = credit_sale(session, product.id, customer.id)  # 10000
    third = credit_sale(session, product.id, customer.id)   # 10000
    assert service.outstanding(customer.id) == 30000

    service.record_payment(customer.id, 25000, method=PaymentMethod.CASH)
    session.flush()
    assert service.outstanding(customer.id) == 5000

    first.balance = float(first.balance)
    second.balance = float(second.balance)
    third.balance = float(third.balance)
    assert round(first.balance, 2) == 0
    assert round(second.balance, 2) == 0
    assert round(third.balance, 2) == 5000
    assert round(first.paid, 2) == 10000
    assert round(third.paid, 2) == 5000

    history = service.payment_history(customer.id)
    assert len(history) == 3
    assert sum(float(p.amount) for p in history) == 25000
    assert all(p.customer_id == customer.id for p in history)


def test_record_payment_exceeding_balance_rejected(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    customer = create_customer(session)
    service = CustomerService(session)
    credit_sale(session, product.id, customer.id)
    with pytest.raises(ValidationError):
        service.record_payment(customer.id, 99999)


def test_record_payment_non_positive_rejected(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    customer = create_customer(session)
    service = CustomerService(session)
    credit_sale(session, product.id, customer.id)
    with pytest.raises(ValidationError):
        service.record_payment(customer.id, 0)


def test_payment_history_tracks_method_and_reference(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    customer = create_customer(session)
    service = CustomerService(session)
    credit_sale(session, product.id, customer.id)
    service.record_payment(
        customer.id, 10000, method=PaymentMethod.BANK_TRANSFER, reference="TXN-001"
    )
    payment = service.payment_history(customer.id)[0]
    assert PaymentMethod(payment.method) == PaymentMethod.BANK_TRANSFER
    assert payment.reference == "TXN-001"


def test_record_payment_sets_sale_paid_and_balance(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    customer = create_customer(session)
    service = CustomerService(session)
    sale = credit_sale(session, product.id, customer.id)
    service.record_payment(customer.id, 6000)
    session.flush()
    assert round(float(sale.paid), 2) == 6000
    assert round(float(sale.balance), 2) == 4000
    assert service.outstanding(customer.id) == 4000


# ---- Histories ----
def test_purchase_history_lists_customer_sales(session):
    product = create_product(session)
    stock_up(session, product.id, 3)
    customer = create_customer(session)
    service = CustomerService(session)
    credit_sale(session, product.id, customer.id)
    credit_sale(session, product.id, customer.id)
    history = service.purchase_history(customer.id)
    assert len(history) == 2
    assert all(sale.customer_id == customer.id for sale in history)


def test_summary_last_purchase_date(session):
    product = create_product(session)
    stock_up(session, product.id, 2)
    customer = create_customer(session)
    service = CustomerService(session)
    credit_sale(session, product.id, customer.id)
    summary = service.summary(customer.id)
    assert summary.last_purchase_date is not None
    assert summary.purchase_count == 1
    assert summary.total_purchases == 10000
    assert summary.total_paid == 0
