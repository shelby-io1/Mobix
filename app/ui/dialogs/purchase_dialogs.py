"""Dialogs for purchases: IMEI entry, payment and purchase details."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpacerItem,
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
        super().__init__("Purchase Details", parent, ok_text="Close", minimum_width=820)
        self.purchase_id = purchase_id
        self.current_user = current_user
        self.session = create_session()
        self.service = PurchaseService(self.session, current_user)

        self.detail = QWidget()
        self.detail_layout = QVBoxLayout(self.detail)
        self.detail_layout.setContentsMargins(0, 0, 0, 0)
        self.detail_layout.setSpacing(12)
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
                PurchaseViewDialog._clear_layout(item.layout())

    @staticmethod
    def _make_card(title: str | None = None) -> tuple[QFrame, QVBoxLayout]:
        """Create a styled card frame with optional title."""
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        if title:
            lbl = QLabel(title)
            lbl.setObjectName("cardTitle")
            layout.addWidget(lbl)
            sep = QFrame()
            sep.setFrameShape(QFrame.Shape.HLine)
            sep.setStyleSheet("color: #2A3140; max-height: 1px;")
            layout.addWidget(sep)
        return card, layout

    @staticmethod
    def _make_status_badge(status: str) -> QLabel:
        badge = QLabel(status.replace("_", " ").title())
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        colors = {
            "completed": ("#35c48d", "rgba(53,196,141,0.15)"),
            "pending": ("#f0a93b", "rgba(240,169,59,0.15)"),
            "voided": ("#e55a6f", "rgba(229,90,111,0.15)"),
        }
        fg, bg = colors.get(status, ("#8A93A6", "rgba(138,147,166,0.15)"))
        badge.setStyleSheet(
            f"color: {fg}; background-color: {bg}; border: none;"
            f" border-radius: 6px; padding: 4px 12px; font-size: 11px; font-weight: 600;"
        )
        badge.setFixedHeight(24)
        badge.setFixedWidth(badge.sizeHint().width() + 12)
        return badge

    def _reload(self) -> None:
        purchase = self.service.get_purchase(self.purchase_id)
        self.heading.setText(f"Purchase {purchase.purchase_number}")
        self._clear_detail()

        # ── Action buttons (top) ──
        btn_row = QHBoxLayout()
        self.pay_btn = QPushButton("Record payment")
        self.pay_btn.setProperty("class", "primary")
        self.void_btn = QPushButton("Void purchase")
        self.void_btn.setProperty("class", "danger")
        self.pay_btn.clicked.connect(self._record_payment)
        self.void_btn.clicked.connect(self._void)
        btn_row.addWidget(self.pay_btn)
        btn_row.addWidget(self.void_btn)
        btn_row.addStretch(1)
        self.detail_layout.addLayout(btn_row)

        # ── Header card: supplier + date + status ──
        header_card, header_lay = self._make_card()
        top_row = QHBoxLayout()
        top_row.setSpacing(12)

        info_col = QVBoxLayout()
        info_col.setSpacing(4)
        supplier_name = purchase.supplier.name if purchase.supplier else "No supplier"
        supplier_lbl = QLabel(supplier_name)
        supplier_lbl.setStyleSheet("font-size: 15px; font-weight: 700; color: #FFFFFF;")
        info_col.addWidget(supplier_lbl)

        meta_parts = []
        if purchase.supplier:
            if purchase.supplier.phone:
                meta_parts.append(purchase.supplier.phone)
        meta_parts.append(format_date(purchase.purchase_date))
        meta_lbl = QLabel("  ·  ".join(meta_parts))
        meta_lbl.setStyleSheet("color: #8A93A6; font-size: 12px;")
        info_col.addWidget(meta_lbl)

        top_row.addLayout(info_col, 1)

        status_lay = QVBoxLayout()
        status_lay.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        badge = self._make_status_badge(purchase.status)
        status_lay.addWidget(badge)
        top_row.addLayout(status_lay)

        header_lay.addLayout(top_row)
        self.detail_layout.addWidget(header_card)

        # ── Items table card ──
        items_card, items_lay = self._make_card("Items")
        items_table = _make_table(["#", "Product", "Qty", "Cost", "Line total"])
        for idx, item in enumerate(purchase.items, start=1):
            product = ProductService(self.session, self.current_user).get(item.product_id)
            self._append(items_table, [
                str(idx),
                product.name,
                str(item.quantity),
                format_money(item.cost_price),
                format_money(item.line_total),
            ])
        items_lay.addWidget(items_table)
        self.detail_layout.addWidget(items_card)

        # ── Totals card ──
        totals_card, totals_lay = self._make_card("Summary")
        totals_grid = QHBoxLayout()
        totals_grid.setSpacing(40)

        left_col = QVBoxLayout()
        left_col.setSpacing(6)
        for label_text, value in [
            ("Subtotal", format_money(purchase.subtotal)),
            ("Discount", format_money(purchase.discount)),
            ("Tax", format_money(purchase.tax)),
        ]:
            row = QHBoxLayout()
            row.addWidget(QLabel(label_text))
            row.addStretch(1)
            val_lbl = QLabel(value)
            val_lbl.setStyleSheet("color: #8A93A6;")
            row.addWidget(val_lbl)
            left_col.addLayout(row)
        totals_grid.addLayout(left_col, 1)

        right_col = QVBoxLayout()
        right_col.setSpacing(6)
        total_lbl = QLabel(f"Total")
        total_lbl.setStyleSheet("font-size: 13px; font-weight: 600;")
        total_val = QLabel(f"<b>{format_money(purchase.total)}</b>")
        total_val.setStyleSheet("font-size: 16px; font-weight: 700; color: #4F7CF7;")
        row_t = QHBoxLayout()
        row_t.addWidget(total_lbl)
        row_t.addStretch(1)
        row_t.addWidget(total_val)
        right_col.addLayout(row_t)

        for label_text, value in [
            ("Paid", format_money(purchase.paid)),
            ("Balance", format_money(purchase.balance)),
        ]:
            row = QHBoxLayout()
            row.addWidget(QLabel(label_text))
            row.addStretch(1)
            val_lbl = QLabel(f"<b>{value}</b>")
            if label_text == "Balance" and purchase.balance > 0:
                val_lbl.setStyleSheet("color: #f0a93b;")
            elif label_text == "Balance" and purchase.balance <= 0:
                val_lbl.setStyleSheet("color: #35c48d;")
            row.addWidget(val_lbl)
            right_col.addLayout(row)

        totals_grid.addLayout(right_col, 1)
        totals_lay.addLayout(totals_grid)
        self.detail_layout.addWidget(totals_card)

        # ── Payments card ──
        if purchase.payments:
            pay_card, pay_lay = self._make_card("Payment history")
            pay_table = _make_table(["Date", "Method", "Amount", "Reference", "Notes"])
            for payment in purchase.payments:
                method = (payment.method.value if hasattr(payment.method, "value") else str(payment.method))
                self._append(pay_table, [
                    format_date(payment.payment_date),
                    method.replace("_", " ").title(),
                    format_money(payment.amount),
                    payment.reference or "-",
                    payment.notes or "-",
                ])
            pay_lay.addWidget(pay_table)
            self.detail_layout.addWidget(pay_card)

        # ── Bottom buttons ──
        btn_row2 = QHBoxLayout()
        self.pay_btn2 = QPushButton("Record payment")
        self.pay_btn2.setProperty("class", "primary")
        self.void_btn2 = QPushButton("Void purchase")
        self.void_btn2.setProperty("class", "danger")
        self.pay_btn2.clicked.connect(self._record_payment)
        self.void_btn2.clicked.connect(self._void)
        btn_row2.addWidget(self.pay_btn2)
        btn_row2.addWidget(self.void_btn2)
        btn_row2.addStretch(1)
        self.detail_layout.addLayout(btn_row2)

        is_voided = purchase.status == PurchaseStatus.VOIDED
        self.pay_btn.setEnabled(not is_voided)
        self.void_btn.setEnabled(not is_voided)
        self.pay_btn2.setEnabled(not is_voided)
        self.void_btn2.setEnabled(not is_voided)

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
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return table
