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
from ...models.product_unit import ProductUnit
from ...services.customer_service import CustomerService
from ...services.product_service import ProductService
from ...services.sale_service import CartItemData, SaleData, SaleService
from ...services.settings_service import SettingsService
from ...utils.formatters import format_money
from ...utils.invoice_pdf import generate_invoice_pdf
from ..dialogs.base import BaseDialog, show_error, show_info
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
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return table


class CartRow:
    """Holds the widgets and product metadata for one cart line."""

    def __init__(self, product_id: int, unit_ids: list[int]):
        self.product_id = product_id
        self.unit_ids = unit_ids
        self.line_cost = 0.0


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
        self.customer_combo.currentIndexChanged.connect(self._on_customer_changed)
        self.walkin_name_edit = QLineEdit()
        self.walkin_name_edit.setPlaceholderText("Name...")
        self.walkin_name_edit.setMinimumWidth(160)
        self.walkin_name_edit.setEnabled(False)
        self.walkin_phone_edit = QLineEdit()
        self.walkin_phone_edit.setPlaceholderText("Phone...")
        self.walkin_phone_edit.setMinimumWidth(140)
        self.walkin_phone_edit.setEnabled(False)
        search_row.addWidget(QLabel("Customer"))
        search_row.addWidget(self.customer_combo)
        search_row.addWidget(self.walkin_name_edit)
        search_row.addWidget(self.walkin_phone_edit)
        search_row.addWidget(self.search_edit, 1)
        search_row.addWidget(search_btn)
        self.products_toggle_btn = QPushButton("▼ Products")
        self.products_toggle_btn.clicked.connect(self._toggle_products)
        search_row.addWidget(self.products_toggle_btn)
        self.content_layout.addLayout(search_row)

        # --- Search results ---
        self.results_table = _make_table(["Product", "SKU", "Type", "Stock", "Price"])
        results_header = self.results_table.horizontalHeader()
        results_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        results_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        results_header.setMinimumSectionSize(60)
        self.results_table.setColumnWidth(1, 100)
        self.results_table.setColumnWidth(2, 70)
        self.results_table.setColumnWidth(3, 70)
        self.results_table.setColumnWidth(4, 100)
        self.results_table.doubleClicked.connect(lambda _: self._add_selected_product())
        self.results_table.hide()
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
        self.cart_table.verticalHeader().setDefaultSectionSize(48)
        self.cart_table.verticalHeader().setMinimumSectionSize(48)
        header = self.cart_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        header.setMinimumSectionSize(80)
        self.cart_table.setColumnWidth(1, 90)
        self.cart_table.setColumnWidth(2, 120)
        self.cart_table.setColumnWidth(3, 120)
        self.cart_table.setColumnWidth(4, 130)
        self.cart_table.setColumnWidth(5, 90)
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
        self.discount_spin.setMinimumHeight(42)
        self.discount_spin.valueChanged.connect(self._update_totals)
        discount_row.addWidget(self.discount_spin, 1)
        form.addLayout(discount_row)
        notes_row = QHBoxLayout()
        notes_row.addWidget(QLabel("Notes"))
        self.notes_edit = QLineEdit()
        self.notes_edit.setPlaceholderText("Optional...")
        self.notes_edit.setMinimumHeight(42)
        notes_row.addWidget(self.notes_edit, 1)
        form.addLayout(notes_row)
        bottom.addWidget(left)

        self.totals_label = QLabel()
        self.totals_label.setObjectName("pageTitle")
        bottom.addWidget(self.totals_label, 1)

        self.checkout_btn = QPushButton("Checkout")
        self.checkout_btn.setProperty("class", "primary")
        self.checkout_btn.clicked.connect(self._checkout)
        self.credit_btn = QPushButton("Credit sale")
        self.credit_btn.clicked.connect(self._credit_sale)
        bottom.addWidget(self.credit_btn)
        bottom.addWidget(self.checkout_btn)
        self.content_layout.addLayout(bottom)

        self._reload_customers()
        self._on_customer_changed()
        self._search()
        self._update_totals()

    # ---- Product list toggle ----
    def _toggle_products(self) -> None:
        visible = self.results_table.isVisible()
        self.results_table.setVisible(not visible)
        self.products_toggle_btn.setText("▲ Products" if not visible else "▼ Products")

    # ---- Search ----
    def _reload_customers(self) -> None:
        self.customer_combo.blockSignals(True)
        self.customer_combo.clear()
        self.customer_combo.addItem("— Walk-in customer —", None)
        for customer in self.customers_service.list():
            if customer.active:
                self.customer_combo.addItem(customer.name, customer.id)
        self.customer_combo.blockSignals(False)

    def _on_customer_changed(self) -> None:
        """Enable walk-in fields only when no customer is chosen."""
        is_walkin = self.customer_combo.currentData() is None
        self.walkin_name_edit.setEnabled(is_walkin)
        self.walkin_phone_edit.setEnabled(is_walkin)
        if not is_walkin:
            self.walkin_name_edit.clear()
            self.walkin_phone_edit.clear()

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
        if products:
            self.results_table.show()
            self.products_toggle_btn.setText("▲ Products")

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
            stock = self._stock.get(product_id, 0)
            if stock <= 0:
                show_error(
                    self,
                    "Out of stock",
                    f"'{product.name}' has no stock available.",
                )
                return
            self._add_cart_row(product, quantity=1, unit_ids=[], stock=stock)
        self.results_table.hide()
        self.products_toggle_btn.setText("▼ Products")

    def _add_cart_row(
        self, product, quantity: int, unit_ids: list[int], stock: int = 0
    ) -> None:
        row = self.cart_table.rowCount()
        self.cart_table.insertRow(row)
        self.cart_table.setRowHeight(row, 48)
        cart_row = CartRow(product.id, unit_ids)
        if unit_ids:
            costs = (
                self.session.query(ProductUnit.purchase_price)
                .filter(ProductUnit.id.in_(unit_ids))
                .all()
            )
            cart_row.line_cost = round(sum(float(c or 0) for (c,) in costs), 2)
        else:
            cart_row.line_cost = round(float(product.cost_price or 0) * quantity, 2)
        self._cart_rows.append(cart_row)

        name_label = QLabel(product.name)
        name_label.setWordWrap(True)
        name_label.setMinimumHeight(40)
        self.cart_table.setCellWidget(row, 0, name_label)

        qty_spin = QSpinBox()
        max_qty = stock if stock > 0 else 1_000_000
        qty_spin.setRange(1, max_qty)
        qty_spin.setValue(quantity)
        qty_spin.setMinimumHeight(40)
        if unit_ids:
            qty_spin.setEnabled(False)
            qty_spin.setToolTip("Quantity follows the selected IMEIs")
        qty_spin.valueChanged.connect(lambda _: self._update_totals())
        self.cart_table.setCellWidget(row, 1, qty_spin)

        price_spin = QDoubleSpinBox()
        price_spin.setRange(0, 1_000_000_000)
        price_spin.setDecimals(2)
        price_spin.setValue(float(product.selling_price or 0))
        price_spin.setMinimumHeight(40)
        price_spin.valueChanged.connect(lambda _: self._update_totals())
        self.cart_table.setCellWidget(row, 2, price_spin)

        discount_spin = QDoubleSpinBox()
        discount_spin.setRange(0, 1_000_000_000)
        discount_spin.setDecimals(2)
        discount_spin.setMinimumHeight(40)
        discount_spin.valueChanged.connect(lambda _: self._update_totals())
        self.cart_table.setCellWidget(row, 3, discount_spin)

        total_label = QLabel("0.00")
        total_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        total_label.setMinimumHeight(40)
        self.cart_table.setCellWidget(row, 4, total_label)

        remove_btn = QPushButton("Remove")
        remove_btn.setMinimumHeight(40)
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

    def _line_profit(self, row: int) -> float:
        cart_row = self._cart_rows[row] if row < len(self._cart_rows) else None
        qty = self.cart_table.cellWidget(row, 1)
        price = self.cart_table.cellWidget(row, 2)
        if cart_row is None or qty is None or price is None:
            return 0.0
        return qty.value() * price.value() - cart_row.line_cost

    def _style_loss_row(self, row: int) -> bool:
        """Red + invalid when the line discount exceeds 50% of the line profit."""
        discount = self.cart_table.cellWidget(row, 3)
        total_label = self.cart_table.cellWidget(row, 4)
        max_discount = self._line_profit(row) * 0.5
        over = discount is not None and discount.value() > max_discount + 0.005
        if over:
            discount.setStyleSheet(
                "QDoubleSpinBox { background-color: #fde2e2; color: #c0392b; font-weight: 700; }"
            )
            discount.setToolTip(
                "Discount exceeds 50% of profit on this line - reduce the discount"
            )
            if total_label is not None:
                total_label.setStyleSheet("color: #c0392b; font-weight: 700;")
                total_label.setToolTip("Discount exceeds 50% of profit on this line")
        else:
            discount.setStyleSheet("")
            discount.setToolTip("")
            if total_label is not None:
                total_label.setStyleSheet("")
                total_label.setToolTip("")
        return over

    def _update_totals(self) -> None:
        subtotal = 0.0
        total_cost = 0.0
        line_discounts = 0.0
        any_line_over = False
        for row in range(self.cart_table.rowCount()):
            total_label = self.cart_table.cellWidget(row, 4)
            if total_label is not None:
                total_label.setText(f"{self._line_total(row):,.2f}")
            if self._style_loss_row(row):
                any_line_over = True
            subtotal += self._line_total(row)
            qty = self.cart_table.cellWidget(row, 1)
            discount = self.cart_table.cellWidget(row, 3)
            cart_row = self._cart_rows[row] if row < len(self._cart_rows) else None
            if qty is not None and discount is not None:
                line_discounts += discount.value()
                if cart_row is not None:
                    total_cost += cart_row.line_cost
        discount = self.discount_spin.value()
        gross = subtotal + line_discounts
        max_global = (gross - total_cost) * 0.5
        global_over = discount + line_discounts > max_global + 0.005
        if global_over:
            self.discount_spin.setStyleSheet(
                "QDoubleSpinBox { background-color: #fde2e2; color: #c0392b; font-weight: 700; }"
            )
            self.discount_spin.setToolTip(
                "Discount exceeds 50% of profit on this sale - reduce the discount"
            )
        else:
            self.discount_spin.setStyleSheet("")
            self.discount_spin.setToolTip("")
        self._set_checkout_enabled(not any_line_over and not global_over)
        total_discount = discount + line_discounts
        tax = (
            round((gross - total_discount) * self.settings.get_float("tax_rate") / 100, 2)
            if self.settings.get_bool("tax_enabled")
            else 0.0
        )
        total = gross - total_discount + tax
        self.totals_label.setText(
            f"Subtotal: <b>{gross:,.2f}</b> &nbsp; Discount: {total_discount:,.2f} &nbsp; "
            f"Tax: {tax:,.2f} &nbsp; Total: <b>{total:,.2f}</b>"
        )

    def _set_checkout_enabled(self, enabled: bool) -> None:
        self.checkout_btn.setEnabled(enabled)
        self.credit_btn.setEnabled(enabled)
        tip = "" if enabled else "Discount exceeds 50% of profit - reduce the discount"
        self.checkout_btn.setToolTip(tip)
        self.credit_btn.setToolTip(tip)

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
        customer_id = self.customer_combo.currentData()
        if customer_id is None and self.walkin_name_edit.text().strip():
            try:
                customer = self.customers_service.get_or_create_by_name(
                    self.walkin_name_edit.text(),
                    phone=self.walkin_phone_edit.text().strip() or None,
                )
            except MobixError as exc:
                show_error(self, "Customer save failed", str(exc))
                self.session.rollback()
                return None
            customer_id = customer.id
        return SaleData(
            items=items,
            customer_id=customer_id,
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
        self._show_sale_result(sale)
        self._clear_cart()

    def _show_sale_result(self, sale) -> None:
        import subprocess
        import sys

        dlg = BaseDialog(
            "Sale completed",
            self,
            ok_text="Close",
            minimum_width=420,
        )
        layout = dlg.content_layout
        layout.addWidget(QLabel(
            f"Invoice: <b>{sale.invoice_number}</b><br>"
            f"Total: <b>{format_money(sale.total)}</b>"
        ))
        btn_row = QHBoxLayout()
        print_btn = QPushButton("Print Invoice (PDF)")
        print_btn.setProperty("class", "primary")

        def _print():
            try:
                settings = SettingsService(self.session, self.current_user).get_all()
                path = generate_invoice_pdf(sale, settings)
            except Exception as exc:
                show_error(dlg, "Print failed", str(exc))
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

        print_btn.clicked.connect(_print)
        btn_row.addWidget(print_btn)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)
        dlg.exec()

    def _checkout(self) -> None:
        data = self._cart_data()
        if data is None:
            return
        total = self._compute_total()
        dialog = PaymentPlanDialog(self, total)
        if not dialog.exec():
            return
        data.payments = dialog.payments
        data.change = dialog.change
        self._complete(data)
        if dialog.change > 0:
            show_info(
                self,
                "Change to return",
                f"Return <b>{format_money(dialog.change)}</b> change to the customer.",
            )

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
        line_discounts = 0.0
        for row in range(self.cart_table.rowCount()):
            discount = self.cart_table.cellWidget(row, 3)
            if discount is not None:
                line_discounts += discount.value()
        gross = subtotal + line_discounts
        total_discount = self.discount_spin.value() + line_discounts
        tax = (
            round((gross - total_discount) * self.settings.get_float("tax_rate") / 100, 2)
            if self.settings.get_bool("tax_enabled")
            else 0.0
        )
        return max(gross - total_discount + tax, 0)

    def on_show(self) -> None:
        self._reload_customers()
        self._on_customer_changed()
        self._search()
        self._update_totals()


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item
