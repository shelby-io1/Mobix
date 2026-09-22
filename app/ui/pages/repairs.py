"""Repairs page: list tickets, create new, and open the ticket workspace."""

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
from ...models.enums import RepairStatus
from ...services.repair_service import RepairService
from ...utils.formatters import format_date, format_money
from ..components.date_filter import DateFilterBar
from ..dialogs.base import show_error
from ..dialogs.repair_dialogs import RepairDialog, RepairViewDialog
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


class RepairsPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Repairs",
            "Repair tickets, technicians, parts consumption and profit.",
            parent=parent,
            current_user=current_user,
        )
        self.session = create_session()

        toolbar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search ticket #, customer, device, IMEI...")
        self.status_combo = QComboBox()
        self.technician_combo = QComboBox()
        self.new_btn = QPushButton("New ticket")
        self.new_btn.setProperty("class", "primary")
        self.view_btn = QPushButton("Open")
        self.summary_label = QLabel()
        self.summary_label.setObjectName("cardTitle")

        self.search_edit.textChanged.connect(self._reload)
        self.status_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.technician_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.new_btn.clicked.connect(self._new)
        self.view_btn.clicked.connect(self._view)

        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.status_combo)
        toolbar.addWidget(self.technician_combo)
        toolbar.addWidget(self.new_btn)
        toolbar.addWidget(self.view_btn)
        self.content_layout.addLayout(toolbar)

        self.date_filter = DateFilterBar()
        self.date_filter.filter_changed.connect(self._reload)
        self.content_layout.addWidget(self.date_filter)

        self.table = _make_table(
            ["Ticket", "Received", "Customer", "Device", "IMEI", "Technician",
             "Status", "Charge", "Parts", "Profit"]
        )
        self.table.doubleClicked.connect(lambda _: self._view())
        self.content_layout.addWidget(self.table)
        self.content_layout.addWidget(self.summary_label)

        self._reload_meta()
        self._reload()

    def _reload_meta(self) -> None:
        self.status_combo.blockSignals(True)
        self.status_combo.clear()
        self.status_combo.addItem("All statuses", None)
        for status in RepairStatus:
            self.status_combo.addItem(
                status.value.replace("_", " ").title(), status.value
            )
        self.status_combo.blockSignals(False)

        self.technician_combo.blockSignals(True)
        self.technician_combo.clear()
        self.technician_combo.addItem("All technicians", None)
        for user in RepairService(self.session, self.current_user).technicians():
            self.technician_combo.addItem(user.full_name, user.id)
        self.technician_combo.blockSignals(False)

    def _reload(self) -> None:
        status_value = self.status_combo.currentData()
        status = RepairStatus(status_value) if status_value else None
        repairs = RepairService(self.session, self.current_user).list(
            search=self.search_edit.text(),
            status=status,
            technician_id=self.technician_combo.currentData(),
        )
        if self.date_filter.start:
            repairs = [r for r in repairs if r.received_date and r.received_date >= self.date_filter.start]
        if self.date_filter.end:
            repairs = [r for r in repairs if r.received_date and r.received_date < self.date_filter.end]
        self.table.setRowCount(len(repairs))
        for row, repair in enumerate(repairs):
            self.table.setItem(row, 0, _cell(repair.ticket_number))
            self.table.setItem(row, 1, _cell(format_date(repair.received_date)))
            self.table.setItem(row, 2, _cell(repair.customer.name if repair.customer else "-"))
            self.table.setItem(row, 3, _cell(repair.device_name))
            self.table.setItem(row, 4, _cell(repair.imei or "-"))
            self.table.setItem(row, 5, _cell(repair.technician.full_name if repair.technician else "-"))
            self.table.setItem(
                row, 6, _cell(RepairStatus(repair.status).value.replace("_", " ").title())
            )
            self.table.setItem(row, 7, _cell(format_money(repair.customer_charge)))
            self.table.setItem(row, 8, _cell(format_money(repair.parts_cost)))
            self.table.setItem(row, 9, _cell(format_money(repair.profit)))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, repair.id)

        summary = RepairService(self.session, self.current_user).summary()
        self.summary_label.setText(
            f"{summary['total']} ticket(s)  |  {summary['pending']} pending  |  "
            f"Revenue {format_money(summary['revenue'])}  |  "
            f"Profit {format_money(summary['profit'])}"
        )

    def _selected_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _new(self) -> None:
        dialog = RepairDialog(self, current_user=self.current_user)
        if not dialog.exec() or dialog.repair_data is None:
            return
        try:
            RepairService(self.session, self.current_user).create(dialog.repair_data)
            self.session.commit()
            self._reload()
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Ticket failed", str(exc))

    def _view(self) -> None:
        repair_id = self._selected_id()
        if repair_id is None:
            return
        dialog = RepairViewDialog(self, repair_id, current_user=self.current_user)
        dialog.exec()
        self.session.expire_all()
        self._reload()

    def on_show(self) -> None:
        self._reload_meta()
        self._reload()
