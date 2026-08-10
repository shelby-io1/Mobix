"""Dialogs for purchases: IMEI entry, payment and purchase details."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...models.enums import PaymentMethod, PurchaseStatus
from ...services.product_service import ProductService
from ...services.purchase_service import PurchaseService
from ...services.unit_service import UnitData
from ...utils.formatters import format_date, format_money
from .base import BaseDialog, confirm, show_error, show_info


class IMEIEntryDialog(BaseDialog):
    """Collect IMEI/serial data, one unit per line.

    Accepted formats per line: ``imei1``, ``imei1,imei2``,
    ``imei1,imei2,serial``.
    """

    def __init__(self, parent: QWidget | None, product_name: str, required: int):
        super().__init__("Enter IMEIs", parent, ok_text="OK", minimum_width=460)
        self.units: list[UnitData] = []
        info = QLabel(
            f"<b>{product_name}</b> &mdash; enter <b>{required}</b> unit(s), one per line."
        )
        info.setWordWrap(True)
        self.content_layout.addWidget(info)
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText(
            "351234567890123\n351234567890124,351234567890125,SN-001"
        )
        self.editor.setFixedHeight(160)
        self.content_layout.addWidget(self.editor)

    def ok(self) -> bool:
        self.units = []
        for raw in self.editor.toPlainText().splitlines():
            line = raw.strip()
            if not line:
                continue
            parts = [p.strip() for p in line.split(",")]
            self.units.append(
                UnitData(
                    imei1=parts[0] or None,
                    imei2=(parts[1] or None) if len(parts) > 1 else None,
                    serial_number=(parts[2] or None) if len(parts) > 2 else None,
                )
            )
        if not self.units:
            show_info(self, "No IMEIs", "Enter at least one unit.")
            return False
        return True


class PaymentDialog(BaseDialog):
    def __init__(self, parent: QWidget | None, max_amount: float, title: str = "Record payment"):
        super().__init__(title, parent, ok_text="Save payment", minimum_width=440)
        self.amount = max_amount
        self.method = PaymentMethod.CASH
        self.reference: str | None = None
        self.notes: str | None = None

        form = QFormLayout()
        form.setSpacing(10)
        self.amount_spin = QDoubleSpinBox()
        self.amount_spin.setRange(0.01, 1_000_000_000)
        self.amount_spin.setDecimals(2)
        self.amount_spin.setValue(max_amount)
        self.method_combo = QComboBox()
        for method in PaymentMethod:
            if method == PaymentMethod.STORE_CREDIT:
                continue
            self.method_combo.addItem(method.value.replace("_", " ").title(), method)
        self.reference_edit = QLineEdit()
        self.reference_edit.setPlaceholderText("e.g. Cheque #, transfer ID")
        self.notes_edit = QLineEdit()
        form.addRow("Amount", self.amount_spin)
        form.addRow("Method", self.method_combo)
        form.addRow("Reference", self.reference_edit)
        form.addRow("Notes", self.notes_edit)
        self.content_layout.addLayout(form)

    def ok(self) -> bool:
        self.amount = self.amount_spin.value()
        self.method = self.method_combo.currentData()
        self.reference = self.reference_edit.text().strip() or None
        self.notes = self.notes_edit.text().strip() or None
        return True


class PurchaseViewDialog(BaseDialog):
    def __init__(self, parent: QWidget | None, purchase_id: int, current_user=None):
        super().__init__("Purchase Details", parent, ok_text="Close", minimum_width=780)
        self.purchase_id = purchase_id
        self.session = create_session()
        self.service = PurchaseService(self.session, current_user)

        self.detail = QWidget()
        self.detail_layout = QVBoxLayout(self.detail)
        self.detail_layout.setContentsMargins(0, 0, 0, 0)
        self.detail_layout.setSpacing(10)
        self.content_layout.addWidget(self.detail)

        buttons = QHBoxLayout()
        self.pay_btn = QPushButton("Record payment")
        self.pay_btn.setProperty("class", "primary")
        self.void_btn = QPushButton("Void purchase")
        self.void_btn.setProperty("class", "danger")
        self.pay_btn.clicked.connect(self._record_payment)
        self.void_btn.clicked.connect(self._void)
        buttons.addWidget(self.pay_btn)
        buttons.addWidget(self.void_btn)
        buttons.addStretch(1)
        self.detail_layout.addLayout(buttons)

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
                PurchaseViewDialog._clear_layout(item.layout())

    def _reload(self) -> None:
        purchase = self.service.get_purchase(self.purchase_id)
        self.heading.setText(f"Purchase {purchase.purchase_number}")

        self._clear_detail()

        buttons = QHBoxLayout()
        self.pay_btn = QPushButton("Record payment")
        self.pay_btn.setProperty("class", "primary")
        self.void_btn = QPushButton("Void purchase")
        self.void_btn.setProperty("class", "danger")
        self.pay_btn.clicked.connect(self._record_payment)
        self.void_btn.clicked.connect(self._void)
        buttons.addWidget(self.pay_btn)
        buttons.addWidget(self.void_btn)
        buttons.addStretch(1)

        info = QLabel(
            f"<b>{purchase.supplier.name if purchase.supplier else 'No supplier'}</b> "
            f"&middot; {format_date(purchase.purchase_date)} "
            f"&middot; {PurchaseStatus(purchase.status).value}"
        )
        self.detail_layout.addWidget(info)

        items = _make_table(["Product", "Qty", "Cost", "Line total"])
        for item in purchase.items:
            product = ProductService(self.session, self.current_user).get(item.product_id)
            self._append(items, [
                product.name,
                str(item.quantity),
                format_money(item.cost_price),
                format_money(item.line_total),
            ])
        self.detail_layout.addWidget(items)

        totals = QLabel(
            f"Subtotal: <b>{format_money(purchase.subtotal)}</b> &nbsp; "
            f"Discount: {format_money(purchase.discount)} &nbsp; "
            f"Tax: {format_money(purchase.tax)} &nbsp; "
            f"Total: <b>{format_money(purchase.total)}</b> &nbsp; "
            f"Paid: {format_money(purchase.paid)} &nbsp; "
            f"Balance: <b>{format_money(purchase.balance)}</b>"
        )
        self.detail_layout.addWidget(totals)

        payments = _make_table(["Date", "Method", "Amount", "Reference", "Notes"])
        for payment in purchase.payments:
            self._append(payments, [
                format_date(payment.payment_date),
                payment.method.value.replace("_", " ").title(),
                format_money(payment.amount),
                payment.reference or "-",
                payment.notes or "-",
            ])
        self.detail_layout.addWidget(payments)

        self.detail_layout.addLayout(buttons)
        is_voided = purchase.status == PurchaseStatus.VOIDED
        self.pay_btn.setEnabled(not is_voided)
        self.void_btn.setEnabled(not is_voided)

    def _append(self, table: QTableWidget, values: list[str]) -> None:
        row = table.rowCount()
        table.insertRow(row)
        for col, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            table.setItem(row, col, item)

    def _record_payment(self) -> None:
        purchase = self.service.get_purchase(self.purchase_id)
        if purchase.balance <= 0:
            show_info(self, "Already paid", "This purchase has no outstanding balance.")
            return
        dialog = PaymentDialog(self, max_amount=purchase.balance)
        if not dialog.exec():
            return
        try:
            self.service.record_payment(
                self.purchase_id,
                dialog.amount,
                method=dialog.method,
                reference=dialog.reference,
                notes=dialog.notes,
            )
            self.session.commit()
            self._reload()
        except MobixError as exc:
            show_error(self, "Payment failed", str(exc))

    def _void(self) -> None:
        purchase = self.service.get_purchase(self.purchase_id)
        if not confirm(
            self,
            "Void purchase",
            f"Void '{purchase.purchase_number}'?\nStock will be reversed.",
            destructive=True,
        ):
            return
        try:
            self.service.void_purchase(self.purchase_id, reason="Voided from history")
            self.session.commit()
            self._reload()
        except MobixError as exc:
            show_error(self, "Void failed", str(exc))

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)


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
