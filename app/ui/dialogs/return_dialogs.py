"""Dialogs for returns: new return/exchange and return details."""

from __future__ import annotations

from datetime import datetime, time

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...models.enums import PaymentMethod, ProductType, RefundType, SaleStatus
from ...services.product_service import ProductService
from ...services.return_service import (
    ExchangeItemData,
    ReturnData,
    ReturnItemData,
    ReturnService,
)
from ...services.sale_service import SaleService
from ...utils.formatters import format_money
from .base import BaseDialog, show_error, show_info
from .purchase_dialogs import _make_table
from .sale_dialogs import UnitSelectionDialog

RETURN_QTY_COL_WIDTH = 120
RETURN_QTY_COL_HEIGHT = 60


class ReturnDialog(BaseDialog):
    """Create a return (cash / store credit) or an exchange."""

    def __init__(self, parent=None, current_user=None):
        super().__init__("New Return", parent, ok_text="Process return", minimum_width=760)
        self.session = create_session()
        self.current_user = current_user
        self.service = ReturnService(self.session, current_user)
        self.sales = SaleService(self.session, current_user)
        self.return_data: ReturnData | None = None
        self.exchange_items: list[ExchangeItemData] = []
        self.warranty_expired = False

        # Sale selection.
        form = QFormLayout()
        form.setSpacing(10)
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDate(QDate.currentDate())
        self.date_edit.setMinimumHeight(52)
        self.date_edit.dateChanged.connect(lambda _: self._load_sales())
        form.addRow("Sale date", self.date_edit)
        self.sale_combo = QComboBox()
        self.sale_combo.setMinimumHeight(52)
        self.sale_combo.currentIndexChanged.connect(self._load_sale)
        form.addRow("Sale", self.sale_combo)
        self.content_layout.addLayout(form)

        self.items_table = _make_table(["Product", "IMEI", "Sold", "Remaining", "Sale Price", "Return qty"])
        self.items_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.items_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.items_table.setColumnWidth(5, RETURN_QTY_COL_WIDTH)
        self.content_layout.addWidget(self.items_table)

        # Refund options (single row).
        refund_row = QHBoxLayout()
        refund_row.setSpacing(8)
        refund_row.addWidget(QLabel("Refund fee"))
        self.deduction_combo = QComboBox()
        self.deduction_combo.setMinimumHeight(36)
        for pct in (0, 5, 10, 15, 20, 25, 30):
            self.deduction_combo.addItem(f"{pct}%", pct)
        self.deduction_combo.currentIndexChanged.connect(lambda _: self._update_summary())
        refund_row.addWidget(self.deduction_combo)
        refund_row.addWidget(QLabel("Refund"))
        self.refund_combo = QComboBox()
        self.refund_combo.setMinimumHeight(36)
        self.refund_combo.addItem("Cash refund", RefundType.CASH)
        self.refund_combo.addItem("Store credit", RefundType.STORE_CREDIT)
        self.refund_combo.addItem("Exchange", RefundType.EXCHANGE)
        self.refund_combo.currentIndexChanged.connect(self._sync_refund_ui)
        refund_row.addWidget(self.refund_combo)
        self.refund_amount_label = QLabel("Amount")
        self.refund_amount_spin = QDoubleSpinBox()
        self.refund_amount_spin.setRange(0, 1_000_000_000)
        self.refund_amount_spin.setDecimals(2)
        self.refund_amount_spin.setMinimumHeight(36)
        refund_row.addWidget(self.refund_amount_label)
        refund_row.addWidget(self.refund_amount_spin)
        self.store_credit_label = QLabel("Credit")
        self.store_credit_spin = QDoubleSpinBox()
        self.store_credit_spin.setRange(0, 1_000_000_000)
        self.store_credit_spin.setDecimals(2)
        self.store_credit_spin.setMinimumHeight(36)
        refund_row.addWidget(self.store_credit_label)
        refund_row.addWidget(self.store_credit_spin)
        self.content_layout.addLayout(refund_row)

        # Exchange panel (shown when refund type is Exchange).
        self.exchange_panel = QWidget()
        exchange_layout = QVBoxLayout(self.exchange_panel)
        exchange_layout.setContentsMargins(0, 0, 0, 0)
        exchange_layout.setSpacing(8)
        self.content_layout.addWidget(self.exchange_panel)

        row = QHBoxLayout()
        self.exchange_product_combo = QComboBox()
        self.exchange_product_combo.setMinimumHeight(52)
        self.exchange_product_combo.currentIndexChanged.connect(self._on_exchange_product)
        self.exchange_qty = QSpinBox()
        self.exchange_qty.setRange(1, 1000)
        self.exchange_qty.setMinimumHeight(52)
        self.exchange_price = QDoubleSpinBox()
        self.exchange_price.setRange(0, 1_000_000_000)
        self.exchange_price.setDecimals(2)
        self.exchange_price.setMinimumHeight(52)
        self.exchange_units_btn = QPushButton("Select units")
        self.exchange_units_btn.setMinimumHeight(52)
        self.exchange_units_btn.setEnabled(False)
        self.exchange_units_btn.clicked.connect(self._select_exchange_units)
        self.exchange_add_btn = QPushButton("Add item")
        self.exchange_add_btn.setMinimumHeight(52)
        self.exchange_add_btn.setProperty("class", "primary")
        self.exchange_add_btn.clicked.connect(self._add_exchange_item)
        row.addWidget(QLabel("Product"))
        row.addWidget(self.exchange_product_combo, 1)
        row.addWidget(QLabel("Qty"))
        row.addWidget(self.exchange_qty)
        row.addWidget(QLabel("Price"))
        row.addWidget(self.exchange_price)
        row.addWidget(self.exchange_units_btn)
        row.addWidget(self.exchange_add_btn)
        exchange_layout.addLayout(row)

        self.payment_method_combo = QComboBox()
        self.payment_method_combo.setMinimumHeight(52)
        for method in PaymentMethod:
            if method in (PaymentMethod.CREDIT, PaymentMethod.STORE_CREDIT):
                continue
            self.payment_method_combo.addItem(method.value.replace("_", " ").title(), method)
        pay_row = QHBoxLayout()
        pay_row.addWidget(QLabel("Extra payment method"))
        pay_row.addWidget(self.payment_method_combo)
        pay_row.addStretch(1)
        exchange_layout.addLayout(pay_row)

        self.exchange_table = _make_table(["Product", "IMEI", "Qty", "Price", "Total", ""])
        self.exchange_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        exchange_layout.addWidget(self.exchange_table)

        self.difference_label = QLabel()
        exchange_layout.addWidget(self.difference_label)
        self.exchange_panel.hide()

        self.summary_label = QLabel()
        self.content_layout.addWidget(self.summary_label)

        self.warranty_label = QLabel()
        self.warranty_label.setStyleSheet(
            "color: #c0392b; font-weight: bold; padding: 6px; "
            "background-color: #fde2e2; border-radius: 4px;"
        )
        self.warranty_label.setWordWrap(True)
        self.warranty_label.hide()
        self.content_layout.addWidget(self.warranty_label)

        self._load_products()
        self._load_sales()
        self._sync_refund_ui()

    # ---- Initialization ----
    def _load_products(self) -> None:
        self.exchange_products = ProductService(self.session, self.current_user).list_filtered(limit=1000)
        self.exchange_product_combo.blockSignals(True)
        for product in self.exchange_products:
            self.exchange_product_combo.addItem(
                f"{product.name} ({product.sku})", product.id
            )
        self.exchange_product_combo.blockSignals(False)
        if self.exchange_products:
            self._on_exchange_product()

    def _load_sales(self) -> None:
        selected_date = self.date_edit.date().toPython()
        start = datetime.combine(selected_date, time.min)
        end = datetime.combine(selected_date, time.max)
        sales = self.sales.list_sales(start=start, end=end, limit=1000)
        self.sale_combo.blockSignals(True)
        self.sale_combo.clear()
        self.sale_combo.addItem("Select a sale...", None)
        for sale in sales:
            if sale.status == SaleStatus.VOIDED:
                continue
            if not self.service.returnable_items(sale.id):
                continue
            customer = sale.customer.name if sale.customer else "Walk-in"
            self.sale_combo.addItem(
                f"{sale.invoice_number} — {customer} ({format_money(sale.total)})", sale.id
            )
        self.sale_combo.blockSignals(False)
        self._load_sale()

    def _load_sale(self) -> None:
        sale_id = self.sale_combo.currentData()
        self.items_table.setRowCount(0)
        self.refund_amount_spin.setValue(0)
        self.store_credit_spin.setValue(0)
        self.warranty_expired = False
        self.warranty_label.hide()
        if sale_id is None:
            self.summary_label.setText("")
            return
        self.current_sale = self.sales.get_sale(sale_id)
        self.sale_paid = float(self.current_sale.paid or 0)

        is_expired, pct = self.service.preview_refund_deduction(sale_id)
        self.warranty_expired = is_expired
        self.deduction_combo.blockSignals(True)
        if is_expired:
            idx = self.deduction_combo.findData(35)
            self.deduction_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.warranty_label.setText(
                "Warranty has expired for this sale. "
                "Select the deduction percentage below."
            )
            self.warranty_label.show()
        else:
            idx = self.deduction_combo.findData(0)
            self.deduction_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.warranty_label.hide()
        self.deduction_combo.blockSignals(False)
        self.row_items: list[tuple[int, int, int, float]] = []  # (sale_item_id, max, unit_id, unit_value)
        for sale_item, remaining, product, unit in self.service.returnable_items(sale_id):
            row = self.items_table.rowCount()
            self.items_table.insertRow(row)
            self.items_table.setRowHeight(row, 52)
            imei = unit.imei1 if unit is not None else "-"
            name = product.name if product else f"Product #{sale_item.product_id}"
            unit_value = round(float(sale_item.line_total) / sale_item.quantity, 2)
            self.items_table.setItem(row, 0, _cell(name))
            self.items_table.setItem(row, 1, _cell(imei))
            self.items_table.setItem(row, 2, _cell(str(sale_item.quantity)))
            self.items_table.setItem(row, 3, _cell(str(remaining)))
            self.items_table.setItem(row, 4, _cell(format_money(float(sale_item.selling_price or 0))))
            spin = QSpinBox()
            spin.setRange(0, remaining)
            spin.setValue(remaining)
            spin.setMinimumHeight(52)
            spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
            spin.valueChanged.connect(lambda _: self._update_summary())
            self.items_table.setCellWidget(row, 5, spin)
            self.items_table.setRowHeight(row, RETURN_QTY_COL_HEIGHT)
            self.items_table.item(row, 0).setData(Qt.ItemDataRole.UserRole, sale_item.id)
            self.items_table.item(row, 0).setData(Qt.ItemDataRole.UserRole + 1, unit.id if unit else None)
            self.items_table.item(row, 0).setData(Qt.ItemDataRole.UserRole + 2, unit_value)
            self.row_items.append((sale_item.id, remaining, unit.id if unit else None, unit_value))
        self._update_summary()

    # ---- Exchange helpers ----
    def _on_exchange_product(self) -> None:
        product_id = self.exchange_product_combo.currentData()
        product = next((p for p in self.exchange_products if p.id == product_id), None)
        if product is None:
            return
        self.exchange_price.setValue(float(product.selling_price or 0))
        serialized = product.product_type == ProductType.SERIALIZED
        self.exchange_units_btn.setEnabled(serialized)
        if not serialized:
            self.exchange_units_btn.setText("Select units")
            self._selected_exchange_units = []
        self._selected_exchange_units = getattr(self, "_selected_exchange_units", [])
        if not serialized:
            self._selected_exchange_units = []

    def _select_exchange_units(self) -> None:
        product_id = self.exchange_product_combo.currentData()
        product = next((p for p in self.exchange_products if p.id == product_id), None)
        if product is None:
            return
        dialog = UnitSelectionDialog(self, product.id, product.name)
        if not dialog.exec():
            return
        self._selected_exchange_units = dialog.selected_ids
        self.exchange_qty.setValue(len(dialog.selected_ids))
        self.exchange_units_btn.setText(f"{len(dialog.selected_ids)} unit(s) selected")

    def _add_exchange_item(self) -> None:
        product_id = self.exchange_product_combo.currentData()
        if product_id is None:
            return
        product = next((p for p in self.exchange_products if p.id == product_id), None)
        quantity = self.exchange_qty.value()
        price = self.exchange_price.value()
        units = list(getattr(self, "_selected_exchange_units", []))
        if product.product_type == ProductType.SERIALIZED and len(units) != quantity:
            show_info(self, "Units needed", "Select the serialized unit(s) for the exchange item.")
            return
        self.exchange_items.append(
            ExchangeItemData(
                product_id=product_id,
                quantity=quantity,
                unit_ids=units,
                selling_price=price,
            )
        )
        imei = "-"
        if units:
            from ...models.product_unit import ProductUnit
            unit = self.session.get(ProductUnit, units[0])
            imei = unit.imei1 if unit and unit.imei1 else "-"
        row = self.exchange_table.rowCount()
        self.exchange_table.insertRow(row)
        self.exchange_table.setRowHeight(row, 52)
        self.exchange_table.setItem(row, 0, _cell(product.name))
        self.exchange_table.setItem(row, 1, _cell(imei))
        self.exchange_table.setItem(row, 2, _cell(str(quantity)))
        self.exchange_table.setItem(row, 3, _cell(format_money(price)))
        self.exchange_table.setItem(row, 4, _cell(format_money(quantity * price)))
        remove_btn = QPushButton("Remove")
        remove_btn.clicked.connect(lambda _, r=row: self._remove_exchange_item(r))
        self.exchange_table.setCellWidget(row, 5, remove_btn)
        self._update_summary()

    def _remove_exchange_item(self, row: int) -> None:
        self.exchange_items.pop(row)
        self.exchange_table.removeRow(row)
        self._update_summary()

    # ---- Summary / refund sync ----
    def _return_qty_spin(self, row: int) -> QSpinBox | None:
        widget = self.items_table.cellWidget(row, 5)
        if isinstance(widget, QSpinBox):
            return widget
        return widget.findChild(QSpinBox) if widget is not None else None

    def _selected_items(self) -> list[ReturnItemData]:
        items: list[ReturnItemData] = []
        for row in range(self.items_table.rowCount()):
            spin = self._return_qty_spin(row)
            item = self.items_table.item(row, 0)
            if spin is None or item is None:
                continue
            quantity = spin.value()
            if quantity <= 0:
                continue
            items.append(
                ReturnItemData(
                    sale_item_id=item.data(Qt.ItemDataRole.UserRole),
                    quantity=quantity,
                    product_unit_id=item.data(Qt.ItemDataRole.UserRole + 1),
                )
            )
        return items

    def _preview_summary(self) -> dict[str, float]:
        sale_id = self.sale_combo.currentData()
        if sale_id is None:
            return {
                "returned_value": 0.0,
                "deduction": 0.0,
                "net_value": 0.0,
                "available_paid": 0.0,
                "refund_cap": 0.0,
            }
        pct = self.deduction_combo.currentData()
        return self.service.preview_return_summary(
            sale_id,
            self._selected_items(),
            deduction_pct=pct,
        )

    def _return_value(self) -> float:
        return self._preview_summary()["returned_value"]

    def _exchange_value(self) -> float:
        return round(sum(i.quantity * (i.selling_price or 0) for i in self.exchange_items), 2)

    def _sync_refund_ui(self) -> None:
        refund_type = self.refund_combo.currentData()
        is_cash = refund_type == RefundType.CASH
        is_credit = refund_type == RefundType.STORE_CREDIT
        is_exchange = refund_type == RefundType.EXCHANGE
        self.refund_amount_label.setVisible(is_cash)
        self.refund_amount_spin.setVisible(is_cash)
        self.store_credit_label.setVisible(is_credit)
        self.store_credit_spin.setVisible(is_credit)
        self.exchange_panel.setVisible(is_exchange)
        self._update_summary()

    def _update_summary(self) -> None:
        summary = self._preview_summary()
        value = summary["returned_value"]
        deduction = summary["deduction"]
        net_value = summary["net_value"]
        refund_cap = summary["refund_cap"]
        refund_type = self.refund_combo.currentData()
        pct = self.deduction_combo.currentData()
        if refund_type == RefundType.CASH:
            self.refund_amount_spin.setRange(0, max(refund_cap, 0.0))
            if self.refund_amount_spin.value() > refund_cap:
                self.refund_amount_spin.setValue(refund_cap)
            if deduction > 0:
                self.summary_label.setText(
                    f"Return value: <b>{format_money(value)}</b> &nbsp; "
                    f"Refund deduction fee ({pct}%): "
                    f"<b>-{format_money(deduction)}</b> &nbsp; "
                    f"Net value: <b>{format_money(net_value)}</b> &nbsp; "
                    f"Refundable (max): <b>{format_money(refund_cap)}</b>"
                )
            else:
                self.summary_label.setText(
                    f"Return value: <b>{format_money(value)}</b> &nbsp; "
                    f"Refundable (max): <b>{format_money(refund_cap)}</b>"
                )
        elif refund_type == RefundType.STORE_CREDIT:
            self.store_credit_spin.setRange(0, max(refund_cap, 0.0))
            if self.store_credit_spin.value() > refund_cap:
                self.store_credit_spin.setValue(refund_cap)
            if deduction > 0:
                self.summary_label.setText(
                    f"Return value: <b>{format_money(value)}</b> &nbsp; "
                    f"Refund deduction fee ({pct}%): "
                    f"<b>-{format_money(deduction)}</b> &nbsp; "
                    f"Net value: <b>{format_money(net_value)}</b> &nbsp; "
                    f"Store credit (max): <b>{format_money(refund_cap)}</b>"
                )
            else:
                self.summary_label.setText(
                    f"Return value: <b>{format_money(value)}</b> &nbsp; "
                    f"Store credit (max): <b>{format_money(refund_cap)}</b>"
                )
        else:
            new_value = self._exchange_value()
            difference = round(new_value - net_value, 2)
            if deduction > 0:
                self.difference_label.setText(
                    f"Return value: <b>{format_money(value)}</b> &nbsp; "
                    f"Refund deduction fee: <b>-{format_money(deduction)}</b> &nbsp; "
                    f"Net value: <b>{format_money(net_value)}</b> &nbsp; "
                    f"Exchange value: <b>{format_money(new_value)}</b> &nbsp; "
                    f"Difference: <b>{format_money(difference)}</b>"
                )
            else:
                self.difference_label.setText(
                    f"Return value: <b>{format_money(value)}</b> &nbsp; "
                    f"Exchange value: <b>{format_money(new_value)}</b> &nbsp; "
                    f"Difference: <b>{format_money(difference)}</b>"
                )
            self.summary_label.setText("Exchange: the returned value offsets the replacement item.")

    # ---- Accept ----
    def ok(self) -> bool:
        items = self._selected_items()
        if not items:
            show_info(self, "No items", "Enter at least one item to return.")
            return False

        refund_type = self.refund_combo.currentData()
        is_exchange = refund_type == RefundType.EXCHANGE
        refund_amount = round(self.refund_amount_spin.value(), 2)
        store_credit = round(self.store_credit_spin.value(), 2)
        summary = self._preview_summary()
        refund_cap = summary["refund_cap"]

        if refund_type == RefundType.CASH and refund_amount <= 0:
            show_info(self, "Refund required", "Enter the cash refund amount.")
            return False
        if refund_type == RefundType.STORE_CREDIT and store_credit <= 0:
            show_info(self, "Credit required", "Enter the store credit amount.")
            return False
        if is_exchange and not self.exchange_items:
            show_info(self, "Exchange items", "Add at least one exchange item.")
            return False
        if refund_type == RefundType.CASH and refund_amount > refund_cap + 0.005:
            show_info(
                self,
                "Refund too large",
                f"Cash refund ({format_money(refund_amount)}) cannot exceed "
                f"the refundable amount ({format_money(refund_cap)}).",
            )
            return False
        if refund_type == RefundType.STORE_CREDIT and store_credit > refund_cap + 0.005:
            show_info(
                self,
                "Credit too large",
                f"Store credit ({format_money(store_credit)}) cannot exceed "
                f"the refundable store credit ({format_money(refund_cap)}).",
            )
            return False

        self.return_data = ReturnData(
            sale_id=self.sale_combo.currentData(),
            items=items,
            refund_type=refund_type,
            refund_amount=refund_amount,
            store_credit=store_credit,
            is_exchange=is_exchange,
            exchange_items=list(self.exchange_items),
            extra_payment_method=self.payment_method_combo.currentData(),
            refund_deduction_pct=float(self.deduction_combo.currentData()),
        )
        return True

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)


class ReturnViewDialog(BaseDialog):
    def __init__(self, parent: QWidget | None, return_id: int, current_user=None):
        super().__init__("Return Details", parent, ok_text="Close", minimum_width=760)
        self.return_id = return_id
        self.session = create_session()
        self.service = ReturnService(self.session, current_user)
        ret = self.service.get_return(return_id)
        self.heading.setText(f"Return {ret.return_number}")

        customer = ret.customer.name if ret.customer else "Walk-in"
        sale_number = ret.sale.invoice_number if ret.sale else "-"
        info = QLabel(
            f"<b>{customer}</b> &middot; {ret.return_date.strftime('%d %b %Y %H:%M')} "
            f"&middot; Sale {sale_number} &middot; {RefundType(ret.refund_type).value.replace('_', ' ').title()}"
        )
        self.content_layout.addWidget(info)

        items = _make_table(["Product", "IMEI", "Qty", "Amount"])
        from ...models.product import Product
        from ...models.product_unit import ProductUnit
        for item in ret.items:
            product = self.session.get(Product, item.product_id) if item.product_id else None
            unit = self.session.get(ProductUnit, item.product_unit_id) if item.product_unit_id else None
            imei = unit.imei1 if unit and unit.imei1 else "-"
            items_row = items.rowCount()
            items.insertRow(items_row)
            for col, value in enumerate([
                product.name if product else f"Product #{item.product_id}",
                imei,
                str(item.quantity),
                format_money(item.amount),
            ]):
                cell = QTableWidgetItem(value)
                cell.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                items.setItem(items_row, col, cell)
        self.content_layout.addWidget(items)

        summary = QLabel(
            f"Refund amount: <b>{format_money(ret.refund_amount)}</b> &nbsp; "
            f"Store credit: <b>{format_money(ret.store_credit)}</b>"
        )
        if ret.warranty_deduction and float(ret.warranty_deduction) > 0:
            summary.setText(
                f"Refund deduction fee: <b>-{format_money(ret.warranty_deduction)}</b> &nbsp; "
                f"Refund amount: <b>{format_money(ret.refund_amount)}</b> &nbsp; "
                f"Store credit: <b>{format_money(ret.store_credit)}</b>"
            )
        self.content_layout.addWidget(summary)

        if ret.exchange is not None:
            exchange = ret.exchange
            old_name = "-"
            new_name = "-"
            if exchange.old_product_id:
                old_product = self.session.get(Product, exchange.old_product_id)
                old_name = old_product.name if old_product else "-"
            if exchange.new_product_id:
                new_product = self.session.get(Product, exchange.new_product_id)
                new_name = new_product.name if new_product else "-"
            exchange_info = QLabel(
                f"Exchange: {old_name} ({format_money(exchange.old_value)}) "
                f"&rarr; {new_name} ({format_money(exchange.new_value)}) "
                f"&nbsp; Difference: <b>{format_money(exchange.difference)}</b>"
            )
            self.content_layout.addWidget(exchange_info)

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item
