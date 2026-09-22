"""Products & Catalog page: Products, Categories and Brands tabs."""

from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.database import create_session
from ...models.enums import ProductType
from ...services.brand_service import BrandService
from ...services.category_service import CategoryService
from ...services.inventory_service import InventoryService
from ...services.product_service import ProductService
from ...utils.formatters import format_money
from ..dialogs.base import confirm
from ..dialogs.catalog_dialogs import BrandDialog, CategoryDialog
from ..dialogs.product_dialog import ProductDialog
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


def _row(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item


class ProductsTab(QWidget):
    def __init__(self, parent=None, current_user=None):
        super().__init__(parent)
        self.current_user = current_user
        self.session = create_session()
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(300)
        self._debounce.timeout.connect(self._reload)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        toolbar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search by name, SKU or barcode...")
        self.search_edit.textChanged.connect(lambda _: self._debounce.start())
        self.category_combo = QComboBox()
        self.brand_combo = QComboBox()
        self.type_combo = QComboBox()
        self.type_combo.addItem("All types", None)
        self.type_combo.addItem("Non-serialized", ProductType.NON_SERIALIZED)
        self.type_combo.addItem("Serialized", ProductType.SERIALIZED)
        self.category_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.brand_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.type_combo.currentIndexChanged.connect(lambda _: self._reload())

        self.include_inactive_check = QCheckBox("Include inactive")
        self.include_inactive_check.toggled.connect(lambda _: self._reload())

        self.add_btn = QPushButton("Add product")
        self.add_btn.setProperty("class", "primary")
        self.edit_btn = QPushButton("Edit")
        self.delete_btn = QPushButton("Deactivate")
        self.delete_btn.setProperty("class", "danger")
        self.add_btn.clicked.connect(self._add)
        self.edit_btn.clicked.connect(self._edit)
        self.delete_btn.clicked.connect(self._deactivate)

        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.category_combo)
        toolbar.addWidget(self.brand_combo)
        toolbar.addWidget(self.type_combo)
        toolbar.addWidget(self.include_inactive_check)
        toolbar.addWidget(self.add_btn)
        toolbar.addWidget(self.edit_btn)
        toolbar.addWidget(self.delete_btn)
        layout.addLayout(toolbar)

        self.table = _make_table(
            ["SKU", "Name", "Brand", "Category", "Type", "Cost", "Sell", "Stock", "Warranty", "Status"]
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 90)
        self.table.setColumnWidth(2, 100)
        self.table.setColumnWidth(3, 110)
        self.table.setColumnWidth(4, 90)
        self.table.setColumnWidth(5, 80)
        self.table.setColumnWidth(6, 80)
        self.table.setColumnWidth(7, 70)
        self.table.setColumnWidth(8, 70)
        self.table.setColumnWidth(9, 80)
        self.table.doubleClicked.connect(lambda _: self._edit())
        self.table.itemSelectionChanged.connect(self._update_toggle_button)
        layout.addWidget(self.table, 1)

        self._reload_combos()
        self._reload()

    def _reload_combos(self) -> None:
        current_cat = self.category_combo.currentData()
        current_brand = self.brand_combo.currentData()
        self.category_combo.blockSignals(True)
        self.brand_combo.blockSignals(True)
        self.category_combo.clear()
        self.category_combo.addItem("All categories", None)
        for category in CategoryService(self.session, self.current_user).list():
            self.category_combo.addItem(category.name, category.id)
        self.brand_combo.clear()
        self.brand_combo.addItem("All brands", None)
        for brand in BrandService(self.session, self.current_user).list():
            self.brand_combo.addItem(brand.name, brand.id)
        index = self.category_combo.findData(current_cat)
        self.category_combo.setCurrentIndex(index if index >= 0 else 0)
        index = self.brand_combo.findData(current_brand)
        self.brand_combo.setCurrentIndex(index if index >= 0 else 0)
        self.category_combo.blockSignals(False)
        self.brand_combo.blockSignals(False)

    def _reload(self) -> None:
        service = ProductService(self.session, self.current_user)
        products = service.list_filtered(
            search=self.search_edit.text(),
            category_id=self.category_combo.currentData(),
            brand_id=self.brand_combo.currentData(),
            product_type=self.type_combo.currentData(),
            include_inactive=self.include_inactive_check.isChecked(),
        )
        stock = InventoryService(self.session, self.current_user).stock_for_products(list(products))

        self.table.setRowCount(len(products))
        for row, product in enumerate(products):
            self.table.setItem(row, 0, _row(product.sku))
            self.table.setItem(row, 1, _row(product.name))
            self.table.setItem(row, 2, _row(product.brand.name if product.brand else ""))
            self.table.setItem(row, 3, _row(product.category.name if product.category else ""))
            self.table.setItem(row, 4, _row(
                "Serialized" if product.product_type == ProductType.SERIALIZED else "Non-serialized"
            ))
            self.table.setItem(row, 5, _row(format_money(product.cost_price)))
            self.table.setItem(row, 6, _row(format_money(product.selling_price)))
            self.table.setItem(row, 7, _row(str(stock.get(product.id, 0))))
            warranty = "Yes" if product.warranty_enabled else "No"
            self.table.setItem(row, 8, _row(warranty))
            self.table.setItem(row, 9, _row("Active" if product.active else "Inactive"))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, product.id)

    def _selected_product_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _selected_product_active(self) -> bool:
        row = self.table.currentRow()
        if row < 0:
            return True
        status_item = self.table.item(row, 9)
        if status_item is None:
            return True
        return status_item.text() == "Active"

    def _update_toggle_button(self) -> None:
        if self._selected_product_active():
            self.delete_btn.setText("Deactivate")
            self.delete_btn.setProperty("class", "danger")
        else:
            self.delete_btn.setText("Activate")
            self.delete_btn.setProperty("class", "primary")
        self.delete_btn.style().unpolish(self.delete_btn)
        self.delete_btn.style().polish(self.delete_btn)

    def _add(self) -> None:
        dialog = ProductDialog(self, current_user=self.current_user)
        if dialog.exec():
            self._reload_combos()
            self._reload()

    def _edit(self) -> None:
        product_id = self._selected_product_id()
        if product_id is None:
            return
        dialog = ProductDialog(self, product_id=product_id, current_user=self.current_user)
        if dialog.exec():
            self._reload_combos()
            self._reload()

    def _deactivate(self) -> None:
        product_id = self._selected_product_id()
        if product_id is None:
            return
        service = ProductService(self.session, self.current_user)
        product = service.get(product_id)
        if product.active:
            if not confirm(
                self,
                "Deactivate product",
                f"Deactivate '{product.name}'?\nIt will no longer appear in new sales.",
                destructive=True,
            ):
                return
            service.deactivate(product_id)
        else:
            if not confirm(
                self,
                "Activate product",
                f"Activate '{product.name}'?",
            ):
                return
            service.activate(product_id)
        self.session.commit()
        self._reload()


class CategoriesTab(QWidget):
    def __init__(self, parent=None, current_user=None):
        super().__init__(parent)
        self.current_user = current_user
        self.session = create_session()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        toolbar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search categories...")
        self.add_btn = QPushButton("Add category")
        self.add_btn.setProperty("class", "primary")
        self.edit_btn = QPushButton("Edit")
        self.delete_btn = QPushButton("Deactivate")
        self.delete_btn.setProperty("class", "danger")
        self.add_btn.clicked.connect(self._add)
        self.edit_btn.clicked.connect(self._edit)
        self.delete_btn.clicked.connect(self._deactivate)
        self.search_edit.textChanged.connect(lambda _: self._reload())
        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.add_btn)
        toolbar.addWidget(self.edit_btn)
        toolbar.addWidget(self.delete_btn)
        layout.addLayout(toolbar)

        self.table = _make_table(["Name", "Description", "Products", "Status"])
        self.table.doubleClicked.connect(lambda _: self._edit())
        layout.addWidget(self.table, 1)
        self._reload()

    def _reload(self) -> None:
        service = CategoryService(self.session, self.current_user)
        categories = service.list(self.search_edit.text())
        counts = service.repo.product_count()
        self.table.setRowCount(len(categories))
        for row, category in enumerate(categories):
            self.table.setItem(row, 0, _row(category.name))
            self.table.setItem(row, 1, _row(category.description or ""))
            self.table.setItem(row, 2, _row(str(counts.get(category.id, 0))))
            self.table.setItem(row, 3, _row("Active" if category.active else "Inactive"))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, category.id)

    def _selected_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _add(self) -> None:
        dialog = CategoryDialog(self, current_user=self.current_user)
        if dialog.exec():
            self._reload()

    def _edit(self) -> None:
        category_id = self._selected_id()
        if category_id is None:
            return
        dialog = CategoryDialog(self, category_id=category_id, current_user=self.current_user)
        if dialog.exec():
            self._reload()

    def _deactivate(self) -> None:
        category_id = self._selected_id()
        if category_id is None:
            return
        service = CategoryService(self.session, self.current_user)
        category = service.get(category_id)
        if not confirm(self, "Deactivate category", f"Deactivate '{category.name}'?", destructive=True):
            return
        service.deactivate(category_id)
        self.session.commit()
        self._reload()


class BrandsTab(QWidget):
    def __init__(self, parent=None, current_user=None):
        super().__init__(parent)
        self.current_user = current_user
        self.session = create_session()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        toolbar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search brands...")
        self.add_btn = QPushButton("Add brand")
        self.add_btn.setProperty("class", "primary")
        self.edit_btn = QPushButton("Edit")
        self.delete_btn = QPushButton("Deactivate")
        self.delete_btn.setProperty("class", "danger")
        self.add_btn.clicked.connect(self._add)
        self.edit_btn.clicked.connect(self._edit)
        self.delete_btn.clicked.connect(self._deactivate)
        self.search_edit.textChanged.connect(lambda _: self._reload())
        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.add_btn)
        toolbar.addWidget(self.edit_btn)
        toolbar.addWidget(self.delete_btn)
        layout.addLayout(toolbar)

        self.table = _make_table(["Name", "Description", "Products", "Status"])
        self.table.doubleClicked.connect(lambda _: self._edit())
        layout.addWidget(self.table, 1)
        self._reload()

    def _reload(self) -> None:
        service = BrandService(self.session, self.current_user)
        brands = service.list(self.search_edit.text())
        counts = service.repo.product_count()
        self.table.setRowCount(len(brands))
        for row, brand in enumerate(brands):
            self.table.setItem(row, 0, _row(brand.name))
            self.table.setItem(row, 1, _row(brand.description or ""))
            self.table.setItem(row, 2, _row(str(counts.get(brand.id, 0))))
            self.table.setItem(row, 3, _row("Active" if brand.active else "Inactive"))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, brand.id)

    def _selected_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _add(self) -> None:
        dialog = BrandDialog(self, current_user=self.current_user)
        if dialog.exec():
            self._reload()

    def _edit(self) -> None:
        brand_id = self._selected_id()
        if brand_id is None:
            return
        dialog = BrandDialog(self, brand_id=brand_id, current_user=self.current_user)
        if dialog.exec():
            self._reload()

    def _deactivate(self) -> None:
        brand_id = self._selected_id()
        if brand_id is None:
            return
        service = BrandService(self.session, self.current_user)
        brand = service.get(brand_id)
        if not confirm(self, "Deactivate brand", f"Deactivate '{brand.name}'?", destructive=True):
            return
        service.deactivate(brand_id)
        self.session.commit()
        self._reload()


class ProductsPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__("Products", "Manage products, categories and brands.", parent=parent, current_user=current_user)
        self.tabs = QTabWidget()
        self.products_tab = ProductsTab(current_user=current_user)
        self.categories_tab = CategoriesTab(current_user=current_user)
        self.brands_tab = BrandsTab(current_user=current_user)
        self.tabs.addTab(self.products_tab, "Products")
        self.tabs.addTab(self.categories_tab, "Categories")
        self.tabs.addTab(self.brands_tab, "Brands")
        self.content_layout.addWidget(self.tabs)

    def on_show(self) -> None:
        tab = self.tabs.currentWidget()
        if hasattr(tab, "_reload_combos"):
            tab._reload_combos()
        tab._reload()
