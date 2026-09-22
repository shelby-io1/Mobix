"""Phase 11 tests: dashboard KPIs, reports and exporters.

Every report method is verified against hand-computed values from real data
created through the public services (purchases, sales, returns, expenses,
repairs, cash register).

Data created here is never committed, so each test is isolated from the rest
of the suite (verified: no commit -> invisible to new sessions).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from app.models.enums import (
    MovementType,
    ProductType,
    RefundType,
    RepairStatus,
)
from app.services.cash_register_service import CashRegisterService
from app.services.category_service import CategoryService
from app.services.customer_service import CustomerData, CustomerService
from app.services.expense_service import ExpenseData, ExpenseService
from app.services.product_service import ProductData, ProductService
from app.services.purchase_service import (
    PurchaseData,
    PurchaseItemData,
    PurchasePaymentData,
    PurchaseService,
)
from app.services.repair_service import RepairData, RepairService
from app.services.report_service import ReportService
from app.services.return_service import ReturnData, ReturnItemData, ReturnService
from app.services.sale_service import (
    CartItemData,
    SaleData,
    SalePaymentData,
    SaleService,
)
from app.services.supplier_service import SupplierData, SupplierService
from app.utils.report_exporter import (
    build_report_html,
    export_report_excel,
    export_report_pdf,
)


# ---- Helpers ----
def _product(session, sku, cost=6000, price=10000, minimum_stock=0,
             reorder_quantity=0, category_id=None, active=True):
    return ProductService(session).create(
        ProductData(
            sku=sku,
            name=f"{sku} phone",
            selling_price=price,
            cost_price=cost,
            product_type=ProductType.NON_SERIALIZED,
            category_id=category_id,
            minimum_stock=minimum_stock,
            reorder_quantity=reorder_quantity,
            active=active,
        )
    )


def _stock_up(session, product_id, quantity, cost=6000):
    PurchaseService(session).create_purchase(
        PurchaseData(
            supplier_id=None,
            items=[PurchaseItemData(product_id=product_id, quantity=quantity, cost_price=cost)],
        )
    )


def _sell(session, product_id, quantity, price=10000, payments=None,
          customer_id=None, discount=0.0):
    return SaleService(session).create_sale(
        SaleData(
            customer_id=customer_id,
            discount=discount,
            items=[CartItemData(product_id=product_id, quantity=quantity, selling_price=price)],
            payments=payments or [
                SalePaymentData(amount=price * quantity - discount)
            ],
        )
    )


def _cash_return(session, sale, quantity, amount):
    return ReturnService(session).create_return(
        ReturnData(
            sale_id=sale.id,
            items=[ReturnItemData(sale_item_id=sale.items[0].id, quantity=quantity)],
            refund_type=RefundType.CASH,
            refund_amount=amount,
        )
    )


def _customer(session, name="Report Customer", credit_limit=1000000):
    return CustomerService(session).create(
        CustomerData(customer_code=name.upper().replace(" ", "")[:12],
                     name=name, credit_limit=credit_limit)
    )


def _supplier(session, name="Report Supplier"):
    return SupplierService(session).create(
        SupplierData(supplier_code=name.upper().replace(" ", "")[:12], name=name)
    )


def _category(session, name="Report Accessories"):
    return CategoryService(session).create(name)


# ---- Sales report ----
def test_sales_report_basic(session):
    p = _product(session, "RPT-S1")
    _stock_up(session, p.id, 5)
    _sell(session, p.id, 2)
    session.flush()

    report = ReportService(session).sales_report()
    assert report["sales_count"] == 1
    assert report["net_revenue"] == pytest.approx(20000)
    assert report["cogs"] == pytest.approx(12000)
    assert report["gross_profit"] == pytest.approx(8000)
    assert report["avg_sale"] == pytest.approx(20000)
    assert report["total"] == pytest.approx(20000)
    assert report["paid"] == pytest.approx(20000)


def test_sales_report_discount(session):
    p = _product(session, "RPT-S2")
    _stock_up(session, p.id, 5)
    _sell(session, p.id, 2, discount=1000)
    session.flush()

    report = ReportService(session).sales_report()
    assert report["subtotal"] == pytest.approx(20000)
    assert report["discounts"] == pytest.approx(1000)
    assert report["net_revenue"] == pytest.approx(19000)
    assert report["cogs"] == pytest.approx(12000)
    assert report["gross_profit"] == pytest.approx(7000)


def test_sales_report_excludes_voided(session):
    p = _product(session, "RPT-S3")
    _stock_up(session, p.id, 5)
    sale = _sell(session, p.id, 1)
    SaleService(session).void_sale(sale.id, "test void")
    session.flush()

    report = ReportService(session).sales_report()
    assert report["sales_count"] == 0
    assert report["net_revenue"] == pytest.approx(0)
    assert report["gross_profit"] == pytest.approx(0)


def test_sales_report_date_range(session):
    p = _product(session, "RPT-S4")
    _stock_up(session, p.id, 5)
    sale = _sell(session, p.id, 1)
    yesterday = date.today() - timedelta(days=1)
    sale.sale_date = datetime.combine(yesterday, datetime.min.time())
    session.flush()

    service = ReportService(session)
    assert service.sales_report(date.today()).get("sales_count") == 0
    assert service.sales_report(yesterday, date.today())["sales_count"] == 1


def test_refunds_and_returned_cogs(session):
    p = _product(session, "RPT-S5")
    _stock_up(session, p.id, 5)
    sale = _sell(session, p.id, 2)
    _cash_return(session, sale, 1, 10000)
    session.flush()

    service = ReportService(session)
    assert service.refunds_total() == pytest.approx(10000)
    report = service.sales_report()
    assert report["net_revenue"] == pytest.approx(10000)
    assert report["cogs"] == pytest.approx(6000)
    assert report["gross_profit"] == pytest.approx(4000)


def test_sales_by_day(session):
    p = _product(session, "RPT-D1")
    _stock_up(session, p.id, 5)
    _sell(session, p.id, 1)
    session.flush()

    days = ReportService(session).sales_by_day()
    assert days and days[-1]["sales"] == 1
    assert days[-1]["revenue"] == pytest.approx(10000)
    assert days[-1]["profit"] == pytest.approx(4000)


def test_sales_by_product(session):
    p = _product(session, "RPT-P1")
    _stock_up(session, p.id, 5)
    _sell(session, p.id, 3)
    session.flush()

    rows = ReportService(session).sales_by_product()
    row = next(r for r in rows if r["sku"] == "RPT-P1")
    assert row["qty"] == 3
    assert row["revenue"] == pytest.approx(30000)
    assert row["cogs"] == pytest.approx(18000)
    assert row["profit"] == pytest.approx(12000)


def test_sales_by_category(session):
    cat = _category(session, "Phase11 Mobiles")
    p = _product(session, "RPT-C1", category_id=cat.id)
    _stock_up(session, p.id, 5)
    _sell(session, p.id, 2)
    session.flush()

    rows = ReportService(session).sales_by_category()
    row = next(r for r in rows if r["category"] == "Phase11 Mobiles")
    assert row["qty"] == 2
    assert row["revenue"] == pytest.approx(20000)


def test_sales_by_payment_method(session):
    p = _product(session, "RPT-PM1")
    _stock_up(session, p.id, 5)
    _sell(
        session, p.id, 2,
        payments=[
            SalePaymentData(amount=15000, method="CASH"),
            SalePaymentData(amount=5000, method="CARD"),
        ],
    )
    session.flush()

    methods = {m["method"]: m["amount"] for m in
               ReportService(session).sales_by_payment_method()}
    assert methods.get("CASH") == pytest.approx(15000)
    assert methods.get("CARD") == pytest.approx(5000)


def test_top_customers(session):
    customer = _customer(session, "Phase11 Top Buyer")
    p = _product(session, "RPT-TC1")
    _stock_up(session, p.id, 5)
    sale = _sell(session, p.id, 1, customer_id=customer.id, price=12000)
    sale.sale_date = datetime.now()
    session.flush()

    rows = ReportService(session).top_customers()
    row = next(r for r in rows if r["name"] == "Phase11 Top Buyer")
    assert row["sales"] == 1
    assert row["total"] == pytest.approx(12000)
    assert row["outstanding"] == pytest.approx(0)


# ---- Inventory report ----
def test_inventory_report(session):
    p = _product(session, "RPT-INV1", minimum_stock=5)
    _stock_up(session, p.id, 8)
    session.flush()

    service = ReportService(session)
    inv = service.inventory_report()
    assert inv["products"] >= 1
    assert inv["total_units"] == pytest.approx(8)
    assert inv["stock_value_cost"] == pytest.approx(48000)
    assert inv["stock_value_retail"] == pytest.approx(80000)
    assert inv["low_stock"] == 0
    assert inv["out_of_stock"] == 0

    _sell(session, p.id, 5)
    session.flush()
    inv = service.inventory_report()
    assert inv["total_units"] == pytest.approx(3)
    assert inv["low_stock"] == 1


def test_inventory_report_excludes_inactive_products(session):
    active = _product(session, "RPT-INV-ACTIVE", minimum_stock=5)
    _stock_up(session, active.id, 8)
    inactive = _product(session, "RPT-INV-INACTIVE", minimum_stock=5)
    _stock_up(session, inactive.id, 2)
    ProductService(session).deactivate(inactive.id)
    session.flush()

    service = ReportService(session)
    inv = service.inventory_report()
    assert inv["products"] == 1
    assert inv["total_units"] == pytest.approx(8)
    assert inv["low_stock"] == 0
    assert inv["out_of_stock"] == 0

    kpis = service.kpis()
    assert kpis["products"] == 1
    assert kpis["total_units"] == pytest.approx(8)


def test_stock_levels_low_only(session):
    low = _product(session, "RPT-LOW1", minimum_stock=5)
    _stock_up(session, low.id, 3)
    ok = _product(session, "RPT-LOW2", minimum_stock=5)
    _stock_up(session, ok.id, 50)
    session.flush()

    service = ReportService(session)
    all_rows = service.stock_levels()
    skus = {r["sku"] for r in all_rows}
    assert "RPT-LOW1" in skus and "RPT-LOW2" in skus

    low_rows = service.stock_levels(low_only=True)
    low_skus = {r["sku"] for r in low_rows}
    assert "RPT-LOW1" in low_skus
    assert "RPT-LOW2" not in low_skus
    row = next(r for r in low_rows if r["sku"] == "RPT-LOW1")
    assert row["low"] is True
    assert row["value_cost"] == pytest.approx(18000)


def test_inventory_by_category(session):
    cat = _category(session, "Phase11 Inventory")
    p = _product(session, "RPT-IC1", category_id=cat.id)
    _stock_up(session, p.id, 4)
    session.flush()

    rows = ReportService(session).inventory_by_category()
    row = next(r for r in rows if r["category"] == "Phase11 Inventory")
    assert row["units"] == 4
    assert row["value"] == pytest.approx(24000)


def test_stock_movements(session):
    p = _product(session, "RPT-MV1")
    _stock_up(session, p.id, 4)
    _sell(session, p.id, 1)
    session.flush()

    moves = ReportService(session).stock_movements()
    types = {m["movement_type"] for m in moves if m["sku"] == "RPT-MV1"}
    assert "PURCHASE" in types
    assert "SALE" in types
    sale_move = next(m for m in moves if m["sku"] == "RPT-MV1"
                     and m["movement_type"] == "SALE")
    assert sale_move["quantity"] == -1


# ---- Financial report ----
def test_profit_loss(session):
    p = _product(session, "RPT-PL1")
    _stock_up(session, p.id, 5)
    sale = _sell(session, p.id, 2)
    _cash_return(session, sale, 1, 10000)

    ExpenseService(session).create(
        ExpenseData(category="Rent", amount=1500, payment_method="CASH")
    )

    part = _product(session, "RPT-PL2", cost=25000, price=25000)
    _stock_up(session, part.id, 5, cost=25000)
    customer = _customer(session, "Phase11 Repair Owner")
    repair = RepairService(session).create(
        RepairData(customer_id=customer.id, device_name="iPhone 14",
                   problem_description="Screen", estimated_cost=60000)
    )
    service = RepairService(session)
    service.update_details(repair.id, customer_charge=60000, other_costs=10000)
    service.consume_part(repair.id, part.id, 1, 25000)
    for status in (RepairStatus.DIAGNOSING, RepairStatus.IN_REPAIR,
                   RepairStatus.READY, RepairStatus.DELIVERED):
        service.change_status(repair.id, status)
    session.flush()

    pl = ReportService(session).profit_loss()
    assert pl["net_revenue"] == pytest.approx(10000)
    assert pl["cogs"] == pytest.approx(6000)
    assert pl["gross_profit"] == pytest.approx(4000)
    assert pl["refunds"] == pytest.approx(10000)
    assert pl["expenses"] == pytest.approx(1500)
    assert pl["expenses_by_category"]["Rent"] == pytest.approx(1500)
    assert pl["repair_revenue"] == pytest.approx(60000)
    assert pl["repair_profit"] == pytest.approx(25000)
    assert pl["net_profit"] == pytest.approx(17500)


def test_receivables_and_payables(session):
    customer = _customer(session, "Phase11 Creditor")
    p = _product(session, "RPT-REC1")
    _stock_up(session, p.id, 5)
    _sell(session, p.id, 2, customer_id=customer.id,
          payments=[SalePaymentData(amount=5000)])
    session.flush()

    service = ReportService(session)
    recv = service.receivables()
    assert recv["total"] == pytest.approx(15000)
    row = next(c for c in recv["customers"] if c["name"] == "Phase11 Creditor")
    assert row["outstanding"] == pytest.approx(15000)
    assert row["invoices"] == 1

    supplier = _supplier(session, "Phase11 Vendor")
    PurchaseService(session).create_purchase(
        PurchaseData(
            supplier_id=supplier.id,
            items=[PurchaseItemData(product_id=p.id, quantity=10, cost_price=6000)],
            payments=[PurchasePaymentData(amount=50000)],
        )
    )
    session.flush()

    pay = service.payables()
    assert pay["total"] == pytest.approx(10000)
    srow = next(s for s in pay["suppliers"] if s["name"] == "Phase11 Vendor")
    assert srow["outstanding"] == pytest.approx(10000)


def test_customer_supplier_report(session):
    customer = _customer(session, "Phase11 Customer")
    p = _product(session, "RPT-CSR1")
    _stock_up(session, p.id, 5)
    _sell(session, p.id, 1, customer_id=customer.id)
    supplier = _supplier(session, "Phase11 Supplier")
    _stock_up(session, p.id, 3)
    # link a purchase to the supplier
    PurchaseService(session).create_purchase(
        PurchaseData(
            supplier_id=supplier.id,
            items=[PurchaseItemData(product_id=p.id, quantity=2, cost_price=6000)],
            payments=[PurchasePaymentData(amount=12000)],
        )
    )
    session.flush()

    service = ReportService(session)
    customers = service.customer_report()
    assert customers["buyers_in_period"] >= 1
    assert customers["revenue"] == pytest.approx(10000)
    top = next(c for c in customers["top_customers"]
               if c["name"] == "Phase11 Customer")
    assert top["sales"] == 1

    suppliers = service.supplier_report()
    assert suppliers["purchase_count"] >= 1
    assert suppliers["purchase_total"] >= 12000
    st = next(s for s in suppliers["top_suppliers"]
              if s["name"] == "Phase11 Supplier")
    assert st["orders"] == 1
    assert st["total"] == pytest.approx(12000)


def test_repair_report(session):
    part = _product(session, "RPT-RR1", cost=25000, price=25000)
    _stock_up(session, part.id, 5, cost=25000)
    customer = _customer(session, "Phase11 Repair Cust")
    repair = RepairService(session).create(
        RepairData(customer_id=customer.id, device_name="Galaxy S23",
                   problem_description="Broken back", estimated_cost=45000)
    )
    service = RepairService(session)
    service.update_details(repair.id, customer_charge=45000, other_costs=5000)
    service.consume_part(repair.id, part.id, 1, 25000)
    for status in (RepairStatus.DIAGNOSING, RepairStatus.READY,
                   RepairStatus.DELIVERED):
        service.change_status(repair.id, status)
    RepairService(session).create(
        RepairData(customer_id=customer.id, device_name="Pixel 8",
                   problem_description="Battery", estimated_cost=20000)
    )
    session.flush()

    service = ReportService(session)
    report = service.repair_report()
    assert report["total"] == 2
    assert report["delivered"] == 1
    assert report["pending"] == 1
    assert report["revenue"] == pytest.approx(45000)
    assert report["parts_cost"] == pytest.approx(25000)
    assert report["other_costs"] == pytest.approx(5000)
    assert report["profit"] == pytest.approx(15000)
    assert report["by_status"].get("DELIVERED") == 1

    detail = service.repairs_detail()
    assert len(detail) == 1
    assert detail[0]["profit"] == pytest.approx(15000)


# ---- Cash position / KPIs ----
def test_cash_position_reports_open_session(session):
    service = ReportService(session)
    assert service.cash_position() == {"open": False}

    CashRegisterService(session).open_session(opening_cash=50000)
    position = service.cash_position()
    assert position["open"] is True
    assert position["opened_cash"] == pytest.approx(50000)
    assert position["expected_closing"] >= 50000


def test_kpis_today(session):
    p = _product(session, "RPT-KPI1")
    _stock_up(session, p.id, 5)
    _sell(session, p.id, 2)
    ExpenseService(session).create(
        ExpenseData(category="Utilities", amount=300, payment_method="CASH")
    )
    session.flush()

    kpis = ReportService(session).kpis()
    assert kpis["today_sales"] == 1
    assert kpis["today_revenue"] == pytest.approx(20000)
    assert kpis["today_profit"] == pytest.approx(8000)
    assert kpis["today_expenses"] == pytest.approx(300)
    assert kpis["today_refunds"] == pytest.approx(0)
    assert kpis["products"] >= 1
    assert kpis["total_units"] == pytest.approx(3)
    assert kpis["stock_value_cost"] == pytest.approx(18000)
    assert kpis["customers"] == 0
    assert kpis["suppliers"] == 0


# ---- Exporters ----
def test_export_pdf_writes_file(tmp_path):
    title = "Phase 11 Sales Report"
    columns = ["Date", "Product", "Qty", "Total"]
    rows = [["2026-08-09", "Galaxy S23", 2, 200000], ["2026-08-09", "iPhone 14", 1, 150000]]
    path = export_report_pdf(title, columns, rows, str(tmp_path), "sales_phase11",
                             shop_name="Mobix")
    assert path.exists()
    assert path.stat().st_size > 500
    assert path.suffix == ".pdf"


def test_export_excel_writes_file(tmp_path):
    columns = ["SKU", "Name", "Qty", "Value"]
    rows = [["RPT-EX1", "Case", 3, 18000], ["RPT-EX2", "Screen", 1, 25000]]
    path = export_report_excel("Inventory", columns, rows, str(tmp_path),
                               "inventory_phase11")
    assert path.exists()
    assert path.stat().st_size > 500
    assert path.suffix == ".xlsx"


def test_export_html_builds_string(session):
    _product(session, "RPT-HTML1")
    session.flush()
    html = build_report_html("Stock", ["SKU"], [["RPT-HTML1"]])
    assert "<table" in html
    assert "RPT-HTML1" in html
