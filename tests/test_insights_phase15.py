"""Phase 15 tests: offline intelligence (reorder, slow movers, trends, customers)."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.exceptions import PermissionDeniedError
from app.core.security import hash_password
from app.models.role import Role
from app.models.user import User
from app.services.customer_service import CustomerData, CustomerService
from app.services.insights_service import InsightsService
from app.services.initialization_service import InitializationService
from app.services.product_service import ProductData, ProductService
from app.services.purchase_service import PurchaseData, PurchaseItemData, PurchaseService
from app.services.sale_service import CartItemData, SaleData, SalePaymentData, SaleService
from app.services.settings_service import SettingsService
from app.services.user_service import UserData, UserService


def _make_user(session, username: str, role_name: str) -> User:
    owner = InitializationService(session).create_owner(
        f"{username}_boss", hash_password("boss1234"), "Boss"
    )
    role = session.scalar(select(Role).where(Role.name == role_name))
    user = UserService(session, owner).create(
        UserData(username, role_name, role.id, password="abc123")
    )
    session.flush()
    return user


def _product(session, sku: str, name: str, price=1000, cost=600,
             minimum=0, reorder=0):
    product = ProductService(session).create(
        ProductData(
            sku=sku,
            name=name,
            selling_price=price,
            cost_price=cost,
            minimum_stock=minimum,
            reorder_quantity=reorder,
        )
    )
    session.flush()
    return product


def _stock(session, product_id: int, quantity: int) -> None:
    PurchaseService(session).create_purchase(
        PurchaseData(
            supplier_id=None,
            items=[
                PurchaseItemData(
                    product_id=product_id, quantity=quantity, cost_price=600
                )
            ],
        )
    )
    session.flush()


def _sell(session, product_id: int, quantity: int,
          customer_id: int | None = None, sale_date: datetime | None = None,
          price=1000):
    sale = SaleService(session).create_sale(
        SaleData(
            items=[CartItemData(product_id=product_id, quantity=quantity)],
            payments=[SalePaymentData(amount=quantity * price)],
            customer_id=customer_id,
            sale_date=sale_date,
        )
    )
    session.flush()
    return sale


def _customer(session, code: str, name: str):
    customer = CustomerService(session).create(
        CustomerData(customer_code=code, name=name, phone="0300-0000000")
    )
    session.flush()
    return customer


def _days_ago(days: int) -> datetime:
    return datetime.now() - timedelta(days=days)


# ---- Reorder suggestions -------------------------------------------------------


def test_reorder_suggests_depleted_and_below_minimum(session):
    fast = _product(session, "P15-FAST", "Fast Mover")
    _stock(session, fast.id, 4)
    _sell(session, fast.id, 4, sale_date=_days_ago(3))

    below = _product(session, "P15-BELOW", "Below Minimum", minimum=10)
    _stock(session, below.id, 5)

    slow = _product(session, "P15-SLOW", "Slow Mover")
    _stock(session, slow.id, 50)

    healthy = _product(session, "P15-HEALTHY", "Healthy")
    _stock(session, healthy.id, 30)
    _sell(session, healthy.id, 5, sale_date=_days_ago(5))

    suggestions = InsightsService(session).reorder_suggestions()
    skus = {row["sku"] for row in suggestions}
    assert "P15-FAST" in skus
    assert "P15-BELOW" in skus
    assert "P15-SLOW" not in skus
    assert "P15-HEALTHY" not in skus

    fast_row = next(row for row in suggestions if row["sku"] == "P15-FAST")
    assert fast_row["suggested_qty"] >= 1
    assert fast_row["days_of_stock"] == 0
    below_row = next(row for row in suggestions if row["sku"] == "P15-BELOW")
    assert below_row["reason"] == "below minimum stock"

    assert suggestions[0]["sku"] == "P15-BELOW"


def test_reorder_respects_reorder_quantity(session):
    product = _product(session, "P15-REORDER", "Has Reorder Qty", reorder=25)
    _stock(session, product.id, 3)
    _sell(session, product.id, 3, sale_date=_days_ago(1))
    row = InsightsService(session).reorder_suggestions()[0]
    assert row["suggested_qty"] >= 25


def test_reorder_empty_with_no_data(session):
    product = _product(session, "P15-ONLY", "Only Product")
    _stock(session, product.id, 10)
    assert InsightsService(session).reorder_suggestions() == []


# ---- Slow movers -----------------------------------------------------------------


def test_slow_movers_flag_unsold_stock(session):
    mover = _product(session, "P15-MOVER", "Mover", cost=800)
    _stock(session, mover.id, 4)

    moved = _product(session, "P15-MOVED", "Recently Sold")
    _stock(session, moved.id, 4)
    _sell(session, moved.id, 1, sale_date=_days_ago(5))

    empty = _product(session, "P15-EMPTY", "Out of Stock")
    _stock(session, empty.id, 1)
    _sell(session, empty.id, 1, sale_date=_days_ago(2))

    rows = InsightsService(session).slow_movers()
    skus = {row["sku"] for row in rows}
    assert "P15-MOVER" in skus
    assert "P15-MOVED" not in skus
    assert "P15-EMPTY" not in skus
    row = next(r for r in rows if r["sku"] == "P15-MOVER")
    assert row["stock_value"] == 3200.0


# ---- Product trends ---------------------------------------------------------------


def test_top_products_show_trend(session):
    up = _product(session, "P15-TRENDUP", "Trend Up")
    _stock(session, up.id, 10)
    _sell(session, up.id, 3, sale_date=_days_ago(1))
    _sell(session, up.id, 1, sale_date=_days_ago(40))

    new = _product(session, "P15-TRENDNEW", "Trend New")
    _stock(session, new.id, 10)
    _sell(session, new.id, 2, sale_date=_days_ago(1))

    rows = {row["sku"]: row for row in InsightsService(session).top_products()}
    assert "P15-TRENDUP" in rows and "P15-TRENDNEW" in rows
    assert rows["P15-TRENDUP"]["change_pct"] == 200.0
    assert rows["P15-TRENDUP"]["prev_qty"] == 1
    assert rows["P15-TRENDNEW"]["change_pct"] is None
    assert rows["P15-TRENDUP"]["revenue"] == 3000.0


# ---- Customer insights ------------------------------------------------------------


def test_customer_insights_repeat_and_at_risk(session):
    loyal = _customer(session, "P15-LOYAL", "Loyal")
    lo1 = _product(session, "P15-LO1", "L1", price=500)
    _stock(session, lo1.id, 5)
    _sell(session, lo1.id, 1, customer_id=loyal.id, sale_date=_days_ago(1), price=500)
    lo2 = _product(session, "P15-LO2", "L2", price=500)
    _stock(session, lo2.id, 5)
    _sell(session, lo2.id, 1, customer_id=loyal.id, sale_date=_days_ago(3), price=500)

    gone = _customer(session, "P15-GONE", "Gone Away")
    go1 = _product(session, "P15-GO1", "G1", price=700)
    _stock(session, go1.id, 5)
    _sell(session, go1.id, 1, customer_id=gone.id, sale_date=_days_ago(70), price=700)

    active = _customer(session, "P15-ACTIVE", "Active")
    ac1 = _product(session, "P15-AC1", "A1", price=900)
    _stock(session, ac1.id, 5)
    _sell(session, ac1.id, 1, customer_id=active.id, sale_date=_days_ago(1), price=900)

    _customer(session, "P15-NEVER", "Never Bought")

    data = InsightsService(session).customer_insights()
    assert data["total_customers"] == 4
    assert data["buyers"] == 3
    assert data["repeat_customers"] == 1
    assert data["sales_count"] == 4
    assert data["average_order_value"] == 650.0
    at_risk = [row["customer_id"] for row in data["at_risk_customers"]]
    assert gone.id in at_risk
    assert loyal.id not in at_risk and active.id not in at_risk


# ---- Smart alerts -------------------------------------------------------------


def test_generate_smart_alerts_creates_and_dedupes(session):
    product = _product(session, "P15-ALERT", "Needs Restock")
    _stock(session, product.id, 2)
    _sell(session, product.id, 2, sale_date=_days_ago(1))

    service = InsightsService(session)
    first = service.generate_smart_alerts()
    assert any(n.notification_type == "REORDER" for n in first)

    second = service.generate_smart_alerts()
    assert second == []


def test_smart_alerts_respect_low_stock_setting(session):
    SettingsService(session).set("low_stock_alert", "0", category="inventory")
    product = _product(session, "P15-ALERTOFF", "Restock Hidden")
    _stock(session, product.id, 2)
    _sell(session, product.id, 2, sale_date=_days_ago(1))

    created = InsightsService(session).generate_smart_alerts()
    assert not any(n.notification_type == "REORDER" for n in created)


# ---- Permissions -------------------------------------------------------------


def test_cashier_cannot_view_insights(session):
    cashier = _make_user(session, "p15_cash", "Cashier")
    with pytest.raises(PermissionDeniedError):
        InsightsService(session, cashier).reorder_suggestions()


def test_manager_can_view_insights(session):
    manager = _make_user(session, "p15_mgr", "Manager")
    assert InsightsService(session, manager).reorder_suggestions() == []


# ---- UI (offscreen) ----------------------------------------------------------


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def _build_page(session, role_name: str):
    from app.ui.pages.insights import InsightsPage

    user = _make_user(session, f"p15_ui_{role_name.lower()}", role_name)
    session.commit()
    return InsightsPage(current_user=user)


def test_insights_page_builds_for_owner(session, qapp):
    page = _build_page(session, "Owner")
    assert page.tabs.count() == 3
    assert page.can_view is True


def test_insights_page_readonly_for_cashier(session, qapp):
    page = _build_page(session, "Cashier")
    assert page.can_view is False
    assert not page.restock_tab.isEnabled()
