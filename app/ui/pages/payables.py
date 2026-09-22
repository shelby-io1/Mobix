"""Payables page: supplier debts and payment recording."""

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
from ...core.exceptions import MobixError
from ...services.supplier_service import SupplierService
from ...utils.formatters import format_date, format_money
from ...utils.report_exporter import export_report_pdf, report_shop_name
from ..components.date_filter import DateFilterBar
from ..dialogs.base import show_error, show_info
from ..dialogs.purchase_dialogs import PaymentDialog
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


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item


class PayablesPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Payables",
            "Outstanding supplier balances and payment recording.",
            parent=parent,
            current_user=current_user,
        )
        self.session = create_session()

        header = QHBoxLayout()
        self.total_label = QLabel()
        self.total_label.setObjectName("pageTitle")
        self.print_btn = QPushButton("Print")
        self.pay_btn = QPushButton("Record payment")
        self.pay_btn.setProperty("class", "primary")
        self.pay_btn.clicked.connect(self._record_payment)
        self.print_btn.clicked.connect(self._print)
        header.addWidget(self.total_label, 1)
        header.addWidget(self.print_btn)
        header.addWidget(self.pay_btn)
        self.content_layout.addLayout(header)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search supplier...")
        self.search_edit.textChanged.connect(self._reload)
        self.content_layout.addWidget(self.search_edit)

        self.table = _make_table(
            ["Supplier", "Phone", "Outstanding", "Total purchases", "Orders"]
        )
        self.table.doubleClicked.connect(lambda _: self._record_payment())
        self.content_layout.addWidget(self.table, 1)

        payments_header = QHBoxLayout()
        payments_title = QLabel("Recent payments")
        payments_title.setObjectName("cardTitle")
        self.date_filter = DateFilterBar()
        self.date_filter.filter_changed.connect(self._reload)
        self.payments_print_btn = QPushButton("Print")
        self.payments_print_btn.clicked.connect(self._print_payments)
        payments_header.addWidget(payments_title, 1)
        payments_header.addWidget(self.date_filter)
        payments_header.addWidget(self.payments_print_btn)
        self.content_layout.addLayout(payments_header)

        self.payments_table = _make_table(
            ["Date", "Supplier", "Method", "Amount", "Reference"]
        )
        self.content_layout.addWidget(self.payments_table, 1)

        self._reload()

    def _reload(self) -> None:
        service = SupplierService(self.session, self.current_user)
        balances = service.outstanding()
        suppliers = [
            s
            for s in service.list(self.search_edit.text(), include_inactive=True)
            if balances.get(s.id, 0) > 0
        ]
        suppliers.sort(key=lambda s: balances.get(s.id, 0), reverse=True)

        self.table.setRowCount(len(suppliers))
        for row, supplier in enumerate(suppliers):
            outstanding = balances.get(supplier.id, 0)
            self.table.setItem(row, 0, _cell(supplier.name))
            self.table.setItem(row, 1, _cell(supplier.phone or "-"))
            self.table.setItem(row, 2, _cell(format_money(outstanding)))
            self.table.setItem(
                row, 3, _cell(format_money(service.total_purchases(supplier.id)))
            )
            self.table.item(row, 0).setData(
                Qt.ItemDataRole.UserRole, supplier.id
            )

        total = service.total_outstanding()
        self.total_label.setText(
            f"Total payables: <b>{format_money(total)}</b>"
        )

        recent = service.recent_payments(
            limit=100,
            start=self.date_filter.start,
            end=self.date_filter.end,
        )
        self.payments_table.setRowCount(len(recent))
        for row, payment in enumerate(recent):
            supplier_name = "-"
            if payment.purchase and payment.purchase.supplier:
                supplier_name = payment.purchase.supplier.name
            self.payments_table.setItem(
                row, 0, _cell(format_date(payment.payment_date))
            )
            self.payments_table.setItem(row, 1, _cell(supplier_name))
            method_str = (
                payment.method.value
                if hasattr(payment.method, "value")
                else str(payment.method)
            )
            self.payments_table.setItem(
                row, 2, _cell(method_str.replace("_", " ").title())
            )
            self.payments_table.setItem(
                row, 3, _cell(format_money(payment.amount))
            )
            self.payments_table.setItem(
                row, 4, _cell(payment.reference or "-")
            )

    def _selected_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _record_payment(self) -> None:
        supplier_id = self._selected_id()
        if supplier_id is None:
            show_info(
                self, "Select supplier", "Select a supplier to record a payment to."
            )
            return
        service = SupplierService(self.session, self.current_user)
        supplier = service.get(supplier_id)
        outstanding = service.outstanding(supplier_id).get(supplier_id, 0)
        if outstanding <= 0:
            show_info(
                self,
                "No balance",
                "This supplier has no outstanding balance.",
            )
            return
        dialog = PaymentDialog(
            self,
            max_amount=outstanding,
            title=f"Record payment \u2014 {supplier.name}",
        )
        if not dialog.exec():
            return
        try:
            payments = service.record_payment(
                supplier_id,
                dialog.amount,
                method=dialog.method,
                reference=dialog.reference,
                notes=dialog.notes,
            )
            self.session.commit()
            self._reload()
            show_info(
                self,
                "Payment recorded",
                f"Paid {format_money(dialog.amount)} across "
                f"{len(payments)} purchase(s).",
            )
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Payment failed", str(exc))

    def _print(self) -> None:
        import subprocess
        import sys

        try:
            service = SupplierService(self.session, self.current_user)
            balances = service.outstanding()
            suppliers = [
                s
                for s in service.list(self.search_edit.text(), include_inactive=True)
                if balances.get(s.id, 0) > 0
            ]
            suppliers.sort(key=lambda s: balances.get(s.id, 0), reverse=True)
            columns = ["Supplier", "Phone", "Outstanding", "Total purchases"]
            rows = []
            for supplier in suppliers:
                rows.append([
                    supplier.name,
                    supplier.phone or "-",
                    format_money(balances.get(supplier.id, 0)),
                    format_money(service.total_purchases(supplier.id)),
                ])
            path = export_report_pdf("Payables", columns, rows, shop_name=report_shop_name(self.session))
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

    def _print_payments(self) -> None:
        import subprocess
        import sys

        try:
            service = SupplierService(self.session, self.current_user)
            recent = service.recent_payments(
                limit=100,
                start=self.date_filter.start,
                end=self.date_filter.end,
            )
            columns = ["Date", "Supplier", "Method", "Amount", "Reference"]
            rows = []
            for payment in recent:
                supplier_name = "-"
                if payment.purchase and payment.purchase.supplier:
                    supplier_name = payment.purchase.supplier.name
                method_str = (
                    payment.method.value
                    if hasattr(payment.method, "value")
                    else str(payment.method)
                )
                rows.append([
                    format_date(payment.payment_date),
                    supplier_name,
                    method_str.replace("_", " ").title(),
                    format_money(payment.amount),
                    payment.reference or "-",
                ])
            path = export_report_pdf(
                "Recent Payments", columns, rows,
                shop_name=report_shop_name(self.session),
            )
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
