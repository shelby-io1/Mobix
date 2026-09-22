"""Product create/edit dialog with image management."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...models.enums import ProductType
from ...services.brand_service import BrandService
from ...services.category_service import CategoryService
from ...services.product_service import ProductData, ProductService
from ...utils.storage import resolve_product_image
from .base import BaseDialog, show_error


class ProductDialog(BaseDialog):
    def __init__(self, parent=None, product_id: int | None = None, current_user=None):
        title = "Edit Product" if product_id else "New Product"
        super().__init__(title, parent, ok_text="Save", minimum_width=620)
        self.product_id = product_id
        self.existing_images = []
        self.removed_ids: set[int] = set()
        self.new_paths: list[str] = []
        self.session = create_session()
        self.current_user = current_user

        self._build_form()
        if product_id is not None:
            self._load(product_id)
        else:
            service = ProductService(self.session, self.current_user)
            self.sku_edit.setText(service.next_sku())

    def _build_form(self) -> None:
        form = QFormLayout()
        form.setSpacing(10)

        self.name_edit = QLineEdit()
        self.sku_edit = QLineEdit()
        self.sku_edit.setReadOnly(True)
        self.barcode_edit = QLineEdit()

        self.brand_combo = QComboBox()
        self.brand_combo.addItem("— None —", None)
        for brand in BrandService(self.session, self.current_user).list():
            self.brand_combo.addItem(brand.name, brand.id)

        self.category_combo = QComboBox()
        self.category_combo.addItem("— None —", None)
        for category in CategoryService(self.session, self.current_user).list():
            self.category_combo.addItem(category.name, category.id)

        self.type_combo = QComboBox()
        self.type_combo.addItem("Non-serialized (by quantity)", ProductType.NON_SERIALIZED)
        self.type_combo.addItem("Serialized (IMEI / serial)", ProductType.SERIALIZED)

        self.unit_type_edit = QLineEdit()
        self.cost_spin = QDoubleSpinBox()
        self.cost_spin.setRange(0, 1_000_000_000)
        self.cost_spin.setDecimals(2)
        self.sell_spin = QDoubleSpinBox()
        self.sell_spin.setRange(0, 1_000_000_000)
        self.sell_spin.setDecimals(2)

        self.min_stock_spin = QSpinBox()
        self.min_stock_spin.setRange(0, 1_000_000)
        self.reorder_spin = QSpinBox()
        self.reorder_spin.setRange(0, 1_000_000)

        self.warranty_check = QCheckBox("Enable warranty for this product")
        self.warranty_days_spin = QSpinBox()
        self.warranty_days_spin.setRange(1, 3650)
        self.warranty_days_spin.setSuffix(" days")
        self.warranty_days_spin.setEnabled(False)
        self.warranty_check.toggled.connect(self.warranty_days_spin.setEnabled)

        self.active_check = QCheckBox("Active")
        self.active_check.setChecked(True)

        self.description_edit = QTextEdit()
        self.description_edit.setFixedHeight(70)

        form.addRow("Name *", self.name_edit)
        form.addRow("SKU (auto)", self.sku_edit)
        form.addRow("Barcode", self.barcode_edit)
        form.addRow("Brand", self.brand_combo)
        form.addRow("Category", self.category_combo)
        form.addRow("Product type", self.type_combo)
        form.addRow("Unit type", self.unit_type_edit)
        form.addRow("Cost price", self.cost_spin)
        form.addRow("Selling price", self.sell_spin)
        form.addRow("Minimum stock", self.min_stock_spin)
        form.addRow("Reorder quantity", self.reorder_spin)
        form.addRow("Warranty", self.warranty_check)
        form.addRow("Warranty duration", self.warranty_days_spin)
        form.addRow("Description", self.description_edit)
        form.addRow("", self.active_check)

        self.content_layout.addLayout(form)

        images_label = QLabel("Product images")
        images_label.setObjectName("cardTitle")
        self.content_layout.addWidget(images_label)

        self.image_list = QListWidget()
        self.image_list.setFixedHeight(130)
        self.image_list.setIconSize(self.image_list.iconSize().expandedTo(
            self.image_list.iconSize()
        ))

        buttons = QHBoxLayout()
        add_btn = QPushButton("Add images")
        remove_btn = QPushButton("Remove selected")
        add_btn.clicked.connect(self._pick_images)
        remove_btn.clicked.connect(self._remove_selected_image)
        buttons.addWidget(add_btn)
        buttons.addWidget(remove_btn)
        buttons.addStretch(1)

        self.content_layout.addWidget(self.image_list)
        self.content_layout.addLayout(buttons)

    def _load(self, product_id: int) -> None:
        service = ProductService(self.session, self.current_user)
        details = service.get_details(product_id)
        product = details.product

        self.name_edit.setText(product.name)
        self.sku_edit.setText(product.sku)
        self.barcode_edit.setText(product.barcode or "")
        index = self.brand_combo.findData(product.brand_id)
        self.brand_combo.setCurrentIndex(index if index >= 0 else 0)
        index = self.category_combo.findData(product.category_id)
        self.category_combo.setCurrentIndex(index if index >= 0 else 0)
        index = self.type_combo.findData(product.product_type)
        self.type_combo.setCurrentIndex(index if index >= 0 else 0)
        self.unit_type_edit.setText(product.unit_type or "")
        self.cost_spin.setValue(float(product.cost_price or 0))
        self.sell_spin.setValue(float(product.selling_price or 0))
        self.min_stock_spin.setValue(product.minimum_stock or 0)
        self.reorder_spin.setValue(product.reorder_quantity or 0)
        self.warranty_check.setChecked(product.warranty_enabled)
        self.warranty_days_spin.setValue(product.warranty_duration_days or 0)
        self.active_check.setChecked(product.active)
        self.description_edit.setPlainText(product.description or "")

        self.existing_images = service.list_images(product_id)
        for image in self.existing_images:
            path = resolve_product_image(image.path)
            pixmap = QPixmap(str(path)) if path.exists() else QPixmap()
            item = QListWidgetItem(QIcon(pixmap), f"Image {image.id} — {path.name}")
            item.setData(0x0100, image.id)  # Qt.UserRole
            self.image_list.addItem(item)

    def _pick_images(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "Select product images", "",
            "Images (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        for path in files:
            self.new_paths.append(path)
            pixmap = QPixmap(path)
            item = QListWidgetItem(QIcon(pixmap), f"New — {Path(path).name}")
            self.image_list.addItem(item)

    def _remove_selected_image(self) -> None:
        item = self.image_list.currentItem()
        if item is None:
            return
        data = item.data(0x0100)
        if data is not None:
            self.removed_ids.add(data)
        row = self.image_list.row(item)
        self.image_list.takeItem(row)

    def _collect(self) -> ProductData:
        return ProductData(
            sku=self.sku_edit.text().strip(),
            name=self.name_edit.text().strip(),
            barcode=self.barcode_edit.text().strip() or None,
            brand_id=self.brand_combo.currentData(),
            category_id=self.category_combo.currentData(),
            product_type=self.type_combo.currentData(),
            unit_type=self.unit_type_edit.text().strip() or None,
            cost_price=self.cost_spin.value(),
            selling_price=self.sell_spin.value(),
            minimum_stock=self.min_stock_spin.value(),
            reorder_quantity=self.reorder_spin.value(),
            warranty_enabled=self.warranty_check.isChecked(),
            warranty_duration_days=(
                self.warranty_days_spin.value() if self.warranty_check.isChecked() else None
            ),
            description=self.description_edit.toPlainText().strip() or None,
            active=self.active_check.isChecked(),
        )

    def ok(self) -> bool:
        service = ProductService(self.session, self.current_user)
        try:
            if self.product_id is None:
                product = service.create(self._collect())
            else:
                product = service.update(self.product_id, self._collect())

            for image_id in self.removed_ids:
                service.remove_image(image_id)
            if self.new_paths:
                service.add_images(product.id, self.new_paths)
            self.session.commit()
            return True
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Unable to save product", str(exc))
            return False
        except Exception:
            self.session.rollback()
            raise
