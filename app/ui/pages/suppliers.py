"""Suppliers page with outstanding balances."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from ...core.database import create_session
from ...services.supplier_service import SupplierService
from ...utils.formatters import format_money
from ...utils.report_exporter import export_report_pdf, report_shop_name
from ..dialogs.base import confirm, show_error
from ..dialogs.supplier_dialog import SupplierDialog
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


class SuppliersPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__("Suppliers", "Manage suppliers and track their balances.", parent=parent, current_user=current_user)
        self.session = create_session()

        toolbar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search name, code or phone...")
        self.add_btn = QPushButton("Add supplier")
        self.add_btn.setProperty("class", "primary")
        self.edit_btn = QPushButton("Edit")
        self.toggle_btn = QPushButton("Deactivate")
        self.toggle_btn.setProperty("class", "danger")
        self.show_inactive_check = QCheckBox("Show inactive")
        self.show_inactive_check.setChecked(True)

        self.search_edit.textChanged.connect(self._reload)
        self.add_btn.clicked.connect(self._add)
        self.edit_btn.clicked.connect(self._edit)
        self.toggle_btn.clicked.connect(self._toggle_active)
        self.show_inactive_check.toggled.connect(lambda _: self._reload())
        self.print_btn = QPushButton("Print")
        self.print_btn.clicked.connect(self._print)

        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.print_btn)
        toolbar.addWidget(self.show_inactive_check)
        toolbar.addWidget(self.add_btn)
        toolbar.addWidget(self.edit_btn)
        toolbar.addWidget(self.toggle_btn)
        self.content_layout.addLayout(toolbar)

        self.table = _make_table(
            ["Code", "Name", "Phone", "Email", "Terms", "Purchases", "Outstanding", "Status"]
        )
        self.table.doubleClicked.connect(lambda _: self._edit())
        self.table.itemSelectionChanged.connect(self._update_toggle_button)
        self.content_layout.addWidget(self.table, 1)

        self._reload()

    def _reload(self) -> None:
        service = SupplierService(self.session, self.current_user)
        suppliers = service.list(self.search_edit.text(), include_inactive=self.show_inactive_check.isChecked())
        balances = service.outstanding()
        purchases = service.repo.purchase_count()

        self.table.setRowCount(len(suppliers))
        for row, supplier in enumerate(suppliers):
            self.table.setItem(row, 0, _row(supplier.supplier_code))
            self.table.setItem(row, 1, _row(supplier.name))
            self.table.setItem(row, 2, _row(supplier.phone or "-"))
            self.table.setItem(row, 3, _row(supplier.email or "-"))
            self.table.setItem(row, 4, _row(supplier.payment_terms or "-"))
            self.table.setItem(row, 5, _row(str(purchases.get(supplier.id, 0))))
            self.table.setItem(row, 6, _row(format_money(balances.get(supplier.id, 0))))
            self.table.setItem(row, 7, _row("Active" if supplier.active else "Inactive"))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, supplier.id)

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
        dialog = SupplierDialog(self, current_user=self.current_user)
        if dialog.exec():
            self.session.commit()
            self._reload()

    def _edit(self) -> None:
        supplier_id = self._selected_id()
        if supplier_id is None:
            return
        dialog = SupplierDialog(self, supplier_id=supplier_id, current_user=self.current_user)
        if dialog.exec():
            self.session.commit()
            self._reload()

    def _toggle_active(self) -> None:
        supplier_id = self._selected_id()
        if supplier_id is None:
            return
        service = SupplierService(self.session, self.current_user)
        supplier = service.get(supplier_id)
        if supplier.active:
            if not confirm(
                self, "Deactivate supplier", f"Deactivate '{supplier.name}'?", destructive=True
            ):
                return
            service.deactivate(supplier_id)
        else:
            if not confirm(
                self, "Activate supplier", f"Activate '{supplier.name}'?"
            ):
                return
            service.activate(supplier_id)
        self.session.commit()
        self._reload()

    def _print(self) -> None:
        import subprocess
        import sys

        try:
            service = SupplierService(self.session, self.current_user)
            suppliers = service.list(self.search_edit.text(), include_inactive=self.show_inactive_check.isChecked())
            balances = service.outstanding()
            purchases = service.repo.purchase_count()
            columns = ["Code", "Name", "Phone", "Email", "Terms", "Purchases", "Outstanding", "Status"]
            rows = []
            for supplier in suppliers:
                rows.append([
                    supplier.supplier_code,
                    supplier.name,
                    supplier.phone or "-",
                    supplier.email or "-",
                    supplier.payment_terms or "-",
                    str(purchases.get(supplier.id, 0)),
                    format_money(balances.get(supplier.id, 0)),
                    "Active" if supplier.active else "Inactive",
                ])
            path = export_report_pdf("Suppliers", columns, rows, shop_name=report_shop_name(self.session))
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

    def on_show(self) -> None:
        self._reload()
