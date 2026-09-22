"""Sales history page: filter, view, void and print invoices."""

from __future__ import annotations

from datetime import datetime, time

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
)

from ...core.database import create_session
from ...models.enums import SaleStatus
from ...services.customer_service import CustomerService
from ...services.sale_service import SaleService
from ...utils.formatters import format_money
from ...utils.report_exporter import export_report_pdf, report_shop_name
from ..dialogs.sale_dialogs import SaleViewDialog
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


class SalesHistoryPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Sales History",
            "All sales and their payment status.",
            parent=parent,
            current_user=current_user,
        )
        self.session = create_session()

        toolbar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search invoice, customer, phone...")
        self.customer_combo = QComboBox()
        self.status_combo = QComboBox()
        self.status_combo.addItem("All statuses", None)
        for status in SaleStatus:
            self.status_combo.addItem(status.value.replace("_", " ").title(), status)
        self.print_btn = QPushButton("Print")
        self.print_btn.setEnabled(not self._print_disabled)
        self.view_btn = QPushButton("View / Invoice")
        self.view_btn.setProperty("class", "primary")

        self.search_edit.textChanged.connect(self._reload)
        self.customer_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.status_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.view_btn.clicked.connect(self._view)
        self.print_btn.clicked.connect(self._print)

        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.customer_combo)
        toolbar.addWidget(self.status_combo)
        toolbar.addWidget(self.print_btn)
        toolbar.addWidget(self.view_btn)
        self.content_layout.addLayout(toolbar)

        range_toolbar = QHBoxLayout()
        range_toolbar.setSpacing(6)
        self.from_edit = QDateEdit()
        self.from_edit.setCalendarPopup(True)
        self.to_edit = QDateEdit()
        self.to_edit.setCalendarPopup(True)
        today = QDate.currentDate()
        self.to_edit.setDate(today)
        self.from_edit.setDate(QDate(today.year(), today.month(), 1))
        self.from_edit.dateChanged.connect(lambda _: self._reload())
        self.to_edit.dateChanged.connect(lambda _: self._reload())
        today_btn = QPushButton("Today")
        month_btn = QPushButton("This month")
        year_btn = QPushButton("This year")
        all_btn = QPushButton("All time")
        for btn, min_width in (
            (today_btn, 80),
            (month_btn, 108),
            (year_btn, 92),
            (all_btn, 80),
        ):
            btn.setProperty("compact", "true")
            btn.setMinimumWidth(min_width)
        self.from_edit.setProperty("compact", "true")
        self.to_edit.setProperty("compact", "true")
        self.from_edit.setMinimumWidth(104)
        self.to_edit.setMinimumWidth(104)
        today_btn.clicked.connect(self._today)
        month_btn.clicked.connect(self._this_month)
        year_btn.clicked.connect(self._this_year)
        all_btn.clicked.connect(self._all_time)
        range_toolbar.addWidget(today_btn)
        range_toolbar.addWidget(month_btn)
        range_toolbar.addWidget(year_btn)
        range_toolbar.addWidget(all_btn)
        range_toolbar.addStretch(1)
        range_toolbar.addWidget(QLabel("From"))
        range_toolbar.addWidget(self.from_edit)
        range_toolbar.addWidget(QLabel("To"))
        range_toolbar.addWidget(self.to_edit)
        self.content_layout.addLayout(range_toolbar)

        self.table = _make_table(
            ["#", "Date", "Customer", "Items", "Total", "Paid", "Balance", "Status"]
        )
        self.table.doubleClicked.connect(lambda _: self._view())
        self.content_layout.addWidget(self.table, 1)

        self._reload_customers()
        self._reload()

    def _reload_customers(self) -> None:
        self.customer_combo.blockSignals(True)
        self.customer_combo.clear()
        self.customer_combo.addItem("All customers", None)
        for customer in CustomerService(self.session, self.current_user).list():
            self.customer_combo.addItem(customer.name, customer.id)
        self.customer_combo.blockSignals(False)

    def _reload(self) -> None:
        start, end = self._range()
        sales = SaleService(self.session, self.current_user).list_sales(
            search=self.search_edit.text(),
            customer_id=self.customer_combo.currentData(),
            status=self.status_combo.currentData(),
            start=start,
            end=end,
        )
        self.table.setRowCount(len(sales))
        for row, sale in enumerate(sales):
            self.table.setItem(row, 0, _cell(sale.invoice_number))
            self.table.setItem(row, 1, _cell(sale.sale_date.strftime("%d %b %Y %H:%M")))
            self.table.setItem(row, 2, _cell(sale.customer.name if sale.customer else "-"))
            self.table.setItem(row, 3, _cell(str(len(sale.items))))
            self.table.setItem(row, 4, _cell(format_money(sale.total)))
            self.table.setItem(row, 5, _cell(format_money(sale.paid)))
            self.table.setItem(row, 6, _cell(format_money(sale.balance)))
            self.table.setItem(
                row, 7, _cell(SaleStatus(sale.status).value.replace("_", " ").title())
            )
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, sale.id)

    def _selected_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _view(self) -> None:
        sale_id = self._selected_id()
        if sale_id is None:
            return
        dialog = SaleViewDialog(self, sale_id, current_user=self.current_user)
        dialog.exec()
        self.session.expire_all()
        self._reload()

    def _print(self) -> None:
        import subprocess
        import sys

        try:
            start, end = self._range()
            sales = SaleService(self.session, self.current_user).list_sales(
                search=self.search_edit.text(),
                customer_id=self.customer_combo.currentData(),
                status=self.status_combo.currentData(),
                start=start,
                end=end,
            )
            columns = ["#", "Date", "Customer", "Items", "Total", "Paid", "Balance", "Status"]
            rows = []
            for sale in sales:
                rows.append([
                    sale.invoice_number,
                    sale.sale_date.strftime("%d %b %Y %H:%M"),
                    sale.customer.name if sale.customer else "-",
                    str(len(sale.items)),
                    format_money(sale.total),
                    format_money(sale.paid),
                    format_money(sale.balance),
                    SaleStatus(sale.status).value.replace("_", " ").title(),
                ])
            path = export_report_pdf(
                "Sales History",
                columns,
                rows,
                shop_name=report_shop_name(self.session),
            )
        except Exception as exc:
            from ..dialogs.base import show_error
            show_error(self, "Print failed", str(exc))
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

    def _range(self) -> tuple[datetime | None, datetime | None]:
        start = self.from_edit.date().toPython()
        end = self.to_edit.date().toPython()
        return (
            datetime.combine(start, time.min),
            datetime.combine(end, time.max),
        )

    def _today(self) -> None:
        today = QDate.currentDate()
        self.from_edit.setDate(today)
        self.to_edit.setDate(today)

    def _this_month(self) -> None:
        today = QDate.currentDate()
        self.to_edit.setDate(today)
        self.from_edit.setDate(QDate(today.year(), today.month(), 1))

    def _this_year(self) -> None:
        today = QDate.currentDate()
        self.to_edit.setDate(today)
        self.from_edit.setDate(QDate(today.year(), 1, 1))

    def _all_time(self) -> None:
        self.from_edit.setDate(QDate(1970, 1, 1))
        self.to_edit.setDate(QDate(9999, 12, 31))

    def on_show(self) -> None:
        self._reload_customers()
        self._reload()


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item
