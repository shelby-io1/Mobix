"""POS page: product search, cart, discounts and checkout."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...models.enums import ProductType
from ...services.customer_service import CustomerService
from ...services.product_service import ProductService
from ...services.sale_service import CartItemData, SaleData, SaleService
from ...services.settings_service import SettingsService
from ...utils.formatters import format_money
from ..dialogs.base import show_error, show_info
from ..dialogs.sale_dialogs import PaymentPlanDialog, UnitSelectionDialog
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


class CartRow:
    """Holds the widgets and product metadata for one cart line."""

    def __init__(self, product_id: int, unit_ids: list[int]):
        self.product_id = product_id
        self.unit_ids = unit_ids


class PosPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Point of Sale",
            "Search products, build a cart and complete the sale.",
            parent=parent,
            current_user=current_user,
        )
        self.session = create_session()
        self.service = SaleService(self.session, self.current_user)
        self.products_service = ProductService(self.session, self.current_user)
        self.customers_service = CustomerService(self.session, self.current_user)
        self.settings = SettingsService(self.session, self.current_user)
        self._stock: dict[int, int] = {}
        self._serialized: dict[int, bool] = {}
        self._cart_rows: list[CartRow] = []

        # --- Search / customer row ---
        search_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search by name, SKU or barcode...")
        self.search_edit.returnPressed.connect(self._search)
        search_btn = QPushButton("Search")
        search_btn.setProperty("class", "primary")
        search_btn.clicked.connect(self._search)
        self.customer_combo = QComboBox()
        self.customer_combo.setMinimumWidth(240)
        search_row.addWidget(QLabel("Customer"))
        search_row.addWidget(self.customer_combo)
        search_row.addWidget(self.search_edit, 1)
        search_row.addWidget(search_btn)
        self.content_layout.addLayout(search_row)

        # --- Search results ---
        self.results_table = _make_table(["Product", "SKU", "Type", "Stock", "Price"])
        self.results_table.doubleClicked.connect(lambda _: self._add_selected_product())
        self.results_table.setMaximumHeight(220)
        self.content_layout.addWidget(self.results_table)

        # --- Cart ---
        cart_header = QHBoxLayout()
        cart_header.addWidget(QLabel("Cart"))
        cart_header.addStretch(1)
        clear_btn = QPushButton("Clear cart")
        clear_btn.clicked.connect(self._clear_cart)
        cart_header.addWidget(clear_btn)
        self.content_layout.addLayout(cart_header)

        self.cart_table = QTableWidget(0, 6)
        self.cart_table.setHorizontalHeaderLabels(
            ["Product", "Qty", "Price", "Discount", "Line total", ""]
        )
        self.cart_table.verticalHeader().setVisible(False)
        self.cart_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4, 5):
            self.cart_table.horizontalHeader().setSectionResizeMode(
                col, QHeaderView.ResizeMode.ResizeToContents
            )
        self.content_layout.addWidget(self.cart_table, 1)

        # --- Totals + checkout ---
        bottom = QHBoxLayout()
        left = QWidget()
        form = QVBoxLayout(left)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)
        discount_row = QHBoxLayout()
        discount_row.addWidget(QLabel("Discount"))
        self.discount_spin = QDoubleSpinBox()
        self.discount_spin.setRange(0, 1_000_000_000)
        self.discount_spin.setDecimals(2)
        self.discount_spin.valueChanged.connect(self._update_totals)
        discount_row.addWidget(self.discount_spin, 1)
        form.addLayout(discount_row)
        notes_row = QHBoxLayout()
        notes_row.addWidget(QLabel("Notes"))
        self.notes_edit = QLineEdit()
        self.notes_edit.setPlaceholderText("Optional...")
        notes_row.addWidget(self.notes_edit, 1)
        form.addLayout(notes_row)
        bottom.addWidget(left)

        self.totals_label = QLabel()
        self.totals_label.setObjectName("pageTitle")
        bottom.addWidget(self.totals_label, 1)

        checkout_btn = QPushButton("Checkout")
        checkout_btn.setProperty("class", "primary")
        checkout_btn.clicked.connect(self._checkout)
        credit_btn = QPushButton("Credit sale")
        credit_btn.clicked.connect(self._credit_sale)
        bottom.addWidget(credit_btn)
        bottom.addWidget(checkout_btn)
        self.content_layout.addLayout(bottom)

        self._reload_customers()
        self._search()
        self._update_totals()

    # ---- Search ----
    def _reload_customers(self) -> None:
        self.customer_combo.blockSignals(True)
        self.customer_combo.clear()
        self.customer_combo.addItem("— Walk-in customer —", None)
        for customer in self.customers_service.list():
            if customer.active:
                self.customer_combo.addItem(customer.name, customer.id)
        self.customer_combo.blockSignals(False)

    def _search(self) -> None:
        term = self.search_edit.text().strip()
        products = self.products_service.search(term) if term else self.products_service.list()
        products = [p for p in products if p.active]
        self._stock = self.service.inventory.stock_for_products(products)
        self._serialized = {
            p.id: p.product_type == ProductType.SERIALIZED for p in products
        }
        self.results_table.setRowCount(len(products))
        for row, product in enumerate(products):
            self.results_table.setItem(row, 0, _cell(product.name))
            self.results_table.setItem(row, 1, _cell(product.sku))
            self.results_table.setItem(
                row, 2, _cell("IMEI" if self._serialized[product.id] else "Qty")
            )
            self.results_table.setItem(row, 3, _cell(str(self._stock.get(product.id, 0))))
            self.results_table.setItem(row, 4, _cell(format_money(product.selling_price)))
            self.results_table.item(row, 0).setData(Qt.ItemDataRole.UserRole, product.id)

    def _selected_result_id(self) -> int | None:
        row = self.results_table.currentRow()
        if row < 0:
            return None
        item = self.results_table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    # ---- Cart ----
    def _add_selected_product(self) -> None:
        product_id = self._selected_result_id()
        if product_id is None:
            return
        product = self.products_service.get(product_id)
        if self._serialized.get(product_id):
            dialog = UnitSelectionDialog(self, product.id, product.name)
            if not dialog.exec():
                return
            if not dialog.selected_ids:
                return
            self._add_cart_row(
                product,
                quantity=len(dialog.selected_ids),
                unit_ids=dialog.selected_ids,
            )
        else:
            self._add_cart_row(product, quantity=1, unit_ids=[])

    def _add_cart_row(
        self, product, quantity: int, unit_ids: list[int]
    ) -> None:
        row = self.cart_table.rowCount()
        self.cart_table.insertRow(row)
        cart_row = CartRow(product.id, unit_ids)
        self._cart_rows.append(cart_row)

        name_label = QLabel(product.name)
        name_label.setWordWrap(True)
        self.cart_table.setCellWidget(row, 0, name_label)

        qty_spin = QSpinBox()
        qty_spin.setRange(1, 1_000_000)
        qty_spin.setValue(quantity)
        if unit_ids:
            qty_spin.setEnabled(False)
            qty_spin.setToolTip("Quantity follows the selected IMEIs")
        qty_spin.valueChanged.connect(lambda _: self._update_totals())
        self.cart_table.setCellWidget(row, 1, qty_spin)

        price_spin = QDoubleSpinBox()
        price_spin.setRange(0, 1_000_000_000)
        price_spin.setDecimals(2)
        price_spin.setValue(float(product.selling_price or 0))
        price_spin.valueChanged.connect(lambda _: self._update_totals())
        self.cart_table.setCellWidget(row, 2, price_spin)

        discount_spin = QDoubleSpinBox()
        discount_spin.setRange(0, 1_000_000_000)
        discount_spin.setDecimals(2)
        discount_spin.valueChanged.connect(lambda _: self._update_totals())
        self.cart_table.setCellWidget(row, 3, discount_spin)

        total_label = QLabel("0.00")
        total_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cart_table.setCellWidget(row, 4, total_label)

        remove_btn = QPushButton("Remove")
        remove_btn.clicked.connect(lambda _, r=cart_row: self._remove_cart_row(r))
        self.cart_table.setCellWidget(row, 5, remove_btn)

        self._update_totals()

    def _remove_cart_row(self, cart_row: CartRow) -> None:
        try:
            index = self._cart_rows.index(cart_row)
        except ValueError:
            return
        self._cart_rows.pop(index)
        self.cart_table.removeRow(index)
        self._update_totals()

    def _clear_cart(self) -> None:
        while self.cart_table.rowCount():
            self.cart_table.removeRow(0)
        self._cart_rows.clear()
        self.discount_spin.setValue(0)
        self._update_totals()

    def _line_total(self, row: int) -> float:
        qty = self.cart_table.cellWidget(row, 1)
        price = self.cart_table.cellWidget(row, 2)
        discount = self.cart_table.cellWidget(row, 3)
        if qty is None or price is None or discount is None:
            return 0.0
        line = qty.value() * price.value() - discount.value()
        return max(line, 0)

    def _update_totals(self) -> None:
        subtotal = 0.0
        for row in range(self.cart_table.rowCount()):
            total_label = self.cart_table.cellWidget(row, 4)
            if total_label is not None:
                total_label.setText(f"{self._line_total(row):,.2f}")
            subtotal += self._line_total(row)
        discount = self.discount_spin.value()
        tax = (
            round((subtotal - discount) * self.settings.get_float("tax_rate") / 100, 2)
            if self.settings.get_bool("tax_enabled")
            else 0.0
        )
        total = subtotal - discount + tax
        self.totals_label.setText(
            f"Subtotal: <b>{subtotal:,.2f}</b> &nbsp; Discount: {discount:,.2f} &nbsp; "
            f"Tax: {tax:,.2f} &nbsp; Total: <b>{total:,.2f}</b>"
        )

    # ---- Checkout ----
    def _cart_data(self) -> SaleData | None:
        items: list[CartItemData] = []
        for row in range(self.cart_table.rowCount()):
            cart_row = self._cart_rows[row]
            qty = self.cart_table.cellWidget(row, 1)
            price = self.cart_table.cellWidget(row, 2)
            discount = self.cart_table.cellWidget(row, 3)
            items.append(
                CartItemData(
                    product_id=cart_row.product_id,
                    quantity=qty.value() if qty else 1,
                    unit_ids=cart_row.unit_ids,
                    selling_price=price.value() if price else None,
                    discount=discount.value() if discount else 0,
                )
            )
        if not items:
            show_info(self, "Empty cart", "Add at least one product to the cart.")
            return None
        return SaleData(
            items=items,
            customer_id=self.customer_combo.currentData(),
            discount=self.discount_spin.value(),
            notes=self.notes_edit.text().strip() or None,
        )

    def _complete(self, data: SaleData) -> None:
        try:
            sale = self.service.create_sale(data)
        except MobixError as exc:
            show_error(self, "Sale failed", str(exc))
            self.session.rollback()
            return
        self.session.commit()
        show_info(
            self,
            "Sale completed",
            f"Sale {sale.invoice_number} completed.\nTotal: {format_money(sale.total)}",
        )
        self._clear_cart()

    def _checkout(self) -> None:
        data = self._cart_data()
        if data is None:
            return
        total = self._compute_total()
        dialog = PaymentPlanDialog(self, total)
        if not dialog.exec():
            return
        data.payments = dialog.payments
        self._complete(data)

    def _credit_sale(self) -> None:
        data = self._cart_data()
        if data is None:
            return
        if data.customer_id is None:
            show_info(
                self,
                "Credit sale",
                "Select a customer to record a credit sale.",
            )
            return
        self._complete(data)

    def _compute_total(self) -> float:
        subtotal = sum(self._line_total(row) for row in range(self.cart_table.rowCount()))
        tax = (
            round((subtotal - self.discount_spin.value()) * self.settings.get_float("tax_rate") / 100, 2)
            if self.settings.get_bool("tax_enabled")
            else 0.0
        )
        return max(subtotal - self.discount_spin.value() + tax, 0)

    def on_show(self) -> None:
        self._reload_customers()
        self._search()
        self._update_totals()


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item
