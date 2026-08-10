"""Customers page: profiles, purchase history and balances."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
)

from ...core.database import create_session
from ...services.customer_service import CustomerService
from ...utils.formatters import format_money
from ..dialogs.base import confirm
from ..dialogs.customer_dialog import CustomerDialog
from ..dialogs.customer_dialogs import CustomerViewDialog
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


def _row(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item


class CustomersPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Customers",
            "Manage customer profiles and their balances.",
            parent=parent,
            current_user=current_user,
        )
        self.session = create_session()

        toolbar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search name, code or phone...")
        self.add_btn = QPushButton("Add customer")
        self.add_btn.setProperty("class", "primary")
        self.edit_btn = QPushButton("Edit")
        self.view_btn = QPushButton("Details")
        self.toggle_btn = QPushButton("Deactivate")

        self.search_edit.textChanged.connect(self._reload)
        self.add_btn.clicked.connect(self._add)
        self.edit_btn.clicked.connect(self._edit)
        self.view_btn.clicked.connect(self._view)
        self.toggle_btn.clicked.connect(self._toggle_active)

        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.add_btn)
        toolbar.addWidget(self.edit_btn)
        toolbar.addWidget(self.view_btn)
        toolbar.addWidget(self.toggle_btn)
        self.content_layout.addLayout(toolbar)

        self.total_label = QLabel()
        self.content_layout.addWidget(self.total_label)

        self.table = _make_table(
            ["Code", "Name", "Phone", "Credit limit", "Store credit", "Purchases", "Outstanding", "Status"]
        )
        self.table.doubleClicked.connect(lambda _: self._view())
        self.content_layout.addWidget(self.table, 1)

        self._reload()

    def _reload(self) -> None:
        service = CustomerService(self.session, self.current_user)
        customers = service.search(self.search_edit.text())
        outstanding = service.outstanding_map()
        summaries = {c.id: service.summary(c.id) for c in customers}
        credits = {c.id: service.store_credit_balance(c.id) for c in customers}

        self.table.setRowCount(len(customers))
        for row, customer in enumerate(customers):
            summary = summaries[customer.id]
            self.table.setItem(row, 0, _row(customer.customer_code))
            self.table.setItem(row, 1, _row(customer.name))
            self.table.setItem(row, 2, _row(customer.phone or "-"))
            self.table.setItem(row, 3, _row(format_money(customer.credit_limit)))
            self.table.setItem(row, 4, _row(format_money(credits[customer.id])))
            self.table.setItem(row, 5, _row(format_money(summary.total_purchases)))
            self.table.setItem(row, 6, _row(format_money(summary.outstanding)))
            self.table.setItem(row, 7, _row("Active" if customer.active else "Inactive"))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, customer.id)

        self.total_label.setText(
            f"<b>{len(customers)}</b> customers &nbsp; | &nbsp; "
            f"Total receivables: <b>{format_money(service.total_receivables())}</b>"
        )

    def _selected_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _add(self) -> None:
        dialog = CustomerDialog(self, current_user=self.current_user)
        if dialog.exec():
            self.session.commit()
            self._reload()

    def _edit(self) -> None:
        customer_id = self._selected_id()
        if customer_id is None:
            return
        dialog = CustomerDialog(self, customer_id=customer_id, current_user=self.current_user)
        if dialog.exec():
            self.session.commit()
            self._reload()

    def _view(self) -> None:
        customer_id = self._selected_id()
        if customer_id is None:
            return
        dialog = CustomerViewDialog(self, customer_id, current_user=self.current_user)
        dialog.exec()
        self.session.expire_all()
        self._reload()

    def _toggle_active(self) -> None:
        customer_id = self._selected_id()
        if customer_id is None:
            return
        service = CustomerService(self.session, self.current_user)
        customer = service.get(customer_id)
        if customer.active:
            if not confirm(
                self, "Deactivate customer", f"Deactivate '{customer.name}'?", destructive=True
            ):
                return
            service.deactivate(customer_id)
        else:
            service.activate(customer_id)
        self.session.commit()
        self._reload()

    def on_show(self) -> None:
        self._reload()
