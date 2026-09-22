"""Inventory pages: Stock levels, IMEI management and Stock Movements."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from ...core.database import create_session
from ...models.enums import MovementType, ProductType, UnitStatus
from ...models.user import User
from ...services.category_service import CategoryService
from ...services.inventory_service import InventoryService
from ...services.product_service import ProductService
from ...services.unit_service import ProductUnitService
from ...utils.formatters import format_date, format_money
from ...utils.report_exporter import export_report_pdf, report_shop_name
from ..components.date_filter import DateFilterBar
from ..dialogs.base import show_error, show_warning
from ..dialogs.stock_dialogs import AdjustStockDialog, RegisterUnitsDialog, UnitStatusDialog
from .base import BasePage

MOVEMENT_LABELS = {
    MovementType.PURCHASE: "Purchase",
    MovementType.SALE: "Sale",
    MovementType.RETURN: "Return",
    MovementType.ADJUSTMENT: "Adjustment",
    MovementType.TRANSFER_IN: "Transfer in",
    MovementType.TRANSFER_OUT: "Transfer out",
    MovementType.DAMAGE: "Damage",
    MovementType.LOSS: "Loss",
    MovementType.REPAIR_USAGE: "Repair usage",
    MovementType.REPAIR_RETURN: "Repair return",
}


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


def _row(text: str, alignment=Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(alignment)
    return item


def _product_status(quantity: int, minimum: int) -> str:
    if quantity == 0:
        return "Out of stock"
    if minimum > 0 and quantity <= minimum:
        return "Low"
    return "In stock"


class StockPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__("Stock", "Current stock levels and alerts.", parent=parent, current_user=current_user)
        self.session = create_session()

        toolbar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search product...")
        self.category_combo = QComboBox()
        self.status_combo = QComboBox()
        self.status_combo.addItem("All", None)
        self.status_combo.addItem("In stock", "In stock")
        self.status_combo.addItem("Low", "Low")
        self.status_combo.addItem("Out of stock", "Out of stock")

        self.adjust_btn = QPushButton("Adjust stock")
        self.units_btn = QPushButton("Add units (IMEI)")
        self.adjust_btn.setProperty("class", "primary")
        self.units_btn.setProperty("class", "primary")

        self.search_edit.textChanged.connect(self._reload)
        self.category_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.status_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.adjust_btn.clicked.connect(self._adjust)
        self.units_btn.clicked.connect(self._add_units)
        self.print_btn = QPushButton("Print")
        self.print_btn.setEnabled(not self._print_disabled)
        self.print_btn.clicked.connect(self._print)

        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.category_combo)
        toolbar.addWidget(self.status_combo)
        toolbar.addWidget(self.print_btn)
        toolbar.addWidget(self.adjust_btn)
        toolbar.addWidget(self.units_btn)
        self.content_layout.addLayout(toolbar)

        self.table = _make_table(
            ["SKU", "Name", "Category", "Type", "Available", "Min", "Status"]
        )
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.content_layout.addWidget(self.table, 1)

        self._reload_combos()
        self._reload()

    def _reload_combos(self) -> None:
        current = self.category_combo.currentData()
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        self.category_combo.addItem("All categories", None)
        for category in CategoryService(self.session, self.current_user).list():
            self.category_combo.addItem(category.name, category.id)
        index = self.category_combo.findData(current)
        self.category_combo.setCurrentIndex(index if index >= 0 else 0)
        self.category_combo.blockSignals(False)

    def _reload(self) -> None:
        products = ProductService(self.session, self.current_user).list_filtered(
            search=self.search_edit.text(),
            category_id=self.category_combo.currentData(),
        )
        inventory = InventoryService(self.session, self.current_user)
        stock = inventory.stock_for_products(list(products))

        status_filter = self.status_combo.currentData()
        self.table.setRowCount(0)
        for product in products:
            quantity = stock.get(product.id, 0)
            status = _product_status(quantity, product.minimum_stock or 0)
            if status_filter and status != status_filter:
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, _row(product.sku))
            self.table.setItem(row, 1, _row(product.name))
            self.table.setItem(row, 2, _row(product.category.name if product.category else ""))
            self.table.setItem(row, 3, _row(
                "Serialized" if product.product_type == ProductType.SERIALIZED else "Non-serialized"
            ))
            self.table.setItem(row, 4, _row(str(quantity)))
            self.table.setItem(row, 5, _row(str(product.minimum_stock or 0)))
            self.table.setItem(row, 6, _row(status))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, product.id)

    def _selected_product(self) -> Product | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        product_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        return ProductService(self.session, self.current_user).get(product_id) if product_id else None

    def _update_buttons(self) -> None:
        product = self._selected_product()
        serialized = bool(product and product.product_type == ProductType.SERIALIZED)
        self.adjust_btn.setEnabled(bool(product) and not serialized)
        self.units_btn.setEnabled(bool(product) and serialized)

    def _adjust(self) -> None:
        product = self._selected_product()
        if product is None:
            return
        dialog = AdjustStockDialog(self, product, current_user=self.current_user)
        if dialog.exec():
            self.session.commit()
            self._reload()

    def _add_units(self) -> None:
        product = self._selected_product()
        if product is None:
            return
        dialog = RegisterUnitsDialog(self, product, current_user=self.current_user)
        if dialog.exec():
            self.session.commit()
            self._reload()

    def _print(self) -> None:
        import subprocess
        import sys

        try:
            products = ProductService(self.session, self.current_user).list_filtered(
                search=self.search_edit.text(),
                category_id=self.category_combo.currentData(),
            )
            inventory = InventoryService(self.session, self.current_user)
            stock = inventory.stock_for_products(list(products))
            status_filter = self.status_combo.currentData()
            columns = ["SKU", "Name", "Category", "Type", "Available", "Min", "Status"]
            rows = []
            for product in products:
                quantity = stock.get(product.id, 0)
                status = _product_status(quantity, product.minimum_stock or 0)
                if status_filter and status != status_filter:
                    continue
                rows.append([
                    product.sku,
                    product.name,
                    product.category.name if product.category else "",
                    "Serialized" if product.product_type == ProductType.SERIALIZED else "Non-serialized",
                    str(quantity),
                    str(product.minimum_stock or 0),
                    status,
                ])
            path = export_report_pdf("Stock", columns, rows, shop_name=report_shop_name(self.session))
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
        self._reload_combos()
        self._reload()


class ImeiPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "IMEI Management",
            "Track serialized inventory by IMEI and serial number.",
            parent=parent,
            current_user=current_user,
        )
        self.session = create_session()

        toolbar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search IMEI or serial...")
        self.product_combo = QComboBox()
        self.status_combo = QComboBox()
        self.status_combo.addItem("All statuses", None)
        for status in UnitStatus:
            self.status_combo.addItem(status.value.replace("_", " ").title(), status)

        self.register_btn = QPushButton("Register units")
        self.status_btn = QPushButton("Change status")
        self.register_btn.setProperty("class", "primary")

        self.search_edit.textChanged.connect(self._reload)
        self.product_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.status_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.register_btn.clicked.connect(self._register)
        self.status_btn.clicked.connect(self._change_status)

        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.product_combo)
        toolbar.addWidget(self.status_combo)
        toolbar.addWidget(self.register_btn)
        toolbar.addWidget(self.status_btn)
        self.content_layout.addLayout(toolbar)

        self.table = _make_table(
            ["IMEI 1", "IMEI 2", "Serial", "Product", "Purchase", "Selling", "Status", "Warranty end", "Registered"]
        )
        self.content_layout.addWidget(self.table, 1)

        self._reload_combos()
        self._reload()

    def _reload_combos(self) -> None:
        current = self.product_combo.currentData()
        self.product_combo.blockSignals(True)
        self.product_combo.clear()
        self.product_combo.addItem("All products", None)
        for product in ProductService(self.session, self.current_user).list_filtered(product_type=ProductType.SERIALIZED):
            self.product_combo.addItem(product.name, product.id)
        index = self.product_combo.findData(current)
        self.product_combo.setCurrentIndex(index if index >= 0 else 0)
        self.product_combo.blockSignals(False)

    def _reload(self) -> None:
        units = ProductUnitService(self.session, self.current_user).list_units(
            search=self.search_edit.text(),
            product_id=self.product_combo.currentData(),
            status=self.status_combo.currentData(),
        )
        product_names = {
            p.id: p.name for p in ProductService(self.session, self.current_user).list()
        }
        self.table.setRowCount(len(units))
        for row, unit in enumerate(units):
            self.table.setItem(row, 0, _row(unit.imei1 or "-"))
            self.table.setItem(row, 1, _row(unit.imei2 or "-"))
            self.table.setItem(row, 2, _row(unit.serial_number or "-"))
            self.table.setItem(row, 3, _row(product_names.get(unit.product_id, "")))
            self.table.setItem(row, 4, _row(format_money(unit.purchase_price)))
            self.table.setItem(row, 5, _row(format_money(unit.selling_price)))
            self.table.setItem(row, 6, _row(unit.status.value.replace("_", " ").title()))
            self.table.setItem(row, 7, _row(format_date(unit.warranty_end)))
            self.table.setItem(row, 8, _row(format_date(unit.created_at)))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, unit.id)

    def _selected_unit(self):
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        unit_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        return ProductUnitService(self.session, self.current_user).get(unit_id) if unit_id else None

    def _register(self) -> None:
        product_id = self.product_combo.currentData()
        if product_id is None:
            show_warning(self, "Select product", "Select a serialized product to register units.")
            return
        product = ProductService(self.session, self.current_user).get(product_id)
        dialog = RegisterUnitsDialog(self, product, current_user=self.current_user)
        if dialog.exec():
            self.session.commit()
            self._reload()

    def _change_status(self) -> None:
        unit = self._selected_unit()
        if unit is None:
            return
        product = ProductService(self.session, self.current_user).get(unit.product_id)
        dialog = UnitStatusDialog(self, product.name, unit.imei1 or unit.serial_number or "-", unit.status, current_user=self.current_user)
        dialog.unit_id = unit.id
        if dialog.exec():
            self.session.commit()
            self._reload()

    def on_show(self) -> None:
        self._reload_combos()
        self._reload()


class MovementsPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__("Stock Movements", "Full history of stock changes.", parent=parent, current_user=current_user)
        self.session = create_session()

        toolbar = QHBoxLayout()
        self.product_combo = QComboBox()
        self.type_combo = QComboBox()
        self.type_combo.addItem("All types", None)
        for movement in MovementType:
            self.type_combo.addItem(MOVEMENT_LABELS.get(movement, movement.value), movement)

        self.product_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.type_combo.currentIndexChanged.connect(lambda _: self._reload())

        toolbar.addWidget(self.product_combo)
        toolbar.addWidget(self.type_combo)
        toolbar.addStretch(1)
        self.content_layout.addLayout(toolbar)

        self.date_filter = DateFilterBar()
        self.date_filter.filter_changed.connect(self._reload)
        self.content_layout.addWidget(self.date_filter)

        self.table = _make_table(
            ["Timestamp", "Type", "Product", "Qty", "Reference", "Reason", "User"]
        )
        self.content_layout.addWidget(self.table, 1)

        self._reload_combos()
        self._reload()

    def _reload_combos(self) -> None:
        current = self.product_combo.currentData()
        self.product_combo.blockSignals(True)
        self.product_combo.clear()
        self.product_combo.addItem("All products", None)
        for product in ProductService(self.session, self.current_user).list():
            self.product_combo.addItem(product.name, product.id)
        index = self.product_combo.findData(current)
        self.product_combo.setCurrentIndex(index if index >= 0 else 0)
        self.product_combo.blockSignals(False)

    def _reload(self) -> None:
        inventory = InventoryService(self.session, self.current_user)
        movements = inventory.list_movements(
            product_id=self.product_combo.currentData(),
            movement_type=self.type_combo.currentData(),
            limit=1000,
        )
        if self.date_filter.start:
            movements = [m for m in movements if m.timestamp and m.timestamp >= self.date_filter.start]
        if self.date_filter.end:
            movements = [m for m in movements if m.timestamp and m.timestamp < self.date_filter.end]
        product_names = {p.id: p.name for p in ProductService(self.session, self.current_user).list()}
        user_names = {
            user.id: user.full_name
            for user in self.session.query(User).all()
        }
        self.table.setRowCount(len(movements))
        for row, movement in enumerate(movements):
            self.table.setItem(row, 0, _row(movement.timestamp.strftime("%d %b %Y %I:%M %p")))
            movement_type = MovementType(movement.movement_type)
            self.table.setItem(row, 1, _row(MOVEMENT_LABELS.get(movement_type, movement_type.value)))
            self.table.setItem(row, 2, _row(product_names.get(movement.product_id, "")))
            quantity = _row(f"+{movement.quantity}" if movement.quantity > 0 else str(movement.quantity))
            self.table.setItem(row, 3, quantity)
            self.table.setItem(row, 4, _row(movement.reference or "-"))
            self.table.setItem(row, 5, _row(movement.reason or "-"))
            self.table.setItem(row, 6, _row(user_names.get(movement.user_id, "-")))

    def on_show(self) -> None:
        self._reload_combos()
        self._reload()
