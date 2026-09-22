"""Dialogs for sales: serialized-unit selection and sale details."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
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
from ...services.product_service import ProductService
from ...services.sale_service import SalePaymentData, SaleService
from ...services.settings_service import SettingsService
from ...utils.formatters import format_date, format_money
from ...utils.invoice_pdf import generate_invoice_pdf
from .base import BaseDialog, confirm, show_error, show_info
from .purchase_dialogs import _make_table


class PaymentPlanDialog(BaseDialog):
    """Checkout: add one or more payments (cash, split, or credit)."""

    def __init__(self, parent: QWidget | None, sale_total: float):
        super().__init__("Checkout", parent, ok_text="Complete sale", minimum_width=520)
        self.sale_total = sale_total
        self.payments: list[SalePaymentData] = []

        info = QLabel(f"Sale total: <b>{format_money(sale_total)}</b>")
        self.content_layout.addWidget(info)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Method", "Amount", ""])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.verticalHeader().setMinimumSectionSize(48)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.content_layout.addWidget(self.table)

        buttons = QHBoxLayout()
        add_btn = QPushButton("Add payment")
        add_btn.setMinimumHeight(42)
        add_btn.clicked.connect(self._add_payment)
        buttons.addWidget(add_btn)
        buttons.addStretch(1)
        self.content_layout.addLayout(buttons)

        self.remaining_label = QLabel()
        self.content_layout.addWidget(self.remaining_label)

        self.change_label = QLabel()
        self.change_label.setProperty("class", "change")
        self.change_label.setStyleSheet(
            "font-size: 15px; font-weight: bold; color: #16a34a;"
        )
        self.change_label.hide()
        self.content_layout.addWidget(self.change_label)

        self.change = 0.0
        self._add_payment()

    def _add_payment(self) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setRowHeight(row, 48)
        method_combo = QComboBox()
        method_combo.setMinimumHeight(42)
        for method in PaymentMethod:
            if method in (PaymentMethod.CREDIT, PaymentMethod.STORE_CREDIT):
                continue
            method_combo.addItem(method.value.replace("_", " ").title(), method)
        self.table.setCellWidget(row, 0, method_combo)
        amount_spin = QDoubleSpinBox()
        amount_spin.setRange(0, 1_000_000_000)
        amount_spin.setDecimals(2)
        amount_spin.setMinimumHeight(42)
        amount_spin.valueChanged.connect(lambda _: self._update_remaining())
        self.table.setCellWidget(row, 1, amount_spin)
        remove_btn = QPushButton("Remove")
        remove_btn.setMinimumHeight(42)
        remove_btn.clicked.connect(lambda _, r=row: self._remove_payment(r))
        self.table.setCellWidget(row, 2, remove_btn)
        self._update_remaining()

    def _remove_payment(self, row: int) -> None:
        if self.table.rowCount() <= 1:
            return
        self.table.removeRow(row)
        self._update_remaining()

    def _payment_total(self) -> float:
        total = 0.0
        for row in range(self.table.rowCount()):
            spin = self.table.cellWidget(row, 1)
            if spin is not None:
                total += spin.value()
        return total

    def _update_remaining(self) -> None:
        paid = self._payment_total()
        remaining = max(self.sale_total - paid, 0)
        self.change = round(max(paid - self.sale_total, 0), 2)
        text = (
            f"Paid: <b>{format_money(paid)}</b> &nbsp; Remaining: "
            f"<b>{format_money(remaining)}</b>"
        )
        self.remaining_label.setText(text)
        if self.change > 0:
            self.change_label.setText(f"Change to return to customer: {format_money(self.change)}")
            self.change_label.show()
        else:
            self.change_label.hide()
        self.ok_button.setEnabled(paid > 0)

    def ok(self) -> bool:
        self.payments = []
        for row in range(self.table.rowCount()):
            combo = self.table.cellWidget(row, 0)
            spin = self.table.cellWidget(row, 1)
            if combo is None or spin is None:
                continue
            amount = spin.value()
            if amount > 0:
                self.payments.append(
                    SalePaymentData(amount=amount, method=combo.currentData())
                )
        if not self.payments:
            show_info(self, "No payment", "Enter at least one payment amount.")
            return False
        paid_total = round(sum(p.amount for p in self.payments), 2)
        if paid_total > self.sale_total + 0.005:
            excess = round(paid_total - self.sale_total, 2)
            self.change = excess
            last = self.payments[-1]
            self.payments[-1] = SalePaymentData(
                amount=round(last.amount - excess, 2),
                method=last.method,
                reference=last.reference,
                notes=last.notes,
            )
        else:
            self.change = round(max(paid_total - self.sale_total, 0), 2)
        self.payments = [p for p in self.payments if p.amount > 0]
        if not self.payments:
            show_info(self, "No payment", "The payment amount was fully absorbed by change.")
            return False
        return True
        return True


class UnitSelectionDialog(BaseDialog):
    """Pick which serialized units to sell for a product."""

    def __init__(self, parent: QWidget | None, product_id: int, product_name: str):
        super().__init__(f"Select units — {product_name}", parent, ok_text="Add to cart", minimum_width=560)
        self.product_id = product_id
        self.selected_ids: list[int] = []
        self.session = create_session()
        from ...services.inventory_service import InventoryService
        units = InventoryService(self.session).unit_repo.available_for_product(product_id)
        self.session.close()

        if not units:
            show_info(parent, "No units", "No available serialized units for this product.")
            self.selected_ids = []
            return

        info = QLabel(f"Select the unit(s) of <b>{product_name}</b> to sell:")
        self.content_layout.addWidget(info)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["", "IMEI 1", "IMEI 2", "Serial"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.content_layout.addWidget(self.table)

        for unit in units:
            row = self.table.rowCount()
            self.table.insertRow(row)
            checkbox = QCheckBox()
            checkbox.setProperty("class", "unitCheck")
            self.table.setCellWidget(row, 0, checkbox)
            self.table.setItem(row, 1, _cell(unit.imei1 or "-"))
            self.table.setItem(row, 2, _cell(unit.imei2 or "-"))
            self.table.setItem(row, 3, _cell(unit.serial_number or "-"))
            self.table.item(row, 1).setData(Qt.ItemDataRole.UserRole, unit.id)

        if self.table.rowCount():
            self.table.selectRow(0)

    def _selected_rows(self) -> list[int]:
        rows = []
        for row in range(self.table.rowCount()):
            checkbox = self.table.cellWidget(row, 0)
            if checkbox is not None and checkbox.isChecked():
                rows.append(row)
        if not rows and self.table.currentRow() >= 0:
            rows.append(self.table.currentRow())
        return rows

    def ok(self) -> bool:
        rows = self._selected_rows()
        if not rows:
            show_info(self, "No selection", "Select at least one unit.")
            return False
        self.selected_ids = [
            self.table.item(row, 1).data(Qt.ItemDataRole.UserRole) for row in rows
        ]
        return True


class SaleViewDialog(BaseDialog):
    def __init__(self, parent: QWidget | None, sale_id: int, current_user=None):
        super().__init__("Sale Details", parent, ok_text="Close", minimum_width=820)
        self.sale_id = sale_id
        self.session = create_session()
        self.service = SaleService(self.session, current_user)
        self.settings = SettingsService(self.session, current_user).get_all()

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
                SaleViewDialog._clear_layout(item.layout())

    def _reload(self) -> None:
        sale = self.service.get_sale(self.sale_id)
        self.heading.setText(f"Sale {sale.invoice_number}")
        self._clear_detail()

        buttons = QHBoxLayout()
        self.invoice_btn = QPushButton("Print invoice (PDF)")
        self.invoice_btn.setProperty("class", "primary")
        self.void_btn = QPushButton("Void sale")
        self.void_btn.setProperty("class", "danger")
        self.invoice_btn.clicked.connect(self._print_invoice)
        self.void_btn.clicked.connect(self._void)
        buttons.addWidget(self.invoice_btn)
        buttons.addWidget(self.void_btn)
        buttons.addStretch(1)
        self.detail_layout.addLayout(buttons)

        customer = sale.customer.name if sale.customer else "Walk-in customer"
        info = QLabel(
            f"<b>{customer}</b> &middot; {sale.sale_date.strftime('%d %b %Y %H:%M')} "
            f"&middot; {SaleStatus(sale.status).value.replace('_', ' ').title()}"
        )
        self.detail_layout.addWidget(info)

        items = _make_table(["#", "Product", "IMEI", "Qty", "Price", "Disc", "Total"])
        for index, item in enumerate(sale.items, start=1):
            product = item.product
            name = product.name if product else f"Product #{item.product_id}"
            imei = item.unit.imei1 if item.unit else "-"
            self._append(items, [
                str(index),
                name,
                imei,
                str(item.quantity),
                format_money(item.selling_price),
                format_money(item.discount),
                format_money(item.line_total),
            ])
        self.detail_layout.addWidget(items)

        totals = QLabel(
            f"Subtotal: <b>{format_money(sale.subtotal)}</b> &nbsp; "
            f"Discount: {format_money(sale.discount)} &nbsp; "
            f"Tax: {format_money(sale.tax)} &nbsp; "
            f"Total: <b>{format_money(sale.total)}</b> &nbsp; "
            f"Paid: {format_money(sale.paid)} &nbsp; "
            f"Balance: <b>{format_money(sale.balance)}</b>"
        )
        if sale.change and sale.change > 0:
            totals.setText(
                f"Subtotal: <b>{format_money(sale.subtotal)}</b> &nbsp; "
                f"Discount: {format_money(sale.discount)} &nbsp; "
                f"Tax: {format_money(sale.tax)} &nbsp; "
                f"Total: <b>{format_money(sale.total)}</b> &nbsp; "
                f"Cash received: {format_money(sale.paid + sale.change)} &nbsp; "
                f"Change: {format_money(sale.change)} &nbsp; "
                f"Paid: <b>{format_money(sale.paid)}</b> &nbsp; "
                f"Balance: <b>{format_money(sale.balance)}</b>"
            )
        self.detail_layout.addWidget(totals)

        payments = _make_table(["Date", "Method", "Amount", "Reference", "Notes"])
        for payment in sale.payments:
            self._append(payments, [
                format_date(payment.payment_date),
                PaymentMethod(payment.method).value.replace("_", " ").title(),
                format_money(payment.amount),
                payment.reference or "-",
                payment.notes or "-",
            ])
        self.detail_layout.addWidget(payments)

        self.detail_layout.addLayout(buttons)
        is_voided = sale.status == SaleStatus.VOIDED
        self.void_btn.setEnabled(not is_voided)

    def _append(self, table: QTableWidget, values: list[str]) -> None:
        row = table.rowCount()
        table.insertRow(row)
        for col, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            table.setItem(row, col, item)

    def _print_invoice(self) -> None:
        sale = self.service.get_sale(self.sale_id)
        try:
            path = generate_invoice_pdf(sale, self.settings)
        except MobixError as exc:
            show_error(self, "Invoice failed", str(exc))
            return
        self._open_pdf(path)

    def _open_pdf(self, path: Path) -> None:
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", str(path)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError:
            pass

    def _void(self) -> None:
        sale = self.service.get_sale(self.sale_id)
        if not confirm(
            self,
            "Void sale",
            f"Void '{sale.invoice_number}'?\nStock will be returned to inventory.",
            destructive=True,
        ):
            return
        try:
            self.service.void_sale(self.sale_id, reason="Voided from history")
            self.session.commit()
            self._reload()
        except MobixError as exc:
            show_error(self, "Void failed", str(exc))

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item
