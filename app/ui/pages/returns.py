"""Returns page: list, filter, create and view returns & exchanges."""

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
from ...core.exceptions import MobixError
from ...models.enums import RefundType
from ...services.customer_service import CustomerService
from ...services.return_service import ReturnService
from ...utils.formatters import format_date, format_money
from ..dialogs.base import show_error
from ..dialogs.return_dialogs import ReturnDialog, ReturnViewDialog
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


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item


class ReturnsPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Returns",
            "Returns, refunds, store credit and exchanges.",
            parent=parent,
            current_user=current_user,
        )
        self.session = create_session()

        toolbar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search return #, customer, phone...")
        self.customer_combo = QComboBox()
        self.new_btn = QPushButton("New return")
        self.new_btn.setProperty("class", "primary")
        self.view_btn = QPushButton("View")

        self.search_edit.textChanged.connect(self._reload)
        self.customer_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.new_btn.clicked.connect(self._new)
        self.view_btn.clicked.connect(self._view)

        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.customer_combo)
        toolbar.addWidget(self.new_btn)
        toolbar.addWidget(self.view_btn)
        self.content_layout.addLayout(toolbar)

        self.table = _make_table(
            ["Return #", "Date", "Invoice", "Customer", "Type", "Refund", "Store credit", "Exchange"]
        )
        self.table.doubleClicked.connect(lambda _: self._view())
        self.content_layout.addWidget(self.table)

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
        returns = ReturnService(self.session, self.current_user).list_returns(
            search=self.search_edit.text(),
            customer_id=self.customer_combo.currentData(),
        )
        self.table.setRowCount(len(returns))
        for row, ret in enumerate(returns):
            self.table.setItem(row, 0, _cell(ret.return_number))
            self.table.setItem(row, 1, _cell(format_date(ret.return_date)))
            self.table.setItem(row, 2, _cell(ret.sale.invoice_number if ret.sale else "-"))
            self.table.setItem(row, 3, _cell(ret.customer.name if ret.customer else "-"))
            self.table.setItem(
                row, 4, _cell(RefundType(ret.refund_type).value.replace("_", " ").title())
            )
            self.table.setItem(row, 5, _cell(format_money(ret.refund_amount)))
            self.table.setItem(row, 6, _cell(format_money(ret.store_credit)))
            self.table.setItem(row, 7, _cell("Yes" if ret.is_exchange else "-"))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, ret.id)

    def _selected_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _new(self) -> None:
        dialog = ReturnDialog(self, current_user=self.current_user)
        if not dialog.exec() or dialog.return_data is None:
            return
        try:
            service = ReturnService(self.session, self.current_user)
            if dialog.return_data.is_exchange:
                service.create_exchange(dialog.return_data)
            else:
                service.create_return(dialog.return_data)
            self.session.commit()
            self._reload()
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Return failed", str(exc))

    def _view(self) -> None:
        return_id = self._selected_id()
        if return_id is None:
            return
        dialog = ReturnViewDialog(self, return_id, current_user=self.current_user)
        dialog.exec()
        self.session.expire_all()
        self._reload()

    def on_show(self) -> None:
        self._reload_customers()
        self._reload()
