"""Warranties page: tracking, expiry alerts and claims."""

from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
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
from ...models.enums import WarrantyStatus
from ...services.warranty_service import WarrantyService
from ...utils.formatters import format_date
from ..components.date_filter import DateFilterBar
from ..dialogs.base import show_error
from ..dialogs.warranty_dialogs import WarrantyDialog, WarrantyViewDialog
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


class WarrantiesPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Warranty Claims",
            "Warranty tracking, expirations and service claims.",
            parent=parent,
            current_user=current_user,
        )
        self.session = create_session()

        toolbar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search product, SKU, customer, phone...")
        self.status_combo = QComboBox()
        self.expiring_check = QCheckBox("Expiring soon (30 days)")
        self.new_btn = QPushButton("New warranty")
        self.new_btn.setProperty("class", "primary")
        self.view_btn = QPushButton("View")
        self.count_label = QLabel()
        self.count_label.setObjectName("cardTitle")

        self.search_edit.textChanged.connect(self._reload)
        self.status_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.expiring_check.toggled.connect(lambda _: self._reload())
        self.new_btn.clicked.connect(self._new)
        self.view_btn.clicked.connect(self._view)

        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.status_combo)
        toolbar.addWidget(self.expiring_check)
        toolbar.addWidget(self.new_btn)
        toolbar.addWidget(self.view_btn)
        self.content_layout.addLayout(toolbar)

        self.date_filter = DateFilterBar()
        self.date_filter.filter_changed.connect(self._reload)
        self.content_layout.addWidget(self.date_filter)

        self.table = _make_table(
            ["Product", "IMEI", "Customer", "Sale", "Start", "End", "Status", "Days left"]
        )
        self.table.doubleClicked.connect(lambda _: self._view())
        self.content_layout.addWidget(self.table)
        self.content_layout.addWidget(self.count_label)

        self._reload_meta()
        self._reload()

    def _reload_meta(self) -> None:
        self.status_combo.blockSignals(True)
        self.status_combo.clear()
        self.status_combo.addItem("All statuses", None)
        for status in WarrantyStatus:
            self.status_combo.addItem(status.value.title(), status.value)
        self.status_combo.blockSignals(False)

    def _reload(self) -> None:
        status_value = self.status_combo.currentData()
        status = WarrantyStatus(status_value) if status_value else None
        warranties = WarrantyService(self.session, self.current_user).list(
            search=self.search_edit.text(),
            status=status,
            expiring_within_days=30 if self.expiring_check.isChecked() else None,
        )
        if self.date_filter.start:
            start_date = self.date_filter.start.date()
            warranties = [w for w in warranties if w.warranty_start and w.warranty_start >= start_date]
        if self.date_filter.end:
            end_date = self.date_filter.end.date()
            warranties = [w for w in warranties if w.warranty_start and w.warranty_start < end_date]
        self.session.commit()
        today = date.today()
        self.table.setRowCount(len(warranties))
        for row, warranty in enumerate(warranties):
            unit = warranty.product_unit
            remaining = (warranty.warranty_end - today).days
            self.table.setItem(row, 0, _cell(warranty.product.name if warranty.product else "-"))
            self.table.setItem(row, 1, _cell(unit.imei1 if unit else "-"))
            self.table.setItem(row, 2, _cell(warranty.customer.name if warranty.customer else "-"))
            self.table.setItem(row, 3, _cell(warranty.sale.invoice_number if warranty.sale else "-"))
            self.table.setItem(row, 4, _cell(format_date(warranty.warranty_start)))
            self.table.setItem(row, 5, _cell(format_date(warranty.warranty_end)))
            self.table.setItem(row, 6, _cell(WarrantyStatus(warranty.status).value.title()))
            days_text = str(max(remaining, 0)) if remaining >= 0 else "expired"
            self.table.setItem(row, 7, _cell(days_text))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, warranty.id)

        active = sum(
            1
            for w in warranties
            if WarrantyStatus(w.status) == WarrantyStatus.ACTIVE
        )
        self.count_label.setText(
            f"{len(warranties)} warranty record(s)  |  {active} active"
        )

    def _selected_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _new(self) -> None:
        dialog = WarrantyDialog(self, current_user=self.current_user)
        if not dialog.exec() or dialog.warranty_data is None:
            return
        try:
            WarrantyService(self.session, self.current_user).create(dialog.warranty_data)
            self.session.commit()
            self._reload()
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Warranty failed", str(exc))

    def _view(self) -> None:
        warranty_id = self._selected_id()
        if warranty_id is None:
            return
        dialog = WarrantyViewDialog(self, warranty_id, current_user=self.current_user)
        dialog.exec()
        self.session.expire_all()
        self._reload()

    def on_show(self) -> None:
        self._reload_meta()
        self._reload()
