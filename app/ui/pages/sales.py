"""Sales history page: filter, view, void and print invoices."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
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
    table.horizontalHeader().setStretchLastSection(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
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
        self.view_btn = QPushButton("View / Invoice")
        self.view_btn.setProperty("class", "primary")

        self.search_edit.textChanged.connect(self._reload)
        self.customer_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.status_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.view_btn.clicked.connect(self._view)

        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.customer_combo)
        toolbar.addWidget(self.status_combo)
        toolbar.addWidget(self.view_btn)
        self.content_layout.addLayout(toolbar)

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
        sales = SaleService(self.session, self.current_user).list_sales(
            search=self.search_edit.text(),
            customer_id=self.customer_combo.currentData(),
            status=self.status_combo.currentData(),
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

    def on_show(self) -> None:
        self._reload_customers()
        self._reload()


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item
