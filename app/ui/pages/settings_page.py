"""Settings page: business info, POS/inventory defaults, printing and theme."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.constants import CURRENCIES
from ...core.exceptions import MobixError
from ...core.database import create_session
from ...core.theme import ThemeManager
from ...services.settings_service import SettingsService
from ..dialogs.base import show_error
from .base import BasePage

_PAYMENT_METHODS = [
    "CASH", "CARD", "BANK_TRANSFER", "CREDIT", "STORE_CREDIT", "OTHER",
]
_RECEIPT_SIZES = [("58", "58 mm (thermal)"), ("80", "80 mm (thermal)")]
_THEMES = [("dark", "Dark"), ("light", "Light")]


class SettingsPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Settings",
            "Shop details, POS and inventory defaults, printing and appearance.",
            parent=parent,
        )
        self.current_user = current_user
        self.session = create_session()
        self.service = SettingsService(self.session, self.current_user)
        self.can_manage = self.service.has_permission("SETTINGS_MANAGE")

        self.tabs = QTabWidget()
        self.content_layout.addWidget(self.tabs)
        self.tabs.addTab(self._build_business_tab(), "Business")
        self.tabs.addTab(self._build_pos_tab(), "POS & Inventory")
        self.tabs.addTab(self._build_printing_tab(), "Printing")
        self.tabs.addTab(self._build_appearance_tab(), "Appearance")

        if not self.can_manage:
            note = QLabel(
                "Settings are managed by the Owner (requires the "
                "'Manage settings' permission)."
            )
            note.setObjectName("cardTitle")
            note.setWordWrap(True)
            self.content_layout.addWidget(note)

        self._load_values()

    # ---- Tab builders ------------------------------------------------------
    def _card(self, title: str) -> tuple[QWidget, QFormLayout]:
        box = QWidget()
        box.setObjectName("statCard")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(10)
        label = QLabel(title)
        label.setObjectName("statTitle")
        layout.addWidget(label)
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setVerticalSpacing(10)
        layout.addLayout(form)
        return box, form

    def _build_business_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        box, form = self._card("Shop information")
        self.shop_name = QLineEdit()
        self.shop_address = QLineEdit()
        self.shop_phone = QLineEdit()
        self.shop_email = QLineEdit()
        self.currency = QComboBox()
        for entry in CURRENCIES:
            self.currency.addItem(
                f"{entry['code']}  ({entry['symbol']})  — {entry['name']}",
                entry["code"],
            )
        form.addRow("Shop name", self.shop_name)
        form.addRow("Address", self.shop_address)
        form.addRow("Phone", self.shop_phone)
        form.addRow("Email", self.shop_email)
        form.addRow("Currency", self.currency)
        layout.addWidget(box)

        box, form = self._card("Document numbering")
        self.invoice_prefix = QLineEdit()
        self.purchase_prefix = QLineEdit()
        self.return_prefix = QLineEdit()
        self.repair_prefix = QLineEdit()
        form.addRow("Invoice prefix", self.invoice_prefix)
        form.addRow("Purchase prefix", self.purchase_prefix)
        form.addRow("Return prefix", self.return_prefix)
        form.addRow("Repair prefix", self.repair_prefix)
        layout.addWidget(box)

        layout.addLayout(self._save_row(self._save_business))
        layout.addStretch(1)
        return tab

    def _build_pos_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        box, form = self._card("Sales & tax")
        self.tax_enabled = QCheckBox("Enable sales tax on invoices")
        self.tax_rate = QDoubleSpinBox()
        self.tax_rate.setRange(0, 100)
        self.tax_rate.setDecimals(2)
        self.tax_rate.setSuffix(" %")
        self.payment_method = QComboBox()
        self.payment_method.addItems(_PAYMENT_METHODS)
        form.addRow(self.tax_enabled)
        form.addRow("Default tax rate", self.tax_rate)
        form.addRow("Default payment method", self.payment_method)
        layout.addWidget(box)

        box, form = self._card("Inventory & warranty")
        self.allow_negative_stock = QCheckBox("Allow negative stock levels")
        self.low_stock_alert = QCheckBox("Show low-stock alerts")
        self.warranty_days = QSpinBox()
        self.warranty_days.setRange(0, 3650)
        self.warranty_days.setSuffix(" days")
        self.return_deduction_pct = QSpinBox()
        self.return_deduction_pct.setRange(0, 100)
        self.return_deduction_pct.setSuffix(" %")
        form.addRow(self.allow_negative_stock)
        form.addRow(self.low_stock_alert)
        form.addRow("Default warranty", self.warranty_days)
        form.addRow("Default refund deduction fee", self.return_deduction_pct)
        layout.addWidget(box)

        layout.addLayout(self._save_row(self._save_pos))
        layout.addStretch(1)
        return tab

    def _build_printing_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        box, form = self._card("Receipts")
        self.receipt_size = QComboBox()
        for value, label in _RECEIPT_SIZES:
            self.receipt_size.addItem(label, value)
        hint = QLabel(
            "Receipt width used when printing POS receipts and invoices."
        )
        hint.setObjectName("statCaption")
        hint.setWordWrap(True)
        form.addRow("Paper size", self.receipt_size)
        layout.addWidget(box)
        layout.addWidget(hint)

        layout.addLayout(self._save_row(self._save_printing))
        layout.addStretch(1)
        return tab

    def _build_appearance_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        box, form = self._card("Theme")
        self.theme = QComboBox()
        for value, label in _THEMES:
            self.theme.addItem(label, value)
        hint = QLabel(
            "The selected theme is applied immediately and used on the next launch."
        )
        hint.setObjectName("statCaption")
        hint.setWordWrap(True)
        form.addRow("Theme", self.theme)
        layout.addWidget(box)
        layout.addWidget(hint)

        box, form = self._card("Dashboard")
        self.colorful_cards = QCheckBox("Colorful dashboard stat cards")
        hint2 = QLabel(
            "Adds colored accent borders to stat cards on the dashboard."
        )
        hint2.setObjectName("statCaption")
        hint2.setWordWrap(True)
        form.addRow(self.colorful_cards)
        layout.addWidget(box)
        layout.addWidget(hint2)

        layout.addLayout(self._save_row(self._save_appearance))
        layout.addStretch(1)
        return tab

    # ---- Save helpers ------------------------------------------------------
    def _save_row(self, handler) -> QHBoxLayout:
        row = QHBoxLayout()
        button = QPushButton("Save")
        button.setProperty("class", "primary")
        button.clicked.connect(handler)
        row.addStretch(1)
        row.addWidget(button)
        return row

    def _save(self, values: dict[str, Any], category: str) -> None:
        try:
            self.service.set_many(values, category=category)
            self.session.commit()
            self._notify("Settings saved")
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Settings failed", str(exc))

    def _save_business(self) -> None:
        code = str(self.currency.currentData() or "PKR")
        symbol = next(
            (e["symbol"] for e in CURRENCIES if e["code"] == code), "Rs."
        )
        self._save(
            {
                "shop_name": self.shop_name.text().strip(),
                "shop_address": self.shop_address.text().strip(),
                "shop_phone": self.shop_phone.text().strip(),
                "shop_email": self.shop_email.text().strip(),
                "currency_code": code,
                "currency_symbol": symbol,
                "invoice_prefix": self.invoice_prefix.text().strip(),
                "purchase_prefix": self.purchase_prefix.text().strip(),
                "return_prefix": self.return_prefix.text().strip(),
                "repair_prefix": self.repair_prefix.text().strip(),
            },
            category="business",
        )

    def _save_pos(self) -> None:
        self._save(
            {
                "tax_enabled": "1" if self.tax_enabled.isChecked() else "0",
                "tax_rate": str(self.tax_rate.value()),
                "default_payment_method": self.payment_method.currentText(),
                "allow_negative_stock": "1" if self.allow_negative_stock.isChecked() else "0",
                "low_stock_alert": "1" if self.low_stock_alert.isChecked() else "0",
                "default_warranty_days": str(self.warranty_days.value()),
                "return_deduction_pct": str(self.return_deduction_pct.value()),
            },
            category="pos",
        )

    def _save_printing(self) -> None:
        self._save(
            {
                "receipt_paper_size": str(self.receipt_size.currentData() or "80"),
            },
            category="printing",
        )

    def _save_appearance(self) -> None:
        name = str(self.theme.currentData() or "dark")
        window = self.window()
        if hasattr(window, "app"):
            ThemeManager(window.app).apply(name)
        self._save({
            "theme": name,
            "colorful_cards": "1" if self.colorful_cards.isChecked() else "0",
        }, category="general")

    # ---- Loading -----------------------------------------------------------
    def _load_values(self) -> None:
        get = self.service.get
        self.shop_name.setText(get("shop_name"))
        self.shop_address.setText(get("shop_address"))
        self.shop_phone.setText(get("shop_phone"))
        self.shop_email.setText(get("shop_email"))
        self._set_combo(self.currency, get("currency_code", "PKR"))
        self.invoice_prefix.setText(get("invoice_prefix", "INV"))
        self.purchase_prefix.setText(get("purchase_prefix", "PO"))
        self.return_prefix.setText(get("return_prefix", "RET"))
        self.repair_prefix.setText(get("repair_prefix", "REP"))

        self.tax_enabled.setChecked(self.service.get_bool("tax_enabled"))
        self.tax_rate.setValue(self.service.get_float("tax_rate"))
        self._set_combo(self.payment_method, get("default_payment_method", "CASH"))
        self.allow_negative_stock.setChecked(self.service.get_bool("allow_negative_stock"))
        self.low_stock_alert.setChecked(self.service.get_bool("low_stock_alert"))
        self.warranty_days.setValue(self.service.get_int("default_warranty_days"))
        self.return_deduction_pct.setValue(self.service.get_int("return_deduction_pct"))

        self._set_combo(self.receipt_size, get("receipt_paper_size", "80"))
        self._set_combo(self.theme, get("theme", "dark"))
        self.colorful_cards.setChecked(self.service.get_bool("colorful_cards"))

        if not self.can_manage:
            for widget in self.tabs.findChildren(QLineEdit):
                widget.setEnabled(False)
            for widget in self.tabs.findChildren(QComboBox):
                widget.setEnabled(False)
            for widget in self.tabs.findChildren(QCheckBox):
                widget.setEnabled(False)
            for widget in self.tabs.findChildren(QSpinBox):
                widget.setEnabled(False)
            for widget in self.tabs.findChildren(QDoubleSpinBox):
                widget.setEnabled(False)
            for widget in self.tabs.findChildren(QPushButton):
                widget.setEnabled(False)

    @staticmethod
    def _set_combo(combo: QComboBox, value: str) -> None:
        index = combo.findData(value)
        if index < 0:
            index = combo.findData("")
        combo.setCurrentIndex(index if index >= 0 else 0)

    def on_show(self) -> None:
        self._load_values()

    def _notify(self, message: str) -> None:
        window = self.window()
        if hasattr(window, "notify"):
            window.notify(message)
