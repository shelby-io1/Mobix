"""Reports page: sales, inventory, financial, customer, supplier and repair
reports with date filters and PDF / Excel / print export.
"""

from __future__ import annotations

from datetime import date, datetime, time

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDateEdit,
    QGridLayout,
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
from ...services.report_service import ReportService
from ...services.settings_service import SettingsService
from ...utils.formatters import format_int, format_money
from ...utils.report_exporter import (
    export_report_pdf,
    report_shop_name,
)
from ..components.cards import StatCard
from ..dialogs.base import show_error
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
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return table


def _cell(text: str, align_right: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    flags = Qt.AlignmentFlag.AlignVCenter
    flags |= Qt.AlignmentFlag.AlignRight if align_right else Qt.AlignmentFlag.AlignLeft
    item.setTextAlignment(flags)
    return item


def _fill(table: QTableWidget, rows: list[list], right_aligned: list[int] | None = None) -> None:
    right_aligned = right_aligned or []
    table.setRowCount(len(rows))
    for row_index, row in enumerate(rows):
        for col_index, value in enumerate(row):
            text = value if isinstance(value, str) else _format_value(value)
            table.setItem(
                row_index,
                col_index,
                _cell(text, col_index in right_aligned),
            )


def _format_value(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, datetime):
        return value.strftime("%d %b %Y %H:%M")
    if hasattr(value, "strftime"):
        return value.strftime("%d %b %Y")
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value)


class _ReportTab(QWidget):
    """Shared tab layout: date range, summary cards, table(s), export bar."""

    def __init__(
        self,
        title: str,
        session,
        columns: list[str],
        show_range: bool = True,
        right_aligned: list[int] | None = None,
        parent=None,
        current_user=None,
    ):
        super().__init__(parent)
        self.title = title
        self.session = session
        self.service = ReportService(session, current_user)
        self.columns = columns
        self.right_aligned = right_aligned or []
        self._cards: list[tuple[str, str]] = []  # (key, label)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        if show_range:
            toolbar = QHBoxLayout()
            toolbar.setSpacing(6)
            self.from_edit = QDateEdit()
            self.from_edit.setCalendarPopup(True)
            self.to_edit = QDateEdit()
            self.to_edit.setCalendarPopup(True)
            today = QDate.currentDate()
            self.to_edit.setDate(today)
            self.from_edit.setDate(QDate(today.year(), today.month(), 1))
            today_btn = QPushButton("Today")
            month_btn = QPushButton("This month")
            year_btn = QPushButton("This year")
            all_btn = QPushButton("All time")
            refresh_btn = QPushButton("Refresh")
            refresh_btn.setProperty("class", "primary")
            for btn, min_width in (
                (today_btn, 80),
                (month_btn, 108),
                (year_btn, 92),
                (all_btn, 80),
                (refresh_btn, 92),
            ):
                btn.setProperty("compact", "true")
                btn.setMinimumWidth(min_width)
            self.from_edit.setProperty("compact", "true")
            self.to_edit.setProperty("compact", "true")
            self.from_edit.setMinimumWidth(104)
            self.to_edit.setMinimumWidth(104)
            for btn, handler in (
                (today_btn, self._today),
                (month_btn, self._this_month),
                (year_btn, self._this_year),
                (all_btn, self._all_time),
                (refresh_btn, self.refresh),
            ):
                btn.clicked.connect(handler)
                toolbar.addWidget(btn)
            toolbar.addStretch(1)
            toolbar.addWidget(QLabel("From"))
            toolbar.addWidget(self.from_edit)
            toolbar.addWidget(QLabel("To"))
            toolbar.addWidget(self.to_edit)
            layout.addLayout(toolbar)

        self.cards_host = QGridLayout()
        self.cards_host.setHorizontalSpacing(12)
        self.cards_host.setVerticalSpacing(12)
        layout.addLayout(self.cards_host)

        self.extra_host = QVBoxLayout()
        layout.addLayout(self.extra_host)

        self.table = _make_table(columns)
        layout.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.print_btn = QPushButton("Print")
        self.print_btn.clicked.connect(self._print)
        buttons.addWidget(self.print_btn)
        layout.addLayout(buttons)

        self._create_extra()
        self.refresh()

    def _create_extra(self) -> None:
        """Subclasses build additional controls/tables here (before refresh)."""

    # ---- Date helpers ----
    def _range(self) -> tuple[datetime | None, datetime | None]:
        if not hasattr(self, "from_edit"):
            return None, None
        start = self.from_edit.date().toPython()
        end = self.to_edit.date().toPython()
        return (
            datetime.combine(start, time.min),
            datetime.combine(end, time.max),
        )

    def _today(self):
        today = QDate.currentDate()
        self.from_edit.setDate(today)
        self.to_edit.setDate(today)
        self.refresh()

    def _this_month(self):
        today = QDate.currentDate()
        self.to_edit.setDate(today)
        self.from_edit.setDate(QDate(today.year(), today.month(), 1))
        self.refresh()

    def _this_year(self):
        today = QDate.currentDate()
        self.to_edit.setDate(today)
        self.from_edit.setDate(QDate(today.year(), 1, 1))
        self.refresh()

    def _all_time(self):
        self.from_edit.setDate(QDate(1970, 1, 1))
        self.to_edit.setDate(QDate(9999, 12, 31))
        self.refresh()

    # ---- Export ----
    def _print(self):
        import subprocess
        import sys

        rows = self.export_rows()
        try:
            path = export_report_pdf(
                f"{self.title} Report",
                self.columns,
                rows,
                shop_name=report_shop_name(self.session),
            )
        except Exception as exc:
            show_error(self, "Export failed", str(exc))
            return
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", str(path)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError:
            pass

    def export_rows(self) -> list[list]:
        rows = []
        for row in range(self.table.rowCount()):
            rows.append([self.table.item(row, col).text() if self.table.item(row, col) else "" for col in range(self.table.columnCount())])
        return rows

    # ---- Cards ----
    def set_cards(self, cards: list[tuple[str, str]]) -> None:
        self._cards = cards
        while self.cards_host.count() > 0:
            item = self.cards_host.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        cards_per_row = 4
        for index, (key, label) in enumerate(cards):
            card = StatCard(label, "-")
            card.setObjectName("statCard")
            row, col = divmod(index, cards_per_row)
            self.cards_host.addWidget(card, row, col)
            setattr(self, f"card_{key}", card)
        for col in range(cards_per_row):
            self.cards_host.setColumnStretch(col, 1)

    def update_cards(self, values: dict[str, str]) -> None:
        for key, _label in self._cards:
            card = getattr(self, f"card_{key}", None)
            if card is not None:
                card.set_value(values.get(key, "-"))

    def money(self, amount) -> str:
        return format_money(amount)

    def integer(self, value) -> str:
        return format_int(value)

    # ---- Overridable ----
    def refresh(self) -> None:
        self.build()

    def build(self) -> None:
        raise NotImplementedError

    def on_show(self) -> None:
        self.refresh()


class SalesTab(_ReportTab):
    def __init__(self, session, parent=None, current_user=None):
        super().__init__(
            "Sales",
            session,
            ["Date", "Sales", "Revenue", "Profit"],
            right_aligned=[1, 2, 3],
            parent=parent,
            current_user=current_user,
        )

    def build(self) -> None:
        start, end = self._range()
        summary = self.service.sales_report(start, end)
        daily = self.service.sales_by_day(start, end)
        self.set_cards(
            [
                ("sales", "Sales"),
                ("revenue", "Net revenue"),
                ("discounts", "Discounts"),
                ("tax", "Tax"),
                ("credits", "Receivables"),
                ("cogs", "Cost of goods"),
                ("profit", "Gross profit"),
                ("avg", "Average sale"),
            ]
        )
        self.update_cards(
            {
                "sales": self.integer(summary["sales_count"]),
                "revenue": self.money(summary["net_revenue"]),
                "discounts": self.money(summary["discounts"]),
                "tax": self.money(summary["tax"]),
                "credits": self.money(summary["credits"]),
                "cogs": self.money(summary["cogs"]),
                "profit": self.money(summary["gross_profit"]),
                "avg": self.money(summary["avg_sale"]),
            }
        )
        _fill(
            self.table,
            [
                [row["date"], self.integer(row["sales"]), f"{row['revenue']:,.2f}", f"{row['profit']:,.2f}"]
                for row in daily
            ],
            right_aligned=[1, 2, 3],
        )
        self.export_rows_ = [
            [row["date"], row["sales"], row["revenue"], row["profit"]]
            for row in daily
        ]

    def export_rows(self) -> list[list]:
        return getattr(self, "export_rows_", [])


class InventoryTab(_ReportTab):
    def __init__(self, session, parent=None, current_user=None):
        super().__init__(
            "Inventory",
            session,
            ["SKU", "Product", "Category", "On hand", "Min", "Reorder", "Value (cost)", "Value (retail)"],
            show_range=False,
            right_aligned=[3, 4, 5, 6, 7],
            parent=parent,
            current_user=current_user,
        )
    def _create_extra(self) -> None:
        self.low_check = QCheckBox("Low stock only")
        self.low_check.stateChanged.connect(self.refresh)
        self.low_check.setChecked(False)
        row = QHBoxLayout()
        row.addWidget(self.low_check)
        row.addStretch(1)
        self.extra_host.addLayout(row)

    def build(self) -> None:
        summary = self.service.inventory_report()
        levels = self.service.stock_levels(low_only=self.low_check.isChecked())
        self.set_cards(
            [
                ("products", "Products"),
                ("units", "Units on hand"),
                ("value_cost", "Stock value (cost)"),
                ("value_retail", "Stock value (retail)"),
                ("low", "Low stock"),
                ("out", "Out of stock"),
            ]
        )
        self.update_cards(
            {
                "products": self.integer(summary["products"]),
                "units": self.integer(summary["total_units"]),
                "value_cost": self.money(summary["stock_value_cost"]),
                "value_retail": self.money(summary["stock_value_retail"]),
                "low": self.integer(summary["low_stock"]),
                "out": self.integer(summary["out_of_stock"]),
            }
        )
        _fill(
            self.table,
            [
                [
                    row["sku"],
                    row["name"],
                    row["category"],
                    self.integer(row["quantity"]),
                    self.integer(row["minimum"]),
                    self.integer(row["reorder"]),
                    f"{row['value_cost']:,.2f}",
                    f"{row['value_retail']:,.2f}",
                ]
                for row in levels
            ],
            right_aligned=[3, 4, 5, 6, 7],
        )
        self.export_rows_ = [
            [row["sku"], row["name"], row["category"], row["quantity"], row["minimum"], row["reorder"], row["value_cost"], row["value_retail"]]
            for row in levels
        ]

    def export_rows(self) -> list[list]:
        return getattr(self, "export_rows_", [])


class FinancialTab(_ReportTab):
    def __init__(self, session, parent=None, current_user=None):
        super().__init__(
            "Financial",
            session,
            ["Item", "Amount"],
            right_aligned=[1],
            parent=parent,
            current_user=current_user,
        )

    def _create_extra(self) -> None:
        self.extra_host.addWidget(QLabel("Profit & Loss"))
        self.extra_host.addWidget(self.table)
        self.receivables_table = _make_table(["Customer", "Invoices", "Outstanding"])
        self.payables_table = _make_table(["Supplier", "Orders", "Outstanding"])
        self.cash_label = QLabel()
        self.cash_label.setObjectName("cardTitle")
        self.extra_host.addWidget(self.cash_label)
        self.extra_host.addWidget(QLabel("Receivables"))
        self.extra_host.addWidget(self.receivables_table)
        self.extra_host.addWidget(QLabel("Payables"))
        self.extra_host.addWidget(self.payables_table)

    def build(self) -> None:
        start, end = self._range()
        pl = self.service.profit_loss(start, end)
        receivables = self.service.receivables()
        payables = self.service.payables()
        cash = self.service.cash_position()

        self.set_cards(
            [
                ("revenue", "Net revenue"),
                ("gross", "Gross profit"),
                ("expenses", "Expenses"),
                ("net", "Net profit"),
                ("receivables", "Receivables"),
                ("payables", "Payables"),
            ]
        )
        self.update_cards(
            {
                "revenue": self.money(pl["net_revenue"]),
                "gross": self.money(pl["gross_profit"]),
                "expenses": self.money(pl["expenses"]),
                "net": self.money(pl["net_profit"]),
                "receivables": self.money(receivables["total"]),
                "payables": self.money(payables["total"]),
            }
        )
        rows = [
            ["Net revenue (net of discounts)", f"{pl['net_revenue']:,.2f}"],
            ["Tax collected", f"{pl['tax']:,.2f}"],
            ["Cost of goods sold", f"-{pl['cogs']:,.2f}"],
            ["Gross profit", f"{pl['gross_profit']:,.2f}"],
            ["Refunds issued", f"-{pl['refunds']:,.2f}"],
            ["Operating expenses", f"-{pl['expenses']:,.2f}"],
            ["Repair income", f"{pl['repair_revenue']:,.2f}"],
            ["Repair profit", f"{pl['repair_profit']:,.2f}"],
            ["Net profit", f"{pl['net_profit']:,.2f}"],
        ]
        _fill(self.table, rows, right_aligned=[1])
        self.export_rows_ = rows

        _fill(
            self.receivables_table,
            [[r["name"], self.integer(r["invoices"]), f"{r['outstanding']:,.2f}"] for r in receivables["customers"]],
            right_aligned=[1, 2],
        )
        _fill(
            self.payables_table,
            [[r["name"], self.integer(r["orders"]), f"{r['outstanding']:,.2f}"] for r in payables["suppliers"]],
            right_aligned=[1, 2],
        )
        if cash["open"]:
            self.cash_label.setText(
                f"Cash register OPEN | Opening {self.money(cash['opened_cash'])} "
                f"| Expected closing {self.money(cash['expected_closing'])}"
            )
        else:
            self.cash_label.setText("Cash register is currently closed.")

    def export_rows(self) -> list[list]:
        return getattr(self, "export_rows_", [])


class CustomersTab(_ReportTab):
    def __init__(self, session, parent=None, current_user=None):
        super().__init__(
            "Customers",
            session,
            ["Customer", "Sales", "Total", "Outstanding"],
            right_aligned=[1, 2, 3],
            parent=parent,
            current_user=current_user,
        )

    def _create_extra(self) -> None:
        self.extra_host.addWidget(QLabel("Outstanding balances"))
        self.balances_table = _make_table(["Customer", "Invoices", "Outstanding"])
        self.extra_host.addWidget(self.balances_table)

    def build(self) -> None:
        start, end = self._range()
        report = self.service.customer_report(start, end)
        receivables = self.service.receivables()
        self.set_cards(
            [
                ("customers", "Customers"),
                ("active", "Active"),
                ("buyers", "Buyers in period"),
                ("revenue", "Revenue in period"),
                ("receivables", "Receivables"),
            ]
        )
        self.update_cards(
            {
                "customers": self.integer(report["total_customers"]),
                "active": self.integer(report["active_customers"]),
                "buyers": self.integer(report["buyers_in_period"]),
                "revenue": self.money(report["revenue"]),
                "receivables": self.money(receivables["total"]),
            }
        )
        _fill(
            self.table,
            [
                [r["name"], self.integer(r["sales"]), f"{r['total']:,.2f}", f"{r['outstanding']:,.2f}"]
                for r in report["top_customers"]
            ],
            right_aligned=[1, 2, 3],
        )
        self.export_rows_ = [
            [r["name"], r["sales"], r["total"], r["outstanding"]]
            for r in report["top_customers"]
        ]
        _fill(
            self.balances_table,
            [[r["name"], self.integer(r["invoices"]), f"{r['outstanding']:,.2f}"] for r in receivables["customers"]],
            right_aligned=[1, 2],
        )

    def export_rows(self) -> list[list]:
        return getattr(self, "export_rows_", [])


class SuppliersTab(_ReportTab):
    def __init__(self, session, parent=None, current_user=None):
        super().__init__(
            "Suppliers",
            session,
            ["Supplier", "Orders", "Total", "Outstanding"],
            right_aligned=[1, 2, 3],
            parent=parent,
            current_user=current_user,
        )

    def _create_extra(self) -> None:
        self.extra_host.addWidget(QLabel("Supplier payables"))
        self.payables_table = _make_table(["Supplier", "Orders", "Outstanding"])
        self.extra_host.addWidget(self.payables_table)

    def build(self) -> None:
        start, end = self._range()
        report = self.service.supplier_report(start, end)
        payables = self.service.payables()
        self.set_cards(
            [
                ("suppliers", "Suppliers"),
                ("active", "Active"),
                ("orders", "Orders in period"),
                ("total", "Purchases in period"),
                ("balance", "Outstanding"),
            ]
        )
        self.update_cards(
            {
                "suppliers": self.integer(report["total_suppliers"]),
                "active": self.integer(report["active_suppliers"]),
                "orders": self.integer(report["purchase_count"]),
                "total": self.money(report["purchase_total"]),
                "balance": self.money(report["purchase_balance"]),
            }
        )
        _fill(
            self.table,
            [
                [r["name"], self.integer(r["orders"]), f"{r['total']:,.2f}", f"{r['outstanding']:,.2f}"]
                for r in report["top_suppliers"]
            ],
            right_aligned=[1, 2, 3],
        )
        self.export_rows_ = [
            [r["name"], r["orders"], r["total"], r["outstanding"]]
            for r in report["top_suppliers"]
        ]
        _fill(
            self.payables_table,
            [[r["name"], self.integer(r["orders"]), f"{r['outstanding']:,.2f}"] for r in payables["suppliers"]],
            right_aligned=[1, 2],
        )

    def export_rows(self) -> list[list]:
        return getattr(self, "export_rows_", [])


class RepairsTab(_ReportTab):
    def __init__(self, session, parent=None, current_user=None):
        super().__init__(
            "Repairs",
            session,
            ["Ticket", "Device", "Delivered", "Charge", "Parts", "Profit"],
            right_aligned=[3, 4, 5],
            parent=parent,
            current_user=current_user,
        )

    def _create_extra(self) -> None:
        self.extra_host.addWidget(QLabel("Tickets by status"))
        self.status_table = _make_table(["Status", "Tickets"])
        self.extra_host.addWidget(self.status_table)

    def build(self) -> None:
        start, end = self._range()
        report = self.service.repair_report(start, end)
        detail = self.service.repairs_detail(start, end)
        self.set_cards(
            [
                ("total", "Tickets"),
                ("pending", "In progress"),
                ("delivered", "Delivered"),
                ("revenue", "Repair revenue"),
                ("profit", "Repair profit"),
            ]
        )
        self.update_cards(
            {
                "total": self.integer(report["total"]),
                "pending": self.integer(report["pending"]),
                "delivered": self.integer(report["delivered"]),
                "revenue": self.money(report["revenue"]),
                "profit": self.money(report["profit"]),
            }
        )
        _fill(
            self.table,
            [
                [
                    row["ticket_number"],
                    row["device_name"],
                    _format_value(row["delivered_date"]),
                    f"{row['customer_charge']:,.2f}",
                    f"{row['parts_cost']:,.2f}",
                    f"{row['profit']:,.2f}",
                ]
                for row in detail
            ],
            right_aligned=[3, 4, 5],
        )
        self.export_rows_ = [
            [row["ticket_number"], row["device_name"], _format_value(row["delivered_date"]), row["customer_charge"], row["parts_cost"], row["profit"]]
            for row in detail
        ]
        statuses = sorted(report["by_status"].items())
        _fill(
            self.status_table,
            [[status.replace("_", " ").title(), self.integer(count)] for status, count in statuses],
            right_aligned=[1],
        )

    def export_rows(self) -> list[list]:
        return getattr(self, "export_rows_", [])


class ReportsPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Reports",
            "Sales, inventory, financial, customer, supplier and repair reports "
            "— every figure is computed live from the database.",
            parent=parent,
            current_user=current_user,
        )
        self.session = create_session()
        self.tabs = QTabWidget()
        self.sales_tab = SalesTab(self.session, current_user=current_user)
        self.inventory_tab = InventoryTab(self.session, current_user=current_user)
        self.financial_tab = FinancialTab(self.session, current_user=current_user)
        self.customers_tab = CustomersTab(self.session, current_user=current_user)
        self.suppliers_tab = SuppliersTab(self.session, current_user=current_user)
        self.repairs_tab = RepairsTab(self.session, current_user=current_user)
        self.tabs.addTab(self.sales_tab, "Sales")
        self.tabs.addTab(self.inventory_tab, "Inventory")
        self.tabs.addTab(self.financial_tab, "Financial")
        self.tabs.addTab(self.customers_tab, "Customers")
        self.tabs.addTab(self.suppliers_tab, "Suppliers")
        self.tabs.addTab(self.repairs_tab, "Repairs")
        self.content_layout.addWidget(self.tabs, 1)

    def on_show(self) -> None:
        current = self.tabs.currentWidget()
        if hasattr(current, "on_show"):
            current.on_show()
