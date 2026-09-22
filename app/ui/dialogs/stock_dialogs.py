"""Dialogs for stock adjustment and serialized-unit (IMEI) registration."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.exceptions import MobixError
from ...models.enums import UnitStatus
from ...models.product import Product
from ...services.inventory_service import InventoryService
from ...services.unit_service import ProductUnitService, UnitData
from ...utils.formatters import format_money
from ..dialogs.base import BaseDialog


class AdjustStockDialog(BaseDialog):
    """Absolute quantity adjustment for a NON-SERIALIZED product."""

    def __init__(self, parent: QWidget | None, product: Product, current_user=None):
        super().__init__("Adjust stock", parent, ok_text="Save adjustment")
        self.product = product
        self.inventory = InventoryService(current_user=current_user)

        info = QLabel(
            f"<b>{product.name}</b><br>{product.sku} &mdash; {product.category.name if product.category else 'No category'}"
        )
        info.setWordWrap(True)
        self.content_layout.addWidget(info)

        self.current_label = QLabel()
        self.content_layout.addWidget(self.current_label)

        form = QFormLayout()
        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(0, 1_000_000)
        self.qty_spin.setValue(self.inventory.inv_repo.quantity(product.id))
        self.qty_spin.setMinimumHeight(40)
        form.addRow("New quantity:", self.qty_spin)

        self.reason_edit = QLineEdit()
        self.reason_edit.setPlaceholderText("e.g. Opening stock, physical count...")
        self.reason_edit.setMinimumHeight(40)
        form.addRow("Reason:", self.reason_edit)
        self.content_layout.addLayout(form)

        note = QLabel("This change will be logged as a stock movement.")
        note.setObjectName("muted")
        self.content_layout.addWidget(note)

        self._refresh()
        self.qty_spin.valueChanged.connect(self._refresh)

    def _refresh(self) -> None:
        current = self.inventory.inv_repo.quantity(self.product.id)
        self.current_label.setText(
            f"Current stock: <b>{current}</b> &nbsp;&nbsp; New: <b>{self.qty_spin.value()}</b>"
        )

    def ok(self) -> bool:
        new_quantity = self.qty_spin.value()
        try:
            self.inventory.adjust_stock(
                self.product,
                new_quantity,
                reason=self.reason_edit.text(),
            )
            self.inventory.commit()
        except MobixError as exc:
            self.inventory.rollback()
            QMessageBox.warning(self, "Adjustment failed", str(exc))
            return False
        return True

    def closeEvent(self, event):  # noqa: N802
        self.inventory.close()
        super().closeEvent(event)


class RegisterUnitsDialog(BaseDialog):
    """Register serialized units (IMEI/serial) for a SERIALIZED product."""

    COLUMNS = ["IMEI 1", "IMEI 2", "Serial", "Purchase price", "Selling price"]

    def __init__(self, parent: QWidget | None, product: Product, current_user=None):
        super().__init__("Register units", parent, ok_text="Register units", minimum_width=680)
        self.product = product
        self.units_service = ProductUnitService(current_user=current_user)

        info = QLabel(
            f"<b>{product.name}</b><br>{product.sku} &mdash; serialized (tracked per unit)"
        )
        info.setWordWrap(True)
        self.content_layout.addWidget(info)

        self.table = QTableWidget(1, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.verticalHeader().setMinimumSectionSize(44)
        self.table.setRowHeight(0, 44)
        self.table.setMinimumHeight(140)
        self.content_layout.addWidget(self.table)

        buttons = QHBoxLayout()
        add_row_btn = QPushButton("Add row")
        add_row_btn.clicked.connect(self._add_row)
        remove_row_btn = QPushButton("Remove row")
        remove_row_btn.clicked.connect(self._remove_row)
        buttons.addWidget(add_row_btn)
        buttons.addWidget(remove_row_btn)
        buttons.addStretch(1)
        self.content_layout.addLayout(buttons)

        hint = QLabel("IMEI must be exactly 15 digits. Leave extra fields empty if not used.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        self.content_layout.addWidget(hint)

    def _add_row(self) -> None:
        self.table.insertRow(self.table.rowCount())
        self.table.setRowHeight(self.table.rowCount() - 1, 44)

    def _remove_row(self) -> None:
        row = self.table.currentRow()
        if row >= 0 and self.table.rowCount() > 1:
            self.table.removeRow(row)

    def _row_data(self, row: int) -> UnitData:
        def cell(col: int) -> str:
            item = self.table.item(row, col)
            return (item.text() if item else "").strip()

        def to_float(value: str) -> float | None:
            if not value:
                return None
            return float(value.replace(",", ""))

        return UnitData(
            imei1=cell(0) or None,
            imei2=cell(1) or None,
            serial_number=cell(2) or None,
            purchase_price=to_float(cell(3)),
            selling_price=to_float(cell(4)),
        )

    def ok(self) -> bool:
        units: list[UnitData] = []
        for row in range(self.table.rowCount()):
            data = self._row_data(row)
            if not (data.imei1 or data.imei2 or data.serial_number):
                continue
            units.append(data)
        if not units:
            QMessageBox.warning(self, "No units", "Enter at least one unit.")
            return False
        try:
            self.units_service.register_units(self.product, units)
            self.units_service.commit()
        except MobixError as exc:
            QMessageBox.warning(self, "Registration failed", str(exc))
            return False
        return True

    def closeEvent(self, event):  # noqa: N802
        self.units_service.close()
        super().closeEvent(event)


class UnitStatusDialog(BaseDialog):
    """Change the status of a single serialized unit."""

    STATUS_LABELS = {
        UnitStatus.RESERVED: "Reserved",
        UnitStatus.IN_STOCK: "Back to stock",
        UnitStatus.DAMAGED: "Damaged",
        UnitStatus.LOST: "Lost",
        UnitStatus.RETURNED: "Returned",
        UnitStatus.REPAIRED: "Repaired",
    }

    def __init__(self, parent: QWidget | None, product_name: str, imei: str, current: UnitStatus, current_user=None):
        super().__init__("Change unit status", parent, ok_text="Update status")
        self.units_service = ProductUnitService(current_user=current_user)
        self.unit_id: int | None = None
        self.target_status = current

        info = QLabel(f"<b>{product_name}</b><br>IMEI: {imei} &nbsp;&middot;&nbsp; Status: {current.value}")
        info.setWordWrap(True)
        self.content_layout.addWidget(info)

        self.status_combo = QComboBox()
        for status, label in self.STATUS_LABELS.items():
            if status == current:
                continue
            self.status_combo.addItem(label, status)
        self.content_layout.addWidget(self.status_combo)

        self.reason_edit = QLineEdit()
        self.reason_edit.setPlaceholderText("Reason (optional)")
        self.content_layout.addWidget(self.reason_edit)

        self.status_combo.currentIndexChanged.connect(self._update)
        self._update()

    def _update(self) -> None:
        self.target_status = self.status_combo.currentData()

    def ok(self) -> bool:
        if self.unit_id is None or self.target_status is None:
            return False
        try:
            self.units_service.change_status(
                self.units_service.get(self.unit_id),
                self.target_status,
                reason=self.reason_edit.text(),
            )
            self.units_service.commit()
        except MobixError as exc:
            QMessageBox.warning(self, "Update failed", str(exc))
            return False
        return True

    def closeEvent(self, event):  # noqa: N802
        self.units_service.close()
        super().closeEvent(event)
