"""Intelligence page: demand-driven restocking, product trends and
customer insights computed from local data."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...services.insights_service import InsightsService
from ...services.settings_service import SettingsService
from ...utils.formatters import format_date, format_int, format_money
from ..components.cards import StatCard
from ..dialogs.base import show_error, show_info
from .base import BasePage


def _make_table(columns: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return table


def _cell(text: str, align_right: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    flags = Qt.AlignmentFlag.AlignVCenter
    flags |= Qt.AlignmentFlag.AlignRight if align_right else Qt.AlignmentFlag.AlignLeft
    item.setTextAlignment(flags)
    return item


def _fill(table: QTableWidget, rows: list[list], right_aligned: list[int]) -> None:
    table.setRowCount(len(rows))
    for row_index, row in enumerate(rows):
        for col_index, value in enumerate(row):
            table.setItem(
                row_index,
                col_index,
                _cell(str(value), col_index in right_aligned),
            )


def _section_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("cardTitle")
    return label


class InsightsPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Intelligence",
            "Restocking advice, product trends and customer insights — all "
            "computed offline from your local records.",
            parent=parent,
            current_user=current_user,
        )
        self.session = create_session()
        self.service = InsightsService(self.session, self.current_user)
        self.can_view = self.service.has_permission("REPORTS_VIEW")
        self.symbol = SettingsService(self.session, self.current_user).get(
            "currency_symbol", "Rs."
        )

        self.tabs = QTabWidget()
        self.content_layout.addWidget(self.tabs)
        self.tabs.addTab(self._build_restock_tab(), "Restock")
        self.tabs.addTab(self._build_products_tab(), "Product insights")
        self.tabs.addTab(self._build_customers_tab(), "Customers")

        if not self.can_view:
            for tab in (self.restock_tab, self.products_tab, self.customers_tab):
                tab.setEnabled(False)
            note = QLabel(
                "Insights require the 'View reports' permission (Owner or Manager)."
            )
            note.setObjectName("cardTitle")
            note.setWordWrap(True)
            self.content_layout.addWidget(note)

        self._refresh()

    # ---- Tabs ---------------------------------------------------------------
    def _build_restock_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        toolbar = QHBoxLayout()
        self.restock_summary = QLabel()
        self.restock_summary.setObjectName("cardTitle")
        self.alerts_btn = QPushButton("Generate restock alerts")
        self.alerts_btn.setProperty("class", "primary")
        self.alerts_btn.clicked.connect(self._generate_alerts)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self._refresh)
        toolbar.addWidget(self.restock_summary, 1)
        toolbar.addWidget(self.refresh_btn)
        toolbar.addWidget(self.alerts_btn)
        layout.addLayout(toolbar)

        self.restock_table = _make_table(
            ["SKU", "Product", "Category", "On hand", "Min", "Daily demand",
             "Days of stock", "Suggested qty", "Reason"]
        )
        layout.addWidget(self.restock_table, 1)
        self.restock_tab = tab
        return tab

    def _build_products_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        layout.addWidget(_section_label("Top sellers — last 30 days vs previous 30"))
        self.top_table = _make_table(
            ["SKU", "Product", "Category", "Qty sold", "Prev period", "Change", "Revenue"]
        )
        layout.addWidget(self.top_table, 1)

        layout.addWidget(_section_label("Slow movers — in stock, no sales in 90 days"))
        self.slow_table = _make_table(
            ["SKU", "Product", "Category", "On hand", "Stock value", "Last sold"]
        )
        layout.addWidget(self.slow_table, 1)
        self.products_tab = tab
        return tab

    def _build_customers_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        self.card_customers = StatCard("Customers")
        self.card_buyers = StatCard("Buyers")
        self.card_repeat = StatCard("Repeat rate")
        self.card_aov = StatCard("Average order")
        row = QHBoxLayout()
        row.setSpacing(16)
        for card in (self.card_customers, self.card_buyers, self.card_repeat, self.card_aov):
            row.addWidget(card, 1)
        layout.addLayout(row)

        tables_row = QHBoxLayout()
        tables_row.setSpacing(16)

        all_col = QVBoxLayout()
        all_col.addWidget(_section_label("All customers"))
        self.all_customers_table = _make_table(
            ["Customer", "Phone", "Purchases", "Last purchase"]
        )
        all_col.addWidget(self.all_customers_table)
        tables_row.addLayout(all_col, 2)

        risk_col = QVBoxLayout()
        risk_col.addWidget(_section_label("At risk — no purchase in 60 days"))
        self.at_risk_table = _make_table(
            ["Customer", "Phone", "Purchases", "Last purchase"]
        )
        risk_col.addWidget(self.at_risk_table)
        tables_row.addLayout(risk_col, 1)

        layout.addLayout(tables_row, 1)
        self.customers_tab = tab
        return tab

    # ---- Data ---------------------------------------------------------------
    def _refresh(self) -> None:
        if not self.can_view:
            return
        try:
            self._load_restock()
            self._load_products()
            self._load_customers()
        except MobixError as exc:
            show_error(self, "Insights failed", str(exc))

    def _load_restock(self) -> None:
        rows = self.service.reorder_suggestions()
        _fill(
            self.restock_table,
            [
                [
                    row["sku"],
                    row["name"],
                    row["category"],
                    format_int(row["on_hand"]),
                    format_int(row["minimum"]),
                    f"{row['daily_demand']:.2f}",
                    "-" if row["days_of_stock"] is None else f"{row['days_of_stock']:.1f}",
                    format_int(row["suggested_qty"]),
                    row["reason"],
                ]
                for row in rows
            ],
            right_aligned=[3, 4, 5, 6, 7],
        )
        self.restock_summary.setText(
            f"{len(rows)} product(s) need restocking."
        )

    def _load_products(self) -> None:
        top = self.service.top_products()
        _fill(
            self.top_table,
            [
                [
                    row["sku"],
                    row["name"],
                    row["category"],
                    format_int(row["qty"]),
                    format_int(row["prev_qty"]),
                    "new" if row["change_pct"] is None else f"{row['change_pct']:+.1f}%",
                    format_money(row["revenue"], self.symbol),
                ]
                for row in top
            ],
            right_aligned=[3, 4, 5, 6],
        )
        slow = self.service.slow_movers()
        _fill(
            self.slow_table,
            [
                [
                    row["sku"],
                    row["name"],
                    row["category"],
                    format_int(row["on_hand"]),
                    format_money(row["stock_value"], self.symbol),
                    format_date(row["last_sold"]),
                ]
                for row in slow
            ],
            right_aligned=[3, 4],
        )

    def _load_customers(self) -> None:
        data = self.service.customer_insights()
        self.card_customers.set_value(format_int(data["total_customers"]))
        self.card_buyers.set_value(format_int(data["buyers"]))
        self.card_repeat.set_value(f"{data['repeat_rate']:.1f}%")
        self.card_repeat.set_caption(
            f"{data['repeat_customers']} repeat customer(s)"
        )
        self.card_aov.set_value(format_money(data["average_order_value"], self.symbol))
        _fill(
            self.all_customers_table,
            [
                [
                    row["name"],
                    row["phone"],
                    format_int(row["purchases"]),
                    format_date(row["last_purchase"]),
                ]
                for row in data["all_customers"]
            ],
            right_aligned=[2],
        )
        _fill(
            self.at_risk_table,
            [
                [
                    row["name"],
                    row["phone"],
                    format_int(row["purchases"]),
                    format_date(row["last_purchase"]),
                ]
                for row in data["at_risk_customers"]
            ],
            right_aligned=[2],
        )

    # ---- Actions ------------------------------------------------------------
    def _generate_alerts(self) -> None:
        try:
            created = self.service.generate_smart_alerts()
            self.session.commit()
            if created:
                self._notify(f"{len(created)} alert(s) created")
            else:
                show_info(self, "No new alerts", "No new restock or slow-mover alerts.")
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Alerts failed", str(exc))

    def on_show(self) -> None:
        self._refresh()

    def _notify(self, message: str) -> None:
        window = self.window()
        if hasattr(window, "notify"):
            window.notify(message)
