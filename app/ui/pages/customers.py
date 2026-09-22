"""Customers page: profiles, purchase history and balances."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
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
from ...utils.report_exporter import export_report_pdf, report_shop_name
from ..components.date_filter import DateFilterBar
from ..dialogs.base import confirm, show_error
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
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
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
        self.toggle_btn.setProperty("class", "danger")
        self.show_inactive_check = QCheckBox("Show inactive")
        self.show_inactive_check.setChecked(True)

        self.search_edit.textChanged.connect(self._reload)
        self.add_btn.clicked.connect(self._add)
        self.edit_btn.clicked.connect(self._edit)
        self.view_btn.clicked.connect(self._view)
        self.toggle_btn.clicked.connect(self._toggle_active)
        self.show_inactive_check.toggled.connect(lambda _: self._reload())
        self.print_btn = QPushButton("Print")
        self.print_btn.setEnabled(not self._print_disabled)
        self.print_btn.clicked.connect(self._print)

        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.print_btn)
        toolbar.addWidget(self.show_inactive_check)
        toolbar.addWidget(self.add_btn)
        toolbar.addWidget(self.edit_btn)
        toolbar.addWidget(self.view_btn)
        toolbar.addWidget(self.toggle_btn)
        self.content_layout.addLayout(toolbar)

        self.date_filter = DateFilterBar()
        self.date_filter.filter_changed.connect(self._reload)
        self.content_layout.addWidget(self.date_filter)

        self.total_label = QLabel()
        self.content_layout.addWidget(self.total_label)

        self.table = _make_table(
            ["Code", "Name", "Phone", "Credit limit", "Store credit", "Purchases", "Outstanding", "Status"]
        )
        self.table.doubleClicked.connect(lambda _: self._view())
        self.table.itemSelectionChanged.connect(self._update_toggle_button)
        self.content_layout.addWidget(self.table, 1)

        self._reload()

    def _reload(self) -> None:
        service = CustomerService(self.session, self.current_user)
        customers = service.search(self.search_edit.text())
        if not self.show_inactive_check.isChecked():
            customers = [c for c in customers if c.active]
        if self.date_filter.start:
            customers = [c for c in customers if c.created_at and c.created_at >= self.date_filter.start]
        if self.date_filter.end:
            customers = [c for c in customers if c.created_at and c.created_at < self.date_filter.end]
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

    def _selected_is_active(self) -> bool | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        status_item = self.table.item(row, 7)
        return status_item.text() == "Active" if status_item else None

    def _update_toggle_button(self) -> None:
        active = self._selected_is_active()
        if active is None:
            self.toggle_btn.setEnabled(False)
            self.toggle_btn.setText("Deactivate")
            self.toggle_btn.setProperty("class", "danger")
        elif active:
            self.toggle_btn.setEnabled(True)
            self.toggle_btn.setText("Deactivate")
            self.toggle_btn.setProperty("class", "danger")
        else:
            self.toggle_btn.setEnabled(True)
            self.toggle_btn.setText("Activate")
            self.toggle_btn.setProperty("class", "primary")
        self.toggle_btn.style().unpolish(self.toggle_btn)
        self.toggle_btn.style().polish(self.toggle_btn)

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
            if not confirm(
                self, "Activate customer", f"Activate '{customer.name}'?"
            ):
                return
            service.activate(customer_id)
        self.session.commit()
        self._reload()

    def _print(self) -> None:
        import subprocess
        import sys

        try:
            service = CustomerService(self.session, self.current_user)
            customers = service.search(self.search_edit.text())
            if not self.show_inactive_check.isChecked():
                customers = [c for c in customers if c.active]
            if self.date_filter.start:
                customers = [c for c in customers if c.created_at and c.created_at >= self.date_filter.start]
            if self.date_filter.end:
                customers = [c for c in customers if c.created_at and c.created_at < self.date_filter.end]
            outstanding = service.outstanding_map()
            summaries = {c.id: service.summary(c.id) for c in customers}
            credits = {c.id: service.store_credit_balance(c.id) for c in customers}
            columns = ["Code", "Name", "Phone", "Credit limit", "Store credit", "Purchases", "Outstanding", "Status"]
            rows = []
            for customer in customers:
                summary = summaries[customer.id]
                rows.append([
                    customer.customer_code,
                    customer.name,
                    customer.phone or "-",
                    format_money(customer.credit_limit),
                    format_money(credits[customer.id]),
                    format_money(summary.total_purchases),
                    format_money(summary.outstanding),
                    "Active" if customer.active else "Inactive",
                ])
            path = export_report_pdf("Customers", columns, rows, shop_name=report_shop_name(self.session))
        except Exception as exc:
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
        self._reload()
