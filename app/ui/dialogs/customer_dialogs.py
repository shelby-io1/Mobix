"""Dialogs for customers: detail view with history and credit payments."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...models.enums import PaymentMethod, SaleStatus
from ...services.customer_service import CustomerService
from ...utils.formatters import format_date, format_money
from .base import BaseDialog, show_error, show_info
from .purchase_dialogs import PaymentDialog


def _make_table(columns: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    return table


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item


class CustomerViewDialog(BaseDialog):
    def __init__(self, parent: QWidget | None, customer_id: int, current_user=None):
        super().__init__("Customer Details", parent, ok_text="Close", minimum_width=820)
        self.customer_id = customer_id
        self.session = create_session()
        self.service = CustomerService(self.session, current_user)

        self.detail = QWidget()
        self.detail_layout = QVBoxLayout(self.detail)
        self.detail_layout.setContentsMargins(0, 0, 0, 0)
        self.detail_layout.setSpacing(10)
        self.content_layout.addWidget(self.detail)

        self._reload()

    def _clear_detail(self) -> None:
        while self.detail_layout.count():
            item = self.detail_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            elif item.layout() is not None:
                CustomerViewDialog._clear_layout(item.layout())

    def _reload(self) -> None:
        customer = self.service.get(self.customer_id)
        summary = self.service.summary(self.customer_id)
        self.heading.setText(customer.name)
        self._clear_detail()

        buttons = QHBoxLayout()
        self.pay_btn = QPushButton("Receive payment")
        self.pay_btn.setProperty("class", "primary")
        self.pay_btn.clicked.connect(self._receive_payment)
        self.redeem_btn = QPushButton("Redeem store credit")
        self.redeem_btn.clicked.connect(self._redeem_store_credit)
        buttons.addWidget(self.pay_btn)
        buttons.addWidget(self.redeem_btn)
        buttons.addStretch(1)
        self.detail_layout.addLayout(buttons)

        status = "Active" if customer.active else "Inactive"
        info = QLabel(
            f"<b>{customer.customer_code}</b> &middot; {customer.phone or '-'} "
            f"&middot; {customer.email or '-'} &middot; {status}"
        )
        self.detail_layout.addWidget(info)

        totals = QLabel(
            f"Purchases: <b>{format_money(summary.total_purchases)}</b> &nbsp; "
            f"Paid: <b>{format_money(summary.total_paid)}</b> &nbsp; "
            f"Outstanding: <b>{format_money(summary.outstanding)}</b> &nbsp; "
            f"Invoices: {summary.purchase_count} &nbsp; "
            f"Credit limit: {format_money(customer.credit_limit)} &nbsp; "
            f"Store credit: <b>{format_money(self.service.store_credit_balance(self.customer_id))}</b>"
        )
        self.detail_layout.addWidget(totals)

        history = _make_table(["Invoice", "Date", "Total", "Paid", "Balance", "Status"])
        for sale in self.service.purchase_history(self.customer_id):
            self._append(history, [
                sale.invoice_number,
                sale.sale_date.strftime("%d %b %Y %H:%M"),
                format_money(sale.total),
                format_money(sale.paid),
                format_money(sale.balance),
                SaleStatus(sale.status).value.replace("_", " ").title(),
            ])
        self.detail_layout.addWidget(QLabel("Purchase history"))
        self.detail_layout.addWidget(history)

        payments = _make_table(["Date", "Method", "Amount", "Reference", "Notes"])
        for payment in self.service.payment_history(self.customer_id):
            self._append(payments, [
                format_date(payment.payment_date),
                PaymentMethod(payment.method).value.replace("_", " ").title(),
                format_money(payment.amount),
                payment.reference or "-",
                payment.notes or "-",
            ])
        self.detail_layout.addWidget(QLabel("Payment history"))
        self.detail_layout.addWidget(payments)

        warranties = _make_table(["Product", "IMEI", "Start", "End", "Status"])
        for warranty in customer.warranties:
            unit = warranty.product_unit
            self._append(warranties, [
                warranty.product.name if warranty.product else "-",
                unit.imei1 if unit else "-",
                format_date(warranty.warranty_start),
                format_date(warranty.warranty_end),
                warranty.status,
            ])
        self.detail_layout.addWidget(QLabel("Warranties"))
        self.detail_layout.addWidget(warranties)

        repairs = _make_table(["Ticket", "Received", "Device", "IMEI", "Status", "Charge"])
        for repair in customer.repairs:
            self._append(repairs, [
                repair.ticket_number,
                format_date(repair.received_date),
                repair.device_name,
                repair.imei or "-",
                repair.status.replace("_", " ").title(),
                format_money(repair.customer_charge),
            ])
        self.detail_layout.addWidget(QLabel("Repair history"))
        self.detail_layout.addWidget(repairs)

        self.pay_btn.setEnabled(round(summary.outstanding, 2) > 0)
        credit_balance = self.service.store_credit_balance(self.customer_id)
        self.redeem_btn.setEnabled(
            round(credit_balance, 2) > 0 and round(summary.outstanding, 2) > 0
        )

    def _append(self, table: QTableWidget, values: list[str]) -> None:
        row = table.rowCount()
        table.insertRow(row)
        for col, value in enumerate(values):
            table.setItem(row, col, _cell(value))

    def _receive_payment(self) -> None:
        customer = self.service.get(self.customer_id)
        outstanding = self.service.outstanding(self.customer_id)
        if outstanding <= 0:
            show_info(self, "No balance", "This customer has no outstanding balance.")
            return
        dialog = PaymentDialog(self, max_amount=outstanding, title="Receive payment")
        if not dialog.exec():
            return
        try:
            payments = self.service.record_payment(
                self.customer_id,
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
        customer = self.service.get(self.customer_id)
        credit = self.service.store_credit_balance(self.customer_id)
        outstanding = self.service.outstanding(self.customer_id)
        if credit <= 0 or outstanding <= 0:
            show_info(
                self,
                "Nothing to redeem",
                "Store credit can only be redeemed against an outstanding balance.",
            )
            return
        dialog = PaymentDialog(
            self,
            max_amount=min(credit, outstanding),
            title=f"Redeem store credit — {customer.name}",
        )
        if not dialog.exec():
            return
        try:
            payments = self.service.redeem_store_credit(
                self.customer_id, dialog.amount, reference="Store credit redemption"
            )
            self.session.commit()
            self._reload()
            show_info(
                self,
                "Store credit redeemed",
                f"Applied {format_money(dialog.amount)} across "
                f"{len(payments)} invoice(s).",
            )
        except MobixError as exc:
            show_error(self, "Redemption failed", str(exc))

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)
