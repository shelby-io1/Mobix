"""Cash register page: open/close sessions, transactions and variance."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
)

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...models.enums import CashSessionStatus, CashTransactionType
from ...services.cash_register_service import CashRegisterService
from ...utils.formatters import format_date, format_money
from ..dialogs.base import show_error
from ..dialogs.cash_register_dialogs import (
    AdjustCashDialog,
    CloseSessionDialog,
    OpenSessionDialog,
)
from .base import BasePage


def _make_table(columns: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    return table


def _cell(text: str, align_right: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    flags = Qt.AlignmentFlag.AlignVCenter
    flags |= Qt.AlignmentFlag.AlignRight if align_right else Qt.AlignmentFlag.AlignLeft
    item.setTextAlignment(flags)
    return item


class CashRegisterPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Cash Register",
            "Open the day's register, record cash movements and close with variance.",
            parent=parent,
            current_user=current_user,
        )
        self.session = create_session()
        self._current_session_id: int | None = None

        toolbar = QHBoxLayout()
        self.open_btn = QPushButton("Open register")
        self.open_btn.setProperty("class", "primary")
        self.close_btn = QPushButton("Close register")
        self.adjust_btn = QPushButton("Adjust cash")
        self.status_label = QLabel()
        self.status_label.setObjectName("cardTitle")

        self.open_btn.clicked.connect(self._open_session)
        self.close_btn.clicked.connect(self._close_session)
        self.adjust_btn.clicked.connect(self._adjust)

        toolbar.addWidget(self.status_label, 1)
        toolbar.addWidget(self.adjust_btn)
        toolbar.addWidget(self.close_btn)
        toolbar.addWidget(self.open_btn)
        self.content_layout.addLayout(toolbar)

        self.sessions_table = _make_table(
            ["Opened", "Closed", "Opening", "Expected", "Actual", "Difference", "Status"]
        )
        self.sessions_table.itemSelectionChanged.connect(self._select_session)
        self.sessions_label = QLabel("Cash register sessions")
        self.sessions_label.setObjectName("cardTitle")
        self.transactions_label = QLabel("Transactions")
        self.transactions_label.setObjectName("cardTitle")
        self.transactions_table = _make_table(
            ["Time", "Type", "Amount", "Reference", "Description"]
        )

        self.content_layout.addWidget(self.sessions_label)
        self.content_layout.addWidget(self.sessions_table)
        self.content_layout.addWidget(self.transactions_label)
        self.content_layout.addWidget(self.transactions_table)

        self._reload()

    def _reload(self) -> None:
        service = CashRegisterService(self.session, self.current_user)
        current = service.current_session()
        if current is not None:
            expected = service.expected_closing(current)
            self._current_session_id = current.id
            self.status_label.setText(
                f"Register OPEN since {format_date(current.opened_at)}  |  "
                f"Opening {format_money(current.opened_cash)}  |  "
                f"Expected {format_money(expected)}"
            )
            self.open_btn.setVisible(False)
            self.close_btn.setVisible(True)
            self.adjust_btn.setVisible(True)
        else:
            self._current_session_id = None
            self.status_label.setText("Register is closed. Open it to start the day.")
            self.open_btn.setVisible(True)
            self.close_btn.setVisible(False)
            self.adjust_btn.setVisible(False)

        sessions = service.list_sessions()
        self.sessions_table.setRowCount(len(sessions))
        for row, session in enumerate(sessions):
            self.sessions_table.setItem(row, 0, _cell(format_date(session.opened_at)))
            self.sessions_table.setItem(row, 1, _cell(format_date(session.closed_at)))
            self.sessions_table.setItem(row, 2, _cell(format_money(session.opened_cash), True))
            self.sessions_table.setItem(row, 3, _cell(format_money(session.expected_closing), True))
            self.sessions_table.setItem(row, 4, _cell(format_money(session.actual_closing), True))
            self.sessions_table.setItem(row, 5, _cell(format_money(session.difference), True))
            self.sessions_table.setItem(
                row,
                6,
                _cell(CashSessionStatus(session.status).value.title()),
            )
            self.sessions_table.item(row, 0).setData(Qt.ItemDataRole.UserRole, session.id)

        if self._current_session_id is not None:
            self._select_session()
        else:
            self._clear_transactions()

    def _selected_session_id(self) -> int | None:
        row = self.sessions_table.currentRow()
        if row < 0:
            return None
        item = self.sessions_table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _select_session(self) -> None:
        session_id = self._selected_session_id() or self._current_session_id
        if session_id is None:
            return
        transactions = CashRegisterService(self.session, self.current_user).transactions(session_id)
        self.transactions_table.setRowCount(len(transactions))
        for row, txn in enumerate(transactions):
            self.transactions_table.setItem(row, 0, _cell(format_date(txn.created_at)))
            self.transactions_table.setItem(
                row,
                1,
                _cell(CashTransactionType(txn.transaction_type).value.replace("_", " ").title()),
            )
            self.transactions_table.setItem(row, 2, _cell(format_money(txn.amount), True))
            self.transactions_table.setItem(row, 3, _cell(txn.reference or "-"))
            self.transactions_table.setItem(row, 4, _cell(txn.description or "-"))

    def _clear_transactions(self) -> None:
        self.transactions_table.setRowCount(0)

    def _open_session(self) -> None:
        dialog = OpenSessionDialog(self)
        if not dialog.exec() or dialog.open_data is None:
            return
        try:
            CashRegisterService(self.session, self.current_user).open_session(
                opening_cash=dialog.open_data.opening_cash,
                notes=dialog.open_data.notes,
            )
            self.session.commit()
            self._reload()
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Open failed", str(exc))

    def _close_session(self) -> None:
        service = CashRegisterService(self.session, self.current_user)
        current = service.current_session()
        if current is None:
            return
        dialog = CloseSessionDialog(current, self, current_user=self.current_user)
        if not dialog.exec() or dialog.actual is None:
            return
        try:
            service.close_session(current.id, actual_closing=dialog.actual)
            self.session.commit()
            self._reload()
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Close failed", str(exc))

    def _adjust(self) -> None:
        if self._current_session_id is None:
            return
        dialog = AdjustCashDialog(self)
        if not dialog.exec() or dialog.amount is None:
            return
        try:
            CashRegisterService(self.session, self.current_user).adjust_cash(
                self._current_session_id, dialog.amount, dialog.reason
            )
            self.session.commit()
            self._reload()
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Adjustment failed", str(exc))

    def on_show(self) -> None:
        self._reload()
