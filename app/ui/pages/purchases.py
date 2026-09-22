"""Purchases pages: new purchase entry and purchase history."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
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
from ...models.enums import PaymentMethod, ProductType, PurchaseStatus
from ...services.product_service import ProductService
from ...services.purchase_service import (
    PurchaseData,
    PurchaseItemData,
    PurchasePaymentData,
    PurchaseService,
)
from ...services.supplier_service import SupplierService
from ...utils.formatters import format_money
from ...utils.report_exporter import export_report_pdf, report_shop_name
from ..components.date_filter import DateFilterBar
from ..dialogs.base import show_error, show_info
from ..dialogs.purchase_dialogs import IMEIEntryDialog, PurchaseViewDialog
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


class NewPurchasePage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "New Purchase",
            "Record a purchase from a supplier. Stock is added automatically.",
            parent=parent,
            current_user=current_user,
        )
        self.session = create_session()
        self.service = PurchaseService(self.session, current_user)
        self._products = ProductService(self.session, current_user).list()
        self._product_type = {p.id: p.product_type for p in self._products}
        self._row_units: dict[QPushButton, list] = {}

        top = QHBoxLayout()
        top.addWidget(QLabel("Supplier"))
        self.supplier_combo = QComboBox()
        self.supplier_combo.setMinimumHeight(42)
        top.addWidget(self.supplier_combo)
        top.addWidget(QLabel("Date"))
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setMinimumHeight(42)
        self.date_edit.setDate(QDate.currentDate())
        top.addWidget(self.date_edit)
        top.addStretch(1)
        self.content_layout.addLayout(top)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Product", "Qty", "Cost", "Line total", "IMEIs", ""]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.verticalHeader().setMinimumSectionSize(48)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        header.setMinimumSectionSize(70)
        self.table.setColumnWidth(1, 90)
        self.table.setColumnWidth(2, 140)
        self.table.setColumnWidth(3, 130)
        self.table.setColumnWidth(4, 120)
        self.table.setColumnWidth(5, 90)
        self.content_layout.addWidget(self.table, 1)

        row_buttons = QHBoxLayout()
        add_row_btn = QPushButton("Add row")
        add_row_btn.clicked.connect(self._add_row)
        row_buttons.addWidget(add_row_btn)
        row_buttons.addStretch(1)
        self.content_layout.addLayout(row_buttons)

        bottom = QHBoxLayout()
        left = QWidget()
        left_form = QFormLayout(left)
        self.discount_spin = QDoubleSpinBox()
        self.discount_spin.setRange(0, 1_000_000_000)
        self.discount_spin.setDecimals(2)
        self.discount_spin.setMinimumHeight(42)
        self.discount_spin.valueChanged.connect(self._update_totals)
        self.paid_spin = QDoubleSpinBox()
        self.paid_spin.setRange(0, 1_000_000_000)
        self.paid_spin.setDecimals(2)
        self.paid_spin.setMinimumHeight(42)
        self.paid_spin.valueChanged.connect(self._update_totals)
        self.method_combo = QComboBox()
        self.method_combo.setMinimumHeight(42)
        for method in PaymentMethod:
            if method in (PaymentMethod.CREDIT,):
                continue
            self.method_combo.addItem(method.value.replace("_", " ").title(), method)
        self.reference_edit = QLineEdit()
        self.reference_edit.setMinimumHeight(42)
        left_form.addRow("Discount", self.discount_spin)
        left_form.addRow("Amount paid", self.paid_spin)
        left_form.addRow("Payment method", self.method_combo)
        left_form.addRow("Reference", self.reference_edit)
        self.notes_edit = QLineEdit()
        self.notes_edit.setPlaceholderText("Notes...")
        self.notes_edit.setMinimumHeight(42)
        left_form.addRow("Notes", self.notes_edit)
        bottom.addWidget(left, 1)

        summary_card = QFrame()
        summary_card.setObjectName("card")
        summary_card.setFixedWidth(320)
        summary_layout = QVBoxLayout(summary_card)
        summary_layout.setSpacing(10)
        summary_title = QLabel("Summary")
        summary_title.setObjectName("cardTitle")
        summary_layout.addWidget(summary_title)

        self.summary_form = QFormLayout()
        self.summary_form.setSpacing(8)
        self.summary_form.setContentsMargins(0, 0, 0, 0)
        self._summary_rows: dict[str, tuple[QLabel, QLabel]] = {}
        for key, text in [
            ("subtotal", "Subtotal"),
            ("discount", "Discount"),
            ("total", "Total"),
            ("paid", "Paid"),
            ("balance", "Balance"),
        ]:
            label = QLabel(text)
            label.setObjectName("statTitle")
            value = QLabel("Rs.0.00")
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if key == "total":
                value.setObjectName("purchaseTotal")
            self.summary_form.addRow(label, value)
            self._summary_rows[key] = (label, value)
        summary_layout.addLayout(self.summary_form)

        save_button = QPushButton("Save purchase")
        save_button.setProperty("class", "primary")
        save_button.setMinimumHeight(44)
        save_button.clicked.connect(self._save)
        summary_layout.addWidget(save_button)
        bottom.addWidget(summary_card)
        self.content_layout.addLayout(bottom)

        self._reload_suppliers()
        self._add_row()
        self._update_totals()

    def _reload_suppliers(self) -> None:
        self.supplier_combo.clear()
        self.supplier_combo.addItem("— No supplier —", None)
        for supplier in SupplierService(self.session, self.current_user).list():
            self.supplier_combo.addItem(supplier.name, supplier.id)

    def _add_row(self) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setRowHeight(row, 48)

        combo = QComboBox()
        combo.setMinimumHeight(42)
        for product in self._products:
            combo.addItem(product.name, product.id)
        combo.currentIndexChanged.connect(lambda _, c=combo: self._product_changed(c))

        qty_spin = QSpinBox()
        qty_spin.setRange(1, 1_000_000)
        qty_spin.setValue(1)
        qty_spin.setMinimumHeight(42)
        qty_spin.valueChanged.connect(lambda _: self._update_totals())

        cost_spin = QDoubleSpinBox()
        cost_spin.setRange(0, 1_000_000_000)
        cost_spin.setDecimals(2)
        cost_spin.setMinimumHeight(42)
        cost_spin.valueChanged.connect(lambda _: self._update_totals())

        total_label = QLabel("Rs.0.00")
        total_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        imei_button = QPushButton("IMEIs")
        imei_button.setMinimumHeight(42)
        imei_button.clicked.connect(lambda _, c=combo, b=imei_button: self._enter_imeis(c, b))

        remove_btn = QPushButton("Remove")
        remove_btn.setMinimumHeight(42)
        remove_btn.clicked.connect(lambda _, b=remove_btn: self._remove_row(b))

        self.table.setCellWidget(row, 0, combo)
        self.table.setCellWidget(row, 1, qty_spin)
        self.table.setCellWidget(row, 2, cost_spin)
        self.table.setCellWidget(row, 3, total_label)
        self.table.setCellWidget(row, 4, imei_button)
        self.table.setCellWidget(row, 5, remove_btn)

        self._product_changed(combo)
        self._update_totals()

    def _remove_row(self, button: QPushButton | None = None) -> None:
        row = self.table.indexAt(button.pos()).row() if button is not None else self.table.currentRow()
        if row >= 0 and self.table.rowCount() > 1:
            self.table.removeRow(row)
            self._update_totals()

    def _product_changed(self, combo: QComboBox) -> None:
        product_id = combo.currentData()
        product_type = self._product_type.get(product_id, ProductType.NON_SERIALIZED)
        row = self.table.indexAt(combo.pos()).row()
        if row < 0:
            return
        cost_spin = self.table.cellWidget(row, 2)
        imei_button = self.table.cellWidget(row, 4)
        if cost_spin and product_id:
            cost_spin.setValue(self._price_for(product_id, cost_spin.value()))
        if imei_button:
            serialized = product_type == ProductType.SERIALIZED
            imei_button.setEnabled(serialized)
            if not serialized:
                self._row_units.pop(imei_button, None)
                imei_button.setText("IMEIs")
            else:
                self._set_imei_count(imei_button)
        self._update_totals()

    def _price_for(self, product_id: int, current: float) -> float:
        for product in self._products:
            if product.id == product_id:
                return float(product.cost_price or 0) if current == 0 else current
        return current

    def _set_imei_count(self, button: QPushButton) -> None:
        count = len(self._row_units.get(button, []))
        button.setText(f"IMEIs ({count})")

    def _enter_imeis(self, combo: QComboBox, button: QPushButton) -> None:
        product_id = combo.currentData()
        if product_id is None:
            return
        product = next((p for p in self._products if p.id == product_id), None)
        if product is None:
            return
        dialog = IMEIEntryDialog(self, product.name, required=self._row_qty(button))
        if dialog.exec():
            self._row_units[button] = dialog.units
            self._set_imei_count(button)

    def _row_qty(self, button: QPushButton) -> int:
        for row in range(self.table.rowCount()):
            if self.table.cellWidget(row, 4) is button:
                widget = self.table.cellWidget(row, 1)
                return widget.value() if widget else 1
        return 1

    def _row_widgets(self, row: int):
        return (
            self.table.cellWidget(row, 0),
            self.table.cellWidget(row, 1),
            self.table.cellWidget(row, 2),
            self.table.cellWidget(row, 4),
        )

    def _update_totals(self) -> None:
        subtotal = 0.0
        for row in range(self.table.rowCount()):
            combo, qty, cost, _imei = self._row_widgets(row)
            if combo is None or qty is None or cost is None:
                continue
            if combo.currentData() is None:
                continue
            line = qty.value() * cost.value()
            subtotal += line
            total_label = self.table.cellWidget(row, 3)
            if total_label:
                total_label.setText(format_money(line))
        discount = self.discount_spin.value()
        total = max(subtotal - discount, 0)
        paid = self.paid_spin.value()
        balance = max(total - paid, 0)
        self._set_summary("subtotal", format_money(subtotal))
        self._set_summary("discount", format_money(discount), visible=discount > 0)
        self._set_summary("total", format_money(total))
        self._set_summary("paid", format_money(paid), visible=paid > 0)
        self._set_summary("balance", format_money(balance), visible=balance > 0)

    def _set_summary(self, key: str, text: str, visible: bool = True) -> None:
        label, value = self._summary_rows[key]
        value.setText(text)
        label.setVisible(visible)
        value.setVisible(visible)

    def _save(self) -> None:
        items: list[PurchaseItemData] = []
        for row in range(self.table.rowCount()):
            combo, qty_spin, cost_spin, imei_button = self._row_widgets(row)
            product_id = combo.currentData() if combo else None
            if product_id is None:
                continue
            items.append(
                PurchaseItemData(
                    product_id=product_id,
                    quantity=qty_spin.value(),
                    cost_price=cost_spin.value(),
                    units=list(self._row_units.get(imei_button, [])),
                )
            )
        if not items:
            show_info(self, "No items", "Add at least one product to the purchase.")
            return
        if self.supplier_combo.currentData() is None:
            show_info(
                self,
                "Supplier required",
                "Select a supplier to record this purchase "
                "(stock additions are tracked by vendor).",
            )
            return

        payments: list[PurchasePaymentData] = []
        paid = self.paid_spin.value()
        if paid > 0:
            payments.append(
                PurchasePaymentData(
                    amount=paid,
                    method=self.method_combo.currentData(),
                    reference=self.reference_edit.text().strip() or None,
                )
            )
        date_obj = self.date_edit.date().toPython()
        purchase_date = datetime.combine(date_obj, datetime.min.time())

        data = PurchaseData(
            supplier_id=self.supplier_combo.currentData(),
            items=items,
            payments=payments,
            purchase_date=purchase_date,
            discount=self.discount_spin.value(),
            notes=self.notes_edit.text().strip() or None,
        )
        try:
            purchase = self.service.create_purchase(data)
        except MobixError as exc:
            show_error(self, "Purchase failed", str(exc))
            return
        self.session.commit()
        show_info(self, "Purchase saved", f"Purchase {purchase.purchase_number} created.")
        self._reset_form()

    def _reset_form(self) -> None:
        while self.table.rowCount():
            self.table.removeRow(0)
        self._row_units.clear()
        self.discount_spin.setValue(0)
        self.paid_spin.setValue(0)
        self.reference_edit.clear()
        self.notes_edit.clear()
        self._add_row()
        self._update_totals()

    def on_show(self) -> None:
        self._products = ProductService(self.session, self.current_user).list()
        self._product_type = {p.id: p.product_type for p in self._products}
        self._reload_suppliers()


class PurchasesHistoryPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__("Purchase History", "All purchases and their payment status.", parent=parent, current_user=current_user)
        self.session = create_session()

        toolbar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search purchase number...")
        self.supplier_combo = QComboBox()
        self.status_combo = QComboBox()
        self.status_combo.addItem("All statuses", None)
        for status in PurchaseStatus:
            self.status_combo.addItem(status.value.replace("_", " ").title(), status)
        self.view_btn = QPushButton("View")
        self.view_btn.setProperty("class", "primary")

        self.search_edit.textChanged.connect(self._reload)
        self.supplier_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.status_combo.currentIndexChanged.connect(lambda _: self._reload())
        self.view_btn.clicked.connect(self._view)
        self.print_btn = QPushButton("Print")
        self.print_btn.clicked.connect(self._print)

        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.supplier_combo)
        toolbar.addWidget(self.status_combo)
        toolbar.addWidget(self.print_btn)
        toolbar.addWidget(self.view_btn)
        self.content_layout.addLayout(toolbar)

        self.date_filter = DateFilterBar()
        self.date_filter.filter_changed.connect(self._reload)
        self.content_layout.addWidget(self.date_filter)

        self.table = _make_table(
            ["#", "Date", "Supplier", "Items", "Total", "Paid", "Balance", "Status"]
        )
        self.table.doubleClicked.connect(lambda _: self._view())
        self.content_layout.addWidget(self.table, 1)

        self._reload_suppliers()
        self._reload()

    def _reload_suppliers(self) -> None:
        self.supplier_combo.blockSignals(True)
        self.supplier_combo.clear()
        self.supplier_combo.addItem("All suppliers", None)
        for supplier in SupplierService(self.session, self.current_user).list(include_inactive=True):
            self.supplier_combo.addItem(supplier.name, supplier.id)
        self.supplier_combo.blockSignals(False)

    def _reload(self) -> None:
        purchases = PurchaseService(self.session, self.current_user).list_purchases(
            search=self.search_edit.text(),
            supplier_id=self.supplier_combo.currentData(),
            status=self.status_combo.currentData(),
            start=self.date_filter.start,
            end=self.date_filter.end,
        )
        self.table.setRowCount(len(purchases))
        for row, purchase in enumerate(purchases):
            self.table.setItem(row, 0, _cell(purchase.purchase_number))
            self.table.setItem(row, 1, _cell(purchase.purchase_date.strftime("%d %b %Y")))
            self.table.setItem(row, 2, _cell(purchase.supplier.name if purchase.supplier else "-"))
            self.table.setItem(row, 3, _cell(str(len(purchase.items))))
            self.table.setItem(row, 4, _cell(format_money(purchase.total)))
            self.table.setItem(row, 5, _cell(format_money(purchase.paid)))
            self.table.setItem(row, 6, _cell(format_money(purchase.balance)))
            self.table.setItem(row, 7, _cell(PurchaseStatus(purchase.status).value.replace("_", " ").title()))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, purchase.id)

    def _selected_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _view(self) -> None:
        purchase_id = self._selected_id()
        if purchase_id is None:
            return
        dialog = PurchaseViewDialog(self, purchase_id, current_user=self.current_user)
        dialog.exec()
        self.session.expire_all()
        self._reload()

    def _print(self) -> None:
        import subprocess
        import sys

        try:
            purchases = PurchaseService(self.session, self.current_user).list_purchases(
                search=self.search_edit.text(),
                supplier_id=self.supplier_combo.currentData(),
                status=self.status_combo.currentData(),
                start=self.date_filter.start,
                end=self.date_filter.end,
            )
            columns = ["#", "Date", "Supplier", "Items", "Total", "Paid", "Balance", "Status"]
            rows = []
            for purchase in purchases:
                rows.append([
                    purchase.purchase_number,
                    purchase.purchase_date.strftime("%d %b %Y"),
                    purchase.supplier.name if purchase.supplier else "-",
                    str(len(purchase.items)),
                    format_money(purchase.total),
                    format_money(purchase.paid),
                    format_money(purchase.balance),
                    PurchaseStatus(purchase.status).value.replace("_", " ").title(),
                ])
            path = export_report_pdf("Purchase History", columns, rows, shop_name=report_shop_name(self.session))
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
        self._reload_suppliers()
        self._reload()


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item
