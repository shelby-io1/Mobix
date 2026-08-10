"""Dialogs for the cash register: open, close and adjust sessions."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QWidget,
)

from ...core.database import create_session
from ...models.cash_register import CashRegisterSession
from ...services.cash_register_service import (
    CashRegisterOpenData,
    CashRegisterService,
)
from ...utils.formatters import format_money
from .base import BaseDialog, show_error


def _money_spin(minimum: float = 0.0) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(minimum, 1_000_000_000)
    spin.setDecimals(2)
    return spin


class OpenSessionDialog(BaseDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__("Open Cash Register", parent, ok_text="Open register", minimum_width=460)
        self.session = create_session()
        self.open_data: CashRegisterOpenData | None = None

        form = QFormLayout()
        form.setSpacing(10)
        self.opening_spin = _money_spin()
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setFixedHeight(70)
        form.addRow("Opening cash", self.opening_spin)
        form.addRow("Notes", self.notes_edit)
        self.content_layout.addLayout(form)

    def ok(self) -> bool:
        self.open_data = CashRegisterOpenData(
            opening_cash=round(self.opening_spin.value(), 2),
            notes=self.notes_edit.toPlainText().strip() or None,
        )
        return True


class CloseSessionDialog(BaseDialog):
    def __init__(self, session: CashRegisterSession, parent: QWidget | None = None, current_user=None):
        super().__init__("Close Cash Register", parent, ok_text="Close register", minimum_width=460)
        self.session = create_session()
        self.actual: float | None = None

        expected = CashRegisterService(self.session, current_user).expected_closing(session)

        form = QFormLayout()
        form.setSpacing(10)
        expected_label = QLabel(format_money(expected))
        expected_label.setObjectName("cardTitle")
        self.actual_spin = _money_spin()
        self.actual_spin.setValue(expected)
        self.actual_spin.setDecimals(2)
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setFixedHeight(70)
        form.addRow("Expected closing", expected_label)
        form.addRow("Actual closing *", self.actual_spin)
        form.addRow("Notes", self.notes_edit)
        self.content_layout.addLayout(form)

    def ok(self) -> bool:
        self.actual = round(self.actual_spin.value(), 2)
        return True


class AdjustCashDialog(BaseDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__("Adjust Cash", parent, ok_text="Record", minimum_width=460)
        self.session = create_session()
        self.amount: float | None = None
        self.reason: str = ""

        form = QFormLayout()
        form.setSpacing(10)
        hint = QLabel("Use a positive value for cash added and a negative value "
                      "for cash removed from the drawer.")
        hint.setWordWrap(True)
        self.amount_spin = _money_spin(minimum=-1_000_000_000)
        self.reason_edit = QLineEdit()
        self.reason_edit.setPlaceholderText("e.g. Change float, petty cash, miscount...")
        form.addRow(hint)
        form.addRow("Amount *", self.amount_spin)
        form.addRow("Reason *", self.reason_edit)
        self.content_layout.addLayout(form)

    def ok(self) -> bool:
        reason = self.reason_edit.text().strip()
        if not reason:
            show_error(self, "Missing reason", "A reason for the adjustment is required.")
            return False
        self.amount = round(self.amount_spin.value(), 2)
        self.reason = reason
        return True
