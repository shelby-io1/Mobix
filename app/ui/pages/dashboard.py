"""Dashboard page: real KPIs computed from the database."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select

from ...core.database import create_session
from ...models.enums import SaleStatus
from ...models.inventory import Inventory
from ...models.product import Product
from ...models.sale import Sale
from ...repositories.customer_repository import CustomerRepository
from ...services.settings_service import SettingsService
from ...utils.formatters import format_int, format_money
from ..components.cards import EmptyState, StatCard
from .base import BasePage


class DashboardPage(BasePage):
    def __init__(self, parent=None):
        super().__init__(
            "Dashboard",
            "Real-time overview from the database.",
            parent=parent,
        )

        cards_row = self._make_cards_row()
        self.content_layout.addLayout(cards_row)

        self.alert_host = EmptyState("No alerts", "All good — no alerts right now.")
        self.alert_host.hide()
        self.content_layout.addWidget(self.alert_host)

        self.shop_label = None
        self._add_shop_info()

    def _make_cards_row(self):
        from PySide6.QtWidgets import QHBoxLayout

        row = QHBoxLayout()
        row.setSpacing(16)
        self.card_products = StatCard("Products")
        self.card_customers = StatCard("Customers")
        self.card_low_stock = StatCard("Low stock")
        self.card_today_sales = StatCard("Today's sales")
        self.card_today_value = StatCard("Today's value")
        for card in (
            self.card_products,
            self.card_customers,
            self.card_low_stock,
            self.card_today_sales,
            self.card_today_value,
        ):
            row.addWidget(card)
        row.addStretch(1)
        return row

    def _add_shop_info(self) -> None:
        session = create_session()
        try:
            settings = SettingsService(session)
            shop = settings.get("shop_name", "Mobix")
        finally:
            session.close()
        self.shop_label = EmptyState(
            shop,
            "Configure shop details, currency and invoices in Settings.",
        )
        self.content_layout.addWidget(self.shop_label)

    def _refresh(self) -> None:
        session = create_session()
        try:
            settings = SettingsService(session)
            symbol = settings.get("currency_symbol", "Rs.")

            products = session.scalar(select(func.count()).select_from(Product)) or 0
            customers = CustomerRepository(session).count()

            low_stock = session.scalar(
                select(func.count())
                .select_from(Inventory)
                .join(Product, Product.id == Inventory.product_id)
                .where(Inventory.quantity <= Product.minimum_stock)
            ) or 0

            start = datetime.combine(datetime.today().date(), datetime.min.time())
            end = datetime.combine(datetime.today().date(), datetime.max.time())
            sales = session.scalars(
                select(Sale).where(
                    Sale.sale_date >= start,
                    Sale.sale_date <= end,
                    Sale.status != SaleStatus.VOIDED,
                )
            ).all()
            today_value = sum(float(s.total or 0) for s in sales)

            self.card_products.set_value(format_int(products))
            self.card_customers.set_value(format_int(customers))
            self.card_low_stock.set_value(format_int(low_stock))
            self.card_today_sales.set_value(format_int(len(sales)))
            self.card_today_value.set_value(format_money(today_value, symbol))
        finally:
            session.close()

    def on_show(self) -> None:
        self._refresh()
