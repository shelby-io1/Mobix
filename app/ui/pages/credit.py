"""Credit / receivables page: balances and payment collection."""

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
from ...models.enums import PaymentMethod
from ...services.customer_service import CustomerService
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


class CreditPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Credit / Receivables",
            "Outstanding customer balances and payment collection.",
            parent=parent,
            current_user=current_user,
        )
        self.session = create_session()

        header = QHBoxLayout()
        self.total_label = QLabel()
        self.total_label.setObjectName("pageTitle")
        self.print_btn = QPushButton("Print")
        self.print_btn.setEnabled(not self._print_disabled)
        self.redeem_btn = QPushButton("Redeem store credit")
        self.redeem_btn.clicked.connect(self._redeem_store_credit)
        self.pay_btn = QPushButton("Receive payment")
        self.pay_btn.setProperty("class", "primary")
        self.pay_btn.clicked.connect(self._receive_payment)
        self.print_btn.clicked.connect(self._print)
        header.addWidget(self.total_label, 1)
        header.addWidget(self.print_btn)
        header.addWidget(self.redeem_btn)
        header.addWidget(self.pay_btn)
        self.content_layout.addLayout(header)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search customer...")
        self.search_edit.textChanged.connect(self._reload)
        self.content_layout.addWidget(self.search_edit)

        self.date_filter = DateFilterBar()
        self.date_filter.filter_changed.connect(self._reload)
        self.content_layout.addWidget(self.date_filter)

        self.table = _make_table(
            ["Customer", "Phone", "Outstanding", "Credit limit", "Store credit", "Over limit"]
        )
        self.table.doubleClicked.connect(lambda _: self._receive_payment())
        self.content_layout.addWidget(self.table, 1)

        self.content_layout.addWidget(QLabel("Recent payments"))
        self.payments_table = _make_table(["Date", "Customer", "Method", "Amount", "Reference"])
        self.content_layout.addWidget(self.payments_table, 1)

        self._reload()

    def _reload(self) -> None:
        service = CustomerService(self.session, self.current_user)
        balances = service.outstanding_map()
        customers = [
            c for c in service.search(self.search_edit.text()) if c.id in balances
        ]
        customers.sort(key=lambda c: balances[c.id], reverse=True)

        self.table.setRowCount(len(customers))
        for row, customer in enumerate(customers):
            outstanding = balances[customer.id]
            limit = float(customer.credit_limit or 0)
            self.table.setItem(row, 0, _cell(customer.name))
            self.table.setItem(row, 1, _cell(customer.phone or "-"))
            self.table.setItem(row, 2, _cell(format_money(outstanding)))
            self.table.setItem(row, 3, _cell(format_money(limit)))
            self.table.setItem(row, 4, _cell(format_money(service.store_credit_balance(customer.id))))
            over = outstanding > limit > 0
            self.table.setItem(row, 5, _cell("Yes" if over else "-"))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, customer.id)

        self.total_label.setText(f"Total receivables: <b>{format_money(service.total_receivables())}</b>")

        recent: list = []
        for c in service.search(self.search_edit.text()):
            recent.extend(service.payment_history(c.id, limit=50))
        recent.sort(key=lambda p: p.payment_date, reverse=True)
        if self.date_filter.start:
            recent = [p for p in recent if p.payment_date and p.payment_date >= self.date_filter.start]
        if self.date_filter.end:
            recent = [p for p in recent if p.payment_date and p.payment_date < self.date_filter.end]
        recent = recent[:200]

        self.payments_table.setRowCount(len(recent))
        for row, payment in enumerate(recent):
            self.payments_table.setItem(row, 0, _cell(format_date(payment.payment_date)))
            self.payments_table.setItem(
                row, 1, _cell(payment.sale.customer.name if payment.sale and payment.sale.customer else "-")
            )
            self.payments_table.setItem(
                row, 2, _cell((payment.method.value if hasattr(payment.method, "value") else str(payment.method)).replace("_", " ").title())
            )
            self.payments_table.setItem(row, 3, _cell(format_money(payment.amount)))
            self.payments_table.setItem(row, 4, _cell(payment.reference or "-"))

    def _selected_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _receive_payment(self) -> None:
        customer_id = self._selected_id()
        if customer_id is None:
            show_info(self, "Select customer", "Select a customer to receive a payment from.")
            return
        service = CustomerService(self.session, self.current_user)
        customer = service.get(customer_id)
        outstanding = service.outstanding(customer_id)
        if outstanding <= 0:
            show_info(self, "No balance", "This customer has no outstanding balance.")
            return
        dialog = PaymentDialog(self, max_amount=outstanding, title=f"Receive payment â€” {customer.name}")
        if not dialog.exec():
            return
        try:
            payments = service.record_payment(
                customer_id,
                dialog.amount,
                method=dialog.method,
                reference=dialog.reference,
                notes=dialog.notes,
            )
            self.session.commit()
            self._reload()
            show_info(
                self,
                "Payment received",
                f"Received {format_money(dialog.amount)} across "
                f"{len(payments)} invoice(s).",
            )
        except MobixError as exc:
            show_error(self, "Payment failed", str(exc))

    def _redeem_store_credit(self) -> None:
        customer_id = self._selected_id()
        if customer_id is None:
            show_info(self, "Select customer", "Select a customer to redeem store credit for.")
            return
        service = CustomerService(self.session, self.current_user)
        customer = service.get(customer_id)
        credit = service.store_credit_balance(customer_id)
        outstanding = service.outstanding(customer_id)
        if credit <= 0 or outstanding <= 0:
            show_info(
                self,
                "Nothing to redeem",
                "This customer has no store credit or no outstanding balance.",
            )
            return
        dialog = PaymentDialog(
            self,
            max_amount=min(credit, outstanding),
            title=f"Redeem store credit â€” {customer.name}",
        )
        if not dialog.exec():
            return
        try:
            service.redeem_store_credit(customer_id, dialog.amount)
            self.session.commit()
            self._reload()
        except MobixError as exc:
            show_error(self, "Redemption failed", str(exc))

    def _print(self) -> None:
        import subprocess
        import sys

        try:
            service = CustomerService(self.session, self.current_user)
            balances = service.outstanding_map()
            customers = [
                c for c in service.search(self.search_edit.text()) if c.id in balances
            ]
            customers.sort(key=lambda c: balances[c.id], reverse=True)
            columns = ["Customer", "Phone", "Outstanding", "Credit limit", "Store credit", "Over limit"]
            rows = []
            for customer in customers:
                outstanding = balances[customer.id]
                limit = float(customer.credit_limit or 0)
                rows.append([
                    customer.name,
                    customer.phone or "-",
                    format_money(outstanding),
                    format_money(limit),
                    format_money(service.store_credit_balance(customer.id)),
                    "Yes" if outstanding > limit > 0 else "-",
                ])
            path = export_report_pdf("Receivables", columns, rows, shop_name=report_shop_name(self.session))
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
