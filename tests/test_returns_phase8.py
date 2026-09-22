"""Phase 8 tests: returns, partial returns, refunds, store credit, exchanges."""

from __future__ import annotations

import pytest

from app.core.exceptions import BusinessRuleError, ValidationError
from app.models.enums import (
    CashTransactionType,
    MovementType,
    PaymentMethod,
    ProductType,
    RefundType,
    ReturnType,
    SaleStatus,
    UnitStatus,
)
from app.models.inventory import InventoryMovement
from app.models.product_unit import ProductUnit
from app.models.returns import Exchange, Return, ReturnItem
from app.models.sale import Sale
from app.services.cash_register_service import CashRegisterService
from app.services.customer_service import CustomerData, CustomerService
from app.services.inventory_service import InventoryService
from app.services.product_service import ProductData, ProductService
from app.services.purchase_service import (
    PurchaseData,
    PurchaseItemData,
    PurchaseService,
)
from app.services.return_service import (
    ExchangeItemData,
    ReturnData,
    ReturnItemData,
    ReturnService,
)
from app.services.sale_service import CartItemData, SaleData, SalePaymentData, SaleService
from app.services.unit_service import UnitData


def make_customer(code="CUS-1", name="Bilal", **overrides) -> CustomerData:
    values = dict(customer_code=code, name=name, phone="03330001111", credit_limit=0)
    values.update(overrides)
    return CustomerData(**values)


def create_customer(session, code="CUS-1", **overrides) -> object:
    return CustomerService(session).create(make_customer(code=code, **overrides))


def create_product(session, sku="SKU-P8-1", product_type=ProductType.NON_SERIALIZED, **overrides) -> object:
    overrides.setdefault("product_type", product_type)
    overrides.setdefault("selling_price", 10000)
    overrides.setdefault("cost_price", 7000)
    return ProductService(session).create(
        ProductData(sku=sku, name="Test Product", **overrides)
    )


def stock_up(session, product_id: int, quantity: int, cost: float = 7000) -> None:
    PurchaseService(session).create_purchase(
        PurchaseData(
            supplier_id=None,
            items=[PurchaseItemData(product_id=product_id, quantity=quantity, cost_price=cost)],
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
                    cost_price=7000,
                    units=[UnitData(imei1=i) for i in imeis],
                )
            ],
        )
    )


def paid_sale(session, product_id: int, quantity: int = 1, customer_id: int | None = None, price: float = 10000) -> object:
    return SaleService(session).create_sale(
        SaleData(
            customer_id=customer_id,
            items=[CartItemData(product_id=product_id, quantity=quantity, selling_price=price)],
            payments=[SalePaymentData(amount=quantity * price)],
        )
    )


def credit_sale(session, product_id: int, customer_id: int, quantity: int = 1, price: float = 10000) -> object:
    return SaleService(session).create_sale(
        SaleData(
            customer_id=customer_id,
            items=[CartItemData(product_id=product_id, quantity=quantity, selling_price=price)],
        )
    )


def serialized_sale(session, product_id: int, customer_id: int | None = None, price: float = 15000) -> object:
    unit = InventoryService(session).unit_repo.available_for_product(product_id)[0]
    return SaleService(session).create_sale(
        SaleData(
            customer_id=customer_id,
            items=[CartItemData(product_id=product_id, quantity=1, unit_ids=[unit.id], selling_price=price)],
            payments=[SalePaymentData(amount=price)],
        )
    )


# ---- Full cash return (non-serialized) ----
def test_full_cash_return_restores_stock_and_accounting(session):
    product = create_product(session)
    stock_up(session, product.id, 5)
    service = ReturnService(session)
    sale = paid_sale(session, product.id, quantity=2, price=10000)  # total 20000

    returned = service.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=2)],
            refund_type=RefundType.CASH,
            refund_amount=20000,
        )
    )
    session.flush()

    assert returned.return_number.startswith("RET-")
    assert ReturnType(returned.return_type) == ReturnType.FULL
    assert SaleStatus(sale.status) == SaleStatus.RETURNED_FULL
    assert round(float(sale.total), 2) == 0
    assert round(float(sale.subtotal), 2) == 0
    assert round(float(sale.paid), 2) == 0
    assert round(float(sale.balance), 2) == 0
    assert InventoryService(session).stock_for_product(product) == 5

    refunds = [p for p in sale.payments if float(p.amount) < 0]
    assert len(refunds) == 1
    assert round(float(refunds[0].amount), 2) == -20000
    assert refunds[0].reference == returned.return_number

    movements = [
        m for m in InventoryService(session).list_movements(product_id=product.id)
        if MovementType(m.movement_type) == MovementType.RETURN
    ]
    assert len(movements) == 1
    assert movements[0].quantity == 2


def test_return_on_voided_sale_rejected(session):
    product = create_product(session)
    stock_up(session, product.id, 3)
    sale = paid_sale(session, product.id)
    SaleService(session).void_sale(sale.id, reason="test")
    session.flush()
    with pytest.raises(BusinessRuleError):
        ReturnService(session).create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
            )
        )


def test_sale_with_return_cannot_be_voided(session):
    product = create_product(session)
    stock_up(session, product.id, 3)
    sale = paid_sale(session, product.id)
    ReturnService(session).create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
        )
    )
    session.flush()
    with pytest.raises(BusinessRuleError):
        SaleService(session).void_sale(sale.id)


# ---- Partial returns ----
def test_partial_return_tracks_remaining_quantities(session):
    product = create_product(session)
    stock_up(session, product.id, 10)
    service = ReturnService(session)
    sale = paid_sale(session, product.id, quantity=3, price=10000)  # total 30000

    first = service.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=2)],
            refund_type=RefundType.CASH,
            refund_amount=20000,
        )
    )
    session.flush()
    assert ReturnType(first.return_type) == ReturnType.PARTIAL
    assert SaleStatus(sale.status) == SaleStatus.RETURNED_PARTIAL
    assert round(float(sale.total), 2) == 10000
    assert round(float(sale.paid), 2) == 10000
    assert InventoryService(session).stock_for_product(product) == 9

    remaining = service.returnable_items(sale.id)
    assert len(remaining) == 1
    assert remaining[0][1] == 1

    service.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=10000,
        )
    )
    session.flush()
    assert SaleStatus(sale.status) == SaleStatus.RETURNED_FULL
    assert InventoryService(session).stock_for_product(product) == 10
    assert service.returnable_items(sale.id) == []


def test_over_return_rejected(session):
    product = create_product(session)
    stock_up(session, product.id, 3)
    service = ReturnService(session)
    sale = paid_sale(session, product.id, quantity=1)
    service.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
        )
    )
    session.flush()
    with pytest.raises(ValidationError):
        service.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
            )
        )


def test_returned_value_caps_and_negative_rejected(session):
    product = create_product(session)
    stock_up(session, product.id, 3)
    service = ReturnService(session)
    sale = paid_sale(session, product.id, quantity=1, price=10000)
    with pytest.raises(ValidationError):
        service.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
                refund_type=RefundType.CASH,
                refund_amount=20000,
            )
        )
    with pytest.raises(ValidationError):
        service.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
                refund_type=RefundType.CASH,
                refund_amount=-5,
            )
        )


def test_cash_refund_capped_at_amount_paid_on_credit_sale(session):
    product = create_product(session)
    stock_up(session, product.id, 3)
    customer = create_customer(session)
    service = ReturnService(session)
    sale = SaleService(session).create_sale(
        SaleData(
            customer_id=customer.id,
            items=[CartItemData(product_id=product.id, quantity=1)],
            payments=[SalePaymentData(amount=4000)],  # paid 40% of 10000
        )
    )
    session.flush()
    with pytest.raises(ValidationError):
        service.create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
                refund_type=RefundType.CASH,
                refund_amount=8000,
            )
        )

    returned = service.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=4000,
        )
    )
    session.flush()
    assert round(float(sale.paid), 2) == 0
    assert round(float(sale.total), 2) == 0
    assert round(float(sale.balance), 2) == 0
    assert CustomerService(session).outstanding(customer.id) == 0
    assert returned.refund_amount == 4000


# ---- Serialized returns ----
def test_serialized_return_restocks_unit(session):
    product = create_product(session, sku="SKU-P8-S1", product_type=ProductType.SERIALIZED, selling_price=15000)
    stock_up_serialized(session, product.id, ["351234567890801"])
    sale = serialized_sale(session, product.id)
    unit = sale.units[0]

    returned = ReturnService(session).create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1, product_unit_id=unit.id)],
            refund_type=RefundType.CASH,
            refund_amount=15000,
        )
    )
    session.flush()

    assert UnitStatus(unit.status) == UnitStatus.IN_STOCK
    assert unit.sale_id is None
    assert returned.items[0].product_unit_id == unit.id
    assert ReturnType(returned.return_type) == ReturnType.FULL
    assert InventoryService(session).stock_for_product(product) == 1
    assert InventoryService(session).unit_repo.available_for_product(product.id)[0].id == unit.id


def test_returned_serialized_unit_is_resellable(session):
    product = create_product(session, sku="SKU-P8-S4", product_type=ProductType.SERIALIZED, selling_price=15000)
    stock_up_serialized(session, product.id, ["351234567890804"])
    sale = serialized_sale(session, product.id)
    unit = sale.units[0]

    ReturnService(session).create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1, product_unit_id=unit.id)],
            refund_type=RefundType.CASH,
            refund_amount=15000,
        )
    )
    session.flush()
    assert InventoryService(session).stock_for_product(product) == 1

    resale = serialized_sale(session, product.id)
    session.flush()
    assert resale.units[0].id == unit.id
    assert UnitStatus(unit.status) == UnitStatus.SOLD
    assert InventoryService(session).stock_for_product(product) == 0


def test_cash_return_records_cash_register_refund(session):
    product = create_product(session)
    stock_up(session, product.id, 3)
    register = CashRegisterService(session)
    opened = register.open_session(opening_cash=50_000)

    sale = paid_sale(session, product.id, quantity=2, price=10000)  # total 20000
    returned = ReturnService(session).create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=10000,
        )
    )
    session.flush()

    txns = register.transactions(opened.id)
    sale_txns = [
        t for t in txns
        if CashTransactionType(t.transaction_type) == CashTransactionType.CASH_SALE
    ]
    refund_txns = [
        t for t in txns
        if CashTransactionType(t.transaction_type) == CashTransactionType.CASH_REFUND
    ]
    assert len(sale_txns) == 1
    assert round(float(sale_txns[0].amount), 2) == 20000
    assert len(refund_txns) == 1
    assert round(float(refund_txns[0].amount), 2) == -10000
    assert refund_txns[0].reference == returned.return_number

    refunds = [p for p in sale.payments if float(p.amount) < 0]
    assert len(refunds) == 1
    assert round(float(refunds[0].amount), 2) == -10000
    assert round(float(sale.paid), 2) == 10000
    # Opening 50000 + sale 20000 - refund 10000.
    assert register.expected_closing(opened) == 60_000


def test_serialized_return_rejects_foreign_or_unsold_unit(session):
    product = create_product(session, sku="SKU-P8-S2", product_type=ProductType.SERIALIZED, selling_price=15000)
    stock_up_serialized(session, product.id, ["351234567890802"])
    sale = serialized_sale(session, product.id)

    other = create_product(session, sku="SKU-P8-S3", product_type=ProductType.SERIALIZED, selling_price=15000)
    stock_up_serialized(session, other.id, ["351234567890803"])
    other_unit = InventoryService(session).unit_repo.available_for_product(other.id)[0]

    with pytest.raises(ValidationError):
        ReturnService(session).create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1, product_unit_id=other_unit.id)],
            )
        )


# ---- Store credit ----
def test_store_credit_return_issues_credit(session):
    product = create_product(session)
    stock_up(session, product.id, 3)
    customer = create_customer(session)
    service = ReturnService(session)
    sale = paid_sale(session, product.id, customer_id=customer.id)

    returned = service.create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
            refund_type=RefundType.STORE_CREDIT,
            store_credit=10000,
        )
    )
    session.flush()

    assert float(returned.store_credit) == 10000
    assert returned.refund_amount == 0
    assert CustomerService(session).store_credit_balance(customer.id) == 10000
    assert round(float(sale.total), 2) == 0
    assert round(float(sale.paid), 2) == 10000  # paid unchanged (no cash refund)
    assert round(float(sale.balance), 2) == 0


def test_store_credit_requires_customer(session):
    product = create_product(session)
    stock_up(session, product.id, 3)
    sale = paid_sale(session, product.id)  # walk-in
    with pytest.raises(ValidationError):
        ReturnService(session).create_return(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
                refund_type=RefundType.STORE_CREDIT,
                store_credit=10000,
            )
        )


def test_redeem_store_credit_applies_to_open_invoices(session):
    product = create_product(session)
    stock_up(session, product.id, 6)
    customer = create_customer(session)
    service = CustomerService(session)
    sale = credit_sale(session, product.id, customer.id)  # balance 10000
    assert service.outstanding(customer.id) == 10000

    # Build store credit from a paid sale return.
    paid = paid_sale(session, product.id, customer_id=customer.id)
    ReturnService(session).create_return(
        ReturnData(
            sale_id=paid.id,
            items=[ReturnItemData(sale_item_id=paid.items[0].id, quantity=1)],
            refund_type=RefundType.STORE_CREDIT,
            store_credit=10000,
        )
    )
    session.flush()
    assert service.store_credit_balance(customer.id) == 10000

    payments = service.redeem_store_credit(customer.id, 6000, reference="USE-1")
    session.flush()
    assert len(payments) == 1
    assert payments[0].method.value == PaymentMethod.STORE_CREDIT.value
    assert service.store_credit_balance(customer.id) == 4000
    assert service.outstanding(customer.id) == 4000


def test_redeem_store_credit_exceeding_balance_rejected(session):
    product = create_product(session)
    stock_up(session, product.id, 3)
    customer = create_customer(session)
    credit_sale(session, product.id, customer.id)
    with pytest.raises(ValidationError):
        CustomerService(session).redeem_store_credit(customer.id, 500)


def test_redeem_store_credit_partial_then_full(session):
    product = create_product(session)
    stock_up(session, product.id, 6)
    customer = create_customer(session)
    service = CustomerService(session)
    credit_sale(session, product.id, customer.id)  # balance 10000

    paid = paid_sale(session, product.id, customer_id=customer.id)
    ReturnService(session).create_return(
        ReturnData(
            sale_id=paid.id,
            items=[ReturnItemData(sale_item_id=paid.items[0].id, quantity=1)],
            refund_type=RefundType.STORE_CREDIT,
            store_credit=10000,
        )
    )
    session.flush()
    assert service.store_credit_balance(customer.id) == 10000
    assert service.outstanding(customer.id) == 10000

    # Partial redemption is a partial payment against the open invoice.
    payments = service.redeem_store_credit(customer.id, 8000)
    session.flush()
    assert len(payments) == 1
    assert service.outstanding(customer.id) == 2000
    assert service.store_credit_balance(customer.id) == 2000

    # Redeeming beyond outstanding is rejected.
    with pytest.raises(ValidationError):
        service.redeem_store_credit(customer.id, 5000)
    assert service.store_credit_balance(customer.id) == 2000

    payments = service.redeem_store_credit(customer.id, 2000)
    session.flush()
    assert len(payments) == 1
    assert payments[0].amount == pytest.approx(2000)
    assert service.outstanding(customer.id) == 0
    assert service.store_credit_balance(customer.id) == 0


# ---- Exchanges ----
def test_exchange_sells_replacement_and_pays_difference(session):
    old = create_product(session, sku="SKU-P8-X1", product_type=ProductType.SERIALIZED, selling_price=15000)
    stock_up_serialized(session, old.id, ["351234567890810"])
    customer = create_customer(session)
    sale = serialized_sale(session, old.id, customer_id=customer.id, price=15000)
    unit = sale.units[0]

    new = create_product(session, sku="SKU-P8-X2", product_type=ProductType.NON_SERIALIZED, selling_price=20000)
    stock_up(session, new.id, 5)

    returned = ReturnService(session).create_exchange(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1, product_unit_id=unit.id)],
            refund_type=RefundType.EXCHANGE,
            exchange_items=[ExchangeItemData(product_id=new.id, quantity=1, selling_price=20000)],
        )
    )
    session.flush()

    assert returned.is_exchange is True
    assert RefundType(returned.refund_type) == RefundType.EXCHANGE
    assert UnitStatus(unit.status) == UnitStatus.IN_STOCK
    assert SaleStatus(sale.status) == SaleStatus.RETURNED_FULL

    exchange = returned.exchange
    assert exchange is not None
    assert round(float(exchange.old_value), 2) == 15000
    assert round(float(exchange.new_value), 2) == 20000
    assert round(float(exchange.difference), 2) == 5000
    assert exchange.old_product_unit_id == unit.id
    assert exchange.new_product_id == new.id

    new_sale = session.query(Sale).order_by(Sale.id.desc()).first()
    assert new_sale is not sale
    assert round(float(new_sale.total), 2) == 20000
    assert round(float(new_sale.paid), 2) == 20000
    methods = {PaymentMethod(p.method) for p in new_sale.payments}
    assert PaymentMethod.STORE_CREDIT in methods
    assert PaymentMethod.CASH in methods
    assert InventoryService(session).stock_for_product(new) == 4
    assert CustomerService(session).store_credit_balance(customer.id) == 0


def test_exchange_keeps_credit_when_new_cheaper(session):
    old = create_product(session, sku="SKU-P8-X3", product_type=ProductType.SERIALIZED, selling_price=15000)
    stock_up_serialized(session, old.id, ["351234567890811"])
    customer = create_customer(session)
    sale = serialized_sale(session, old.id, customer_id=customer.id, price=15000)
    unit = sale.units[0]

    new = create_product(session, sku="SKU-P8-X4", selling_price=10000)
    stock_up(session, new.id, 3)

    returned = ReturnService(session).create_exchange(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1, product_unit_id=unit.id)],
            refund_type=RefundType.EXCHANGE,
            exchange_items=[ExchangeItemData(product_id=new.id, quantity=1, selling_price=10000)],
        )
    )
    session.flush()

    exchange = returned.exchange
    assert round(float(exchange.difference), 2) == -5000
    new_sale = session.query(Sale).order_by(Sale.id.desc()).first()
    methods = {PaymentMethod(p.method) for p in new_sale.payments}
    assert PaymentMethod.STORE_CREDIT in methods
    assert PaymentMethod.CASH not in methods
    assert round(float(new_sale.paid), 2) == 10000
    # Customer keeps the difference as store credit.
    assert CustomerService(session).store_credit_balance(customer.id) == 5000


def test_exchange_rejects_no_new_items(session):
    product = create_product(session)
    stock_up(session, product.id, 3)
    customer = create_customer(session)
    sale = paid_sale(session, product.id, customer_id=customer.id)
    with pytest.raises(ValidationError):
        ReturnService(session).create_exchange(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
                refund_type=RefundType.EXCHANGE,
                exchange_items=[],
            )
        )


def test_exchange_requires_customer_sale(session):
    product = create_product(session)
    stock_up(session, product.id, 3)
    sale = paid_sale(session, product.id)
    with pytest.raises(ValidationError):
        ReturnService(session).create_exchange(
            ReturnData(
                sale_id=sale.id,
                items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
                refund_type=RefundType.EXCHANGE,
                exchange_items=[ExchangeItemData(product_id=product.id, quantity=1)],
            )
        )


# ---- Receivables / history ----
def test_receivables_exclude_fully_returned_sale(session):
    product = create_product(session)
    stock_up(session, product.id, 3)
    customer = create_customer(session)
    service = CustomerService(session)
    sale = credit_sale(session, product.id, customer.id)
    assert service.outstanding(customer.id) == 10000

    ReturnService(session).create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=1)],
            refund_type=RefundType.CASH,
            refund_amount=0,
        )
    )
    session.flush()
    assert round(float(sale.balance), 2) == 0
    assert service.outstanding(customer.id) == 0
    assert service.total_receivables() == 0
    assert service.outstanding_map() == {}


def test_return_numbering_and_history_listing(session):
    product = create_product(session)
    stock_up(session, product.id, 5)
    service = ReturnService(session)
    first = paid_sale(session, product.id, quantity=1)
    second = paid_sale(session, product.id, quantity=1)
    r1 = service.create_return(
        ReturnData(sale_id=first.id, items=[ReturnItemData(sale_item_id=first.items[0].id, quantity=1)])
    )
    r2 = service.create_return(
        ReturnData(sale_id=second.id, items=[ReturnItemData(sale_item_id=second.items[0].id, quantity=1)])
    )
    session.flush()
    assert r2.return_number.endswith(str(int(r1.return_number.rsplit("-", 1)[1]) + 1).zfill(6))
    assert len(service.list_returns()) == 2
    assert service.list_returns(search=r1.return_number)[0].id == r1.id
    assert service.get_return(r1.id).id == r1.id
