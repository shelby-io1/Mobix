"""Dialogs for expenses: record a new expense."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDoubleSpinBox,
    QFormLayout,
    QLineEdit,
    QPlainTextEdit,
    QWidget,
)

from ...core.database import create_session
from ...models.enums import PaymentMethod
from ...services.expense_service import ExpenseData, ExpenseService
from ...utils.formatters import format_qdate
from .base import BaseDialog, show_error

_EXPENSE_METHODS = [
    PaymentMethod.CASH,
    PaymentMethod.CARD,
    PaymentMethod.BANK_TRANSFER,
    PaymentMethod.OTHER,
]


class ExpenseDialog(BaseDialog):
    """Record a new expense."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Record Expense", parent, ok_text="Save expense", minimum_width=520)
        self.session = create_session()
        self.expense_data: ExpenseData | None = None

        form = QFormLayout()
        form.setSpacing(10)
        self.category_combo = QComboBox()
        self.category_combo.setEditable(True)
        self.category_combo.addItems(ExpenseService.categories())
        self.amount_spin = QDoubleSpinBox()
        self.amount_spin.setRange(0.01, 1_000_000_000)
        self.amount_spin.setDecimals(2)
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDate(QDate.currentDate())
        self.method_combo = QComboBox()
        for method in _EXPENSE_METHODS:
            self.method_combo.addItem(
                method.value.replace("_", " ").title(), method.value
            )
        self.description_edit = QPlainTextEdit()
        self.description_edit.setFixedHeight(70)
        self.reference_edit = QLineEdit()
        self.reference_edit.setPlaceholderText("Optional invoice/voucher number")

        form.addRow("Category *", self.category_combo)
        form.addRow("Amount *", self.amount_spin)
        form.addRow("Date", self.date_edit)
        form.addRow("Payment method", self.method_combo)
        form.addRow("Description", self.description_edit)
        form.addRow("Reference", self.reference_edit)
        self.content_layout.addLayout(form)

    def ok(self) -> bool:
        category = self.category_combo.currentText().strip()
        if not category:
            show_error(self, "Missing category", "Expense category is required.")
            return False
        self.expense_data = ExpenseData(
            category=category,
            amount=round(self.amount_spin.value(), 2),
            expense_date=datetime.combine(
                format_qdate(self.date_edit.date()) or datetime.now().date(),
                datetime.now().time(),
            ),
            payment_method=PaymentMethod(self.method_combo.currentData()),
            description=self.description_edit.toPlainText().strip() or None,
            reference=self.reference_edit.text().strip() or None,
        )
        return True
