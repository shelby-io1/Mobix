"""Expenses page: record, filter and summarise expenses."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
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
from ...services.expense_service import ExpenseService
from ...utils.formatters import format_date, format_money
from ...utils.report_exporter import export_report_pdf, report_shop_name
from ..components.date_filter import DateFilterBar
from ..dialogs.base import show_error
from ..dialogs.expense_dialogs import ExpenseDialog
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


class ExpensesPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Expenses",
            "Record and track operating expenses by category.",
            parent=parent,
            current_user=current_user,
        )
        self.session = create_session()

        toolbar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search category, description, reference...")
        self.category_combo = QComboBox()
        self.new_btn = QPushButton("Record expense")
        self.new_btn.setProperty("class", "primary")
        self.summary_label = QLabel()
        self.summary_label.setObjectName("cardTitle")

        self.search_edit.textChanged.connect(self._reload)
        self.category_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.new_btn.clicked.connect(self._new)
        self.print_btn = QPushButton("Print")
        self.print_btn.clicked.connect(self._print)

        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.category_combo)
        toolbar.addWidget(self.print_btn)
        toolbar.addWidget(self.new_btn)
        self.content_layout.addLayout(toolbar)

        self.date_filter = DateFilterBar()
        self.date_filter.filter_changed.connect(self._reload)
        self.content_layout.addWidget(self.date_filter)

        self.table = _make_table(
            ["Date", "Category", "Description", "Reference", "Method", "Amount"]
        )
        self.content_layout.addWidget(self.table)
        self.content_layout.addWidget(self.summary_label)

        self._reload_meta()
        self._reload()

    def _reload_meta(self) -> None:
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        self.category_combo.addItem("All categories", None)
        for category in ExpenseService.categories():
            self.category_combo.addItem(category, category)
        self.category_combo.blockSignals(False)

    def _reload(self) -> None:
        service = ExpenseService(self.session, self.current_user)
        expenses = service.list(
            search=self.search_edit.text(),
            category=self.category_combo.currentData(),
            start=self.date_filter.start,
            end=self.date_filter.end,
        )
        self.table.setRowCount(len(expenses))
        for row, expense in enumerate(expenses):
            self.table.setItem(row, 0, _cell(format_date(expense.expense_date)))
            self.table.setItem(row, 1, _cell(expense.category))
            self.table.setItem(row, 2, _cell(expense.description or "-"))
            self.table.setItem(row, 3, _cell(expense.reference or "-"))
            self.table.setItem(
                row,
                4,
                _cell(PaymentMethod(expense.payment_method).value.replace("_", " ").title()),
            )
            self.table.setItem(row, 5, _cell(format_money(expense.amount)))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, expense.id)

        summary = service.summary(start=self.date_filter.start, end=self.date_filter.end)
        self.summary_label.setText(
            f"{len(expenses)} expense(s)  |  Total {format_money(summary['total'])}"
        )

    def _new(self) -> None:
        dialog = ExpenseDialog(self)
        if not dialog.exec() or dialog.expense_data is None:
            return
        try:
            ExpenseService(self.session, self.current_user).create(dialog.expense_data)
            self.session.commit()
            self._reload()
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Expense failed", str(exc))

    def _print(self) -> None:
        import subprocess
        import sys

        try:
            service = ExpenseService(self.session, self.current_user)
            expenses = service.list(
                search=self.search_edit.text(),
                category=self.category_combo.currentData(),
                start=self.date_filter.start,
                end=self.date_filter.end,
            )
            columns = ["Date", "Category", "Description", "Reference", "Method", "Amount"]
            rows = []
            for expense in expenses:
                rows.append([
                    format_date(expense.expense_date),
                    expense.category,
                    expense.description or "-",
                    expense.reference or "-",
                    PaymentMethod(expense.payment_method).value.replace("_", " ").title(),
                    format_money(expense.amount),
                ])
            path = export_report_pdf("Expenses", columns, rows, shop_name=report_shop_name(self.session))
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
