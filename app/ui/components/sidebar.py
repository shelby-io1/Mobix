"""Left sidebar navigation."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QLabel,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

# section -> list of (key, label)
NAV_STRUCTURE: list[tuple[str, list[tuple[str, str]]]] = [
    ("MAIN", [("dashboard", "Dashboard")]),
    (
        "SALES",
        [
            ("pos", "POS"),
            ("sales_history", "Sales History"),
            ("returns", "Returns"),
        ],
    ),
    (
        "INVENTORY",
        [
            ("products", "Products"),
            ("stock", "Stock"),
            ("imei", "IMEI Management"),
            ("movements", "Stock Movements"),
        ],
    ),
    (
        "PURCHASES",
        [
            ("purchases_new", "New Purchase"),
            ("purchases_history", "Purchase History"),
            ("suppliers", "Suppliers"),
        ],
    ),
    (
        "CUSTOMERS",
        [
            ("customers", "Customers"),
            ("credit", "Credit / Receivables"),
        ],
    ),
    (
        "SERVICES",
        [
            ("repairs", "Repairs"),
            ("warranty", "Warranty Claims"),
        ],
    ),
    (
        "FINANCE",
        [
            ("expenses", "Expenses"),
            ("cash_register", "Cash Register"),
        ],
    ),
    ("REPORTS", [("reports", "Reports")]),
    ("EMPLOYEES", [("employees", "Employees")]),
    ("SYSTEM", [("settings", "Settings")]),
]

NAV_LABELS = {key: label for _, items in NAV_STRUCTURE for key, label in items}


class NavSidebar(QWidget):
    navigation_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setFixedWidth(232)

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(12, 16, 12, 12)
        self._layout.setSpacing(10)

        brand = QWidget()
        brand.setObjectName("sidebarBrand")
        brand_layout = QVBoxLayout(brand)
        brand_layout.setContentsMargins(4, 0, 4, 0)
        brand_layout.setSpacing(0)
        title = QLabel("Mobix")
        title.setObjectName("sidebarBrandTitle")
        subtitle = QLabel("Retail Intelligence & POS")
        subtitle.setObjectName("sidebarBrandSubtitle")
        brand_layout.addWidget(title)
        brand_layout.addWidget(subtitle)
        self._layout.addWidget(brand)

        self.nav_list = QListWidget()
        self.nav_list.setObjectName("navList")
        self.nav_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.nav_list.setIconSize(QSize(16, 16))
        self.nav_list.setVerticalScrollMode(
            QListWidget.ScrollMode.ScrollPerPixel
        )
        self._key_by_item: dict[int, str] = {}

        for section, items in NAV_STRUCTURE:
            section_item = QListWidgetItem(section)
            section_item.setFlags(Qt.ItemFlag.NoItemFlags)
            section_item.setData(Qt.ItemDataRole.UserRole, "__section__")
            section_item.setSizeHint(QSize(0, 24))
            section_item.setForeground(Qt.GlobalColor.gray)
            self.nav_list.addItem(section_item)

            for key, label in items:
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, key)
                self._key_by_item[self.nav_list.row(item)] = key
                self.nav_list.addItem(item)

        self.nav_list.currentRowChanged.connect(self._on_selection_changed)
        self._layout.addWidget(self.nav_list, 1)

        # Default to Dashboard
        self._select_key("dashboard")

    def _on_selection_changed(self, row: int) -> None:
        if row < 0:
            return
        item = self.nav_list.item(row)
        if item is None or item.data(Qt.ItemDataRole.UserRole) == "__section__":
            return
        self.navigation_requested.emit(item.data(Qt.ItemDataRole.UserRole))

    def _select_key(self, key: str) -> None:
        for row in range(self.nav_list.count()):
            item = self.nav_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == key:
                self.nav_list.setCurrentRow(row)
                return

    def select(self, key: str) -> None:
        self._select_key(key)

    def label_for(self, key: str) -> str:
        return NAV_LABELS.get(key, key.replace("_", " ").title())
