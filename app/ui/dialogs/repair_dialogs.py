"""Dialogs for repairs: new ticket, parts, and the ticket workspace."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...models.enums import RepairStatus
from ...services.customer_service import CustomerService
from ...services.product_service import ProductService
from ...services.repair_service import RepairData, RepairPartData, RepairService
from ...utils.formatters import format_date, format_money
from .base import BaseDialog, show_error, show_info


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


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item


def _money_spin(maximum: float = 1_000_000_000) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(0, maximum)
    spin.setDecimals(2)
    return spin


def _populate_customers(combo: QComboBox, session, current_user=None) -> None:
    combo.clear()
    combo.addItem("Walk-in (no customer)", None)
    for customer in CustomerService(session, current_user).list():
        combo.addItem(customer.name, customer.id)


def _populate_technicians(combo: QComboBox, session, current_user=None) -> None:
    combo.clear()
    combo.addItem("Unassigned", None)
    for user in RepairService(session, current_user).technicians():
        combo.addItem(user.full_name, user.id)


class RepairDialog(BaseDialog):
    """Create a new repair ticket."""

    def __init__(self, parent: QWidget | None = None, current_user=None):
        super().__init__("New Repair Ticket", parent, ok_text="Create ticket", minimum_width=560)
        self.session = create_session()
        self.current_user = current_user
        self.repair_data: RepairData | None = None

        form = QFormLayout()
        form.setSpacing(10)
        self.customer_combo = QComboBox()
        self.device_edit = QLineEdit()
        self.imei_edit = QLineEdit()
        self.problem_edit = QPlainTextEdit()
        self.problem_edit.setFixedHeight(70)
        self.technician_combo = QComboBox()
        self.estimate_spin = _money_spin()
        self.expected_date = QDateEdit()
        self.expected_date.setCalendarPopup(True)
        self.expected_date.setDate(QDate.currentDate().addDays(3))
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setFixedHeight(60)

        _populate_customers(self.customer_combo, self.session, self.current_user)
        _populate_technicians(self.technician_combo, self.session, self.current_user)

        form.addRow("Customer", self.customer_combo)
        form.addRow("Device *", self.device_edit)
        form.addRow("IMEI / Serial", self.imei_edit)
        form.addRow("Problem description", self.problem_edit)
        form.addRow("Technician", self.technician_combo)
        form.addRow("Estimated cost", self.estimate_spin)
        form.addRow("Expected date", self.expected_date)
        form.addRow("Notes", self.notes_edit)
        self.content_layout.addLayout(form)

    def ok(self) -> bool:
        device = self.device_edit.text().strip()
        if not device:
            show_error(self, "Missing device", "Device name is required.")
            return False
        self.repair_data = RepairData(
            customer_id=self.customer_combo.currentData(),
            device_name=device,
            imei=self.imei_edit.text().strip() or None,
            problem_description=self.problem_edit.toPlainText().strip() or None,
            technician_id=self.technician_combo.currentData(),
            estimated_cost=self.estimate_spin.value(),
            expected_date=self.expected_date.date().toPython(),
            notes=self.notes_edit.toPlainText().strip() or None,
        )
        return True

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)


class AddRepairPartDialog(BaseDialog):
    """Pick a non-serialized product and quantity to consume as a part."""

    def __init__(self, parent: QWidget | None = None, current_user=None):
        super().__init__("Consume Repair Part", parent, ok_text="Add part", minimum_width=480)
        self.session = create_session()
        self.current_user = current_user
        self.part_data: RepairPartData | None = None

        form = QFormLayout()
        form.setSpacing(10)
        self.product_combo = QComboBox()
        self._load_products()
        self.quantity_spin = QSpinBox()
        self.quantity_spin.setRange(1, 1_000_000)
        self.cost_spin = _money_spin()
        self.cost_spin.setValue(0)
        form.addRow("Part (product)", self.product_combo)
        form.addRow("Quantity", self.quantity_spin)
        form.addRow("Cost price", self.cost_spin)
        self.content_layout.addLayout(form)

    def _load_products(self) -> None:
        from ...models.enums import ProductType

        products = ProductService(self.session, self.current_user).list_filtered(
            product_type=ProductType.NON_SERIALIZED, limit=1000
        )
        self.product_combo.clear()
        for product in products:
            self.product_combo.addItem(f"{product.name} ({product.sku})", product.id)

    def ok(self) -> bool:
        product_id = self.product_combo.currentData()
        if product_id is None:
            show_error(self, "No part selected", "Select a part to consume.")
            return False
        self.part_data = RepairPartData(
            product_id=product_id,
            quantity=self.quantity_spin.value(),
            cost_price=self.cost_spin.value(),
        )
        return True

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)


class RepairViewDialog(BaseDialog):
    """Inspect and work a repair ticket: edit details, parts, status."""

    def __init__(self, parent: QWidget | None, repair_id: int, current_user=None):
        super().__init__("Repair Ticket", parent, ok_text="Close", minimum_width=860)
        self.repair_id = repair_id
        self.session = create_session()
        self.current_user = current_user
        self.service = RepairService(self.session, current_user)

        self._build()
        self._reload()

    # ---- Build ----
    def _build(self) -> None:
        head = QFormLayout()
        head.setSpacing(8)
        self.ticket_label = QLabel("-")
        self.device_label = QLabel("-")
        self.customer_label = QLabel("-")
        self.imei_label = QLabel("-")
        self.status_label = QLabel("-")
        self.status_label.setObjectName("pageTitle")
        self.dates_label = QLabel("-")
        head.addRow("Ticket", self.ticket_label)
        head.addRow("Device", self.device_label)
        head.addRow("Customer", self.customer_label)
        head.addRow("IMEI", self.imei_label)
        head.addRow("Status", self.status_label)
        head.addRow("Dates", self.dates_label)
        self.content_layout.addLayout(head)

        financials = QHBoxLayout()
        self.estimate_label = QLabel("-")
        self.charge_label = QLabel("-")
        self.parts_label = QLabel("-")
        self.other_label = QLabel("-")
        self.final_label = QLabel("-")
        self.profit_label = QLabel("-")
        for label in (self.estimate_label, self.charge_label, self.parts_label,
                      self.other_label, self.final_label, self.profit_label):
            label.setObjectName("cardTitle")
            financials.addWidget(label)
        self.content_layout.addLayout(financials)

        # Editable section.
        edit_form = QFormLayout()
        edit_form.setSpacing(8)
        self.diagnosis_edit = QPlainTextEdit()
        self.diagnosis_edit.setFixedHeight(60)
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setFixedHeight(60)
        self.technician_combo = QComboBox()
        _populate_technicians(self.technician_combo, self.session)
        self.expected_date = QDateEdit()
        self.expected_date.setCalendarPopup(True)
        self.charge_spin = _money_spin()
        self.other_spin = _money_spin()
        edit_form.addRow("Diagnosis", self.diagnosis_edit)
        edit_form.addRow("Technician", self.technician_combo)
        edit_form.addRow("Expected date", self.expected_date)
        edit_form.addRow("Customer charge", self.charge_spin)
        edit_form.addRow("Other repair costs", self.other_spin)
        edit_form.addRow("Notes", self.notes_edit)
        self.content_layout.addLayout(edit_form)

        actions = QHBoxLayout()
        self.save_btn = QPushButton("Save changes")
        self.save_btn.setProperty("class", "primary")
        self.save_btn.clicked.connect(self._save)
        self.add_part_btn = QPushButton("Consume part")
        self.add_part_btn.clicked.connect(self._add_part)
        self.remove_part_btn = QPushButton("Remove selected part")
        self.remove_part_btn.clicked.connect(self._remove_part)
        actions.addWidget(self.save_btn)
        actions.addWidget(self.add_part_btn)
        actions.addWidget(self.remove_part_btn)
        actions.addStretch(1)
        self.content_layout.addLayout(actions)

        self.parts_table = _make_table(["Part", "SKU", "Qty", "Cost", "Line total"])
        self.content_layout.addWidget(self.parts_table)

        status_row = QHBoxLayout()
        self.status_combo = QComboBox()
        for status in RepairStatus:
            self.status_combo.addItem(status.value.replace("_", " ").title(), status)
        self.apply_status_btn = QPushButton("Apply status")
        self.apply_status_btn.setProperty("class", "primary")
        self.apply_status_btn.clicked.connect(self._apply_status)
        status_row.addWidget(QLabel("Move to:"))
        status_row.addWidget(self.status_combo)
        status_row.addWidget(self.apply_status_btn)
        status_row.addStretch(1)
        self.content_layout.addLayout(status_row)

    # ---- Data ----
    def _repair(self):
        return self.service.get(self.repair_id)

    def _reload(self) -> None:
        repair = self._repair()
        self.ticket_label.setText(repair.ticket_number)
        self.device_label.setText(repair.device_name)
        self.customer_label.setText(repair.customer.name if repair.customer else "-")
        self.imei_label.setText(repair.imei or "-")
        self.status_label.setText(RepairStatus(repair.status).value.replace("_", " ").title())
        self.dates_label.setText(
            f"Received {format_date(repair.received_date)}  |  "
            f"Expected {format_date(repair.expected_date)}  |  "
            f"Completed {format_date(repair.completed_date)}  |  "
            f"Delivered {format_date(repair.delivered_date)}"
        )
        self.estimate_label.setText(f"Est: {format_money(repair.estimated_cost)}")
        self.charge_label.setText(f"Charge: {format_money(repair.customer_charge)}")
        self.parts_label.setText(f"Parts: {format_money(repair.parts_cost)}")
        self.other_label.setText(f"Other: {format_money(repair.other_costs)}")
        self.final_label.setText(f"Final: {format_money(repair.final_cost)}")
        self.profit_label.setText(f"Profit: {format_money(self.service.profit(repair))}")

        self.diagnosis_edit.setPlainText(repair.diagnosis or "")
        self.notes_edit.setPlainText(repair.notes or "")
        self.technician_combo.blockSignals(True)
        idx = self.technician_combo.findData(repair.technician_id)
        self.technician_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.technician_combo.blockSignals(False)
        if repair.expected_date:
            self.expected_date.setDate(QDate(repair.expected_date.year,
                                             repair.expected_date.month,
                                             repair.expected_date.day))
        self.charge_spin.setValue(float(repair.customer_charge or 0))
        self.other_spin.setValue(float(repair.other_costs or 0))

        terminal = RepairStatus(repair.status) in {
            RepairStatus.DELIVERED, RepairStatus.CANCELLED
        }
        for widget in (self.save_btn, self.add_part_btn, self.remove_part_btn,
                       self.apply_status_btn, self.diagnosis_edit, self.notes_edit,
                       self.technician_combo, self.expected_date, self.charge_spin,
                       self.other_spin):
            widget.setEnabled(not terminal)
        self.status_combo.setEnabled(not terminal)

        self._reload_parts(repair)

    def _reload_parts(self, repair) -> None:
        self.parts_table.setRowCount(len(repair.parts))
        for row, part in enumerate(repair.parts):
            self.parts_table.setItem(row, 0, _cell(part.product.name if part.product else "-"))
            self.parts_table.setItem(row, 1, _cell(part.product.sku if part.product else "-"))
            self.parts_table.setItem(row, 2, _cell(str(part.quantity)))
            self.parts_table.setItem(row, 3, _cell(format_money(part.cost_price)))
            self.parts_table.setItem(row, 4, _cell(format_money(part.line_total)))
            self.parts_table.item(row, 0).setData(Qt.ItemDataRole.UserRole, part.id)

    # ---- Actions ----
    def _save(self) -> None:
        try:
            expected = self.expected_date.date().toPython()
            self.service.update_details(
                self.repair_id,
                diagnosis=self.diagnosis_edit.toPlainText().strip() or None,
                notes=self.notes_edit.toPlainText().strip() or None,
                technician_id=self.technician_combo.currentData(),
                expected_date=expected,
                customer_charge=self.charge_spin.value(),
                other_costs=self.other_spin.value(),
            )
            self.session.commit()
            self._reload()
            show_info(self, "Saved", "Repair ticket updated.")
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Save failed", str(exc))

    def _add_part(self) -> None:
        dialog = AddRepairPartDialog(self, current_user=self.current_user)
        if not dialog.exec() or dialog.part_data is None:
            return
        try:
            self.service.consume_part(
                self.repair_id,
                dialog.part_data.product_id,
                dialog.part_data.quantity,
                dialog.part_data.cost_price,
            )
            self.session.commit()
            self._reload()
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Part not consumed", str(exc))

    def _remove_part(self) -> None:
        row = self.parts_table.currentRow()
        if row < 0:
            return
        part_id = self.parts_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        try:
            self.service.remove_part(self.repair_id, part_id)
            self.session.commit()
            self._reload()
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Part not removed", str(exc))

    def _apply_status(self) -> None:
        new_status = self.status_combo.currentData()
        if new_status is None:
            return
        try:
            self.service.change_status(self.repair_id, new_status)
            self.session.commit()
            self._reload()
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Status change failed", str(exc))

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)
