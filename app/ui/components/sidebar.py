"""Left sidebar navigation with smooth animated dropdown sections."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ...core.constants import NAV_PERMISSIONS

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
            ("payables", "Payables"),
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
    ("REPORTS", [("reports", "Reports"), ("insights", "Intelligence")]),
    ("EMPLOYEES", [("employees", "Employees")]),
    ("SYSTEM", [("data", "Backup / Data"), ("settings", "Settings")]),
]

NAV_LABELS = {key: label for _, items in NAV_STRUCTURE for key, label in items}

_OPEN = "\u25be "   # small triangle down
_CLOSED = "\u25b8 "  # small triangle right
_ANIM_MS = 200
_EASING = QEasingCurve.Type.InOutCubic


class NavSection(QWidget):
    """A dropdown section: clickable header + animated collapsible body."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("navSectionWidget")
        self._expanded = True
        self._title = title

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.header = QToolButton()
        self.header.setObjectName("navSectionButton")
        self.header.setCheckable(True)
        self.header.setChecked(True)
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self._update_label()
        self.header.toggled.connect(self._on_toggled)
        layout.addWidget(self.header)

        self.body = QWidget()
        self.body.setObjectName("navSectionBody")
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(0)
        layout.addWidget(self.body)

        self._anim = QPropertyAnimation(self.body, b"maximumHeight", self)
        self._anim.setDuration(_ANIM_MS)
        self._anim.setEasingCurve(_EASING)

    def _update_label(self) -> None:
        self.header.setText(f"{_OPEN if self._expanded else _CLOSED}{self._title}")

    def set_title(self, title: str) -> None:
        self._title = title
        self._update_label()

    def _on_toggled(self, checked: bool) -> None:
        self._expanded = checked
        self._update_label()
        self._anim.stop()
        target = self.body.sizeHint().height() if checked else 0
        self._anim.setStartValue(self.body.height())
        self._anim.setEndValue(target)
        self._anim.start()

    def set_expanded(self, expanded: bool) -> None:
        self.header.setChecked(expanded)

    def is_expanded(self) -> bool:
        return self._expanded

    def set_body_height_initial(self) -> None:
        self.body.setMaximumHeight(self.body.sizeHint().height())


class NavSidebar(QWidget):
    navigation_requested = Signal(str)

    def __init__(self, parent=None, allowed_codes: set[str] | None = None):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setFixedWidth(232)

        self._button_for_key: dict[str, QPushButton] = {}
        self._section_for_key: dict[str, NavSection] = {}
        self._selected_button: QPushButton | None = None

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

        self.scroll = QScrollArea()
        self.scroll.setObjectName("navScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        content = QWidget()
        content.setObjectName("navContent")
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(0)
        self.scroll.setWidget(content)
        self._layout.addWidget(self.scroll, 1)

        allowed = allowed_codes if allowed_codes is not None else {NAV_PERMISSIONS[k] for k in NAV_PERMISSIONS}

        for section, items in NAV_STRUCTURE:
            visible = [
                (key, label)
                for key, label in items
                if NAV_PERMISSIONS.get(key) in allowed or key not in NAV_PERMISSIONS
            ]
            if not visible:
                continue

            section_widget = NavSection(section)
            section_widget.set_title(section)
            self.content_layout.addWidget(section_widget)

            for key, label in visible:
                button = QPushButton(label)
                button.setObjectName("navButton")
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(
                    lambda _=False, k=key, b=button: self._on_nav_clicked(k, b)
                )
                section_widget.body_layout.addWidget(button)
                self._button_for_key[key] = button
                self._section_for_key[key] = section_widget

            section_widget.set_body_height_initial()

        self.content_layout.addStretch(1)

        self._select_first_permitted()

    def _on_nav_clicked(self, key: str, button: QPushButton) -> None:
        self._set_selected(button)
        self.navigation_requested.emit(key)

    def _set_selected(self, button: QPushButton) -> None:
        if self._selected_button is not None and self._selected_button is not button:
            self._selected_button.setChecked(False)
        button.setChecked(True)
        self._selected_button = button

    def _select_key(self, key: str) -> None:
        button = self._button_for_key.get(key)
        if button is None:
            return
        section = self._section_for_key.get(key)
        if section is not None and not section.is_expanded():
            section.set_expanded(True)
        self._set_selected(button)

    def _select_first_permitted(self) -> None:
        key = self.first_key()
        if key is not None:
            self._select_key(key)

    def first_key(self) -> str | None:
        for section, items in NAV_STRUCTURE:
            for key, label in items:
                if key in self._button_for_key:
                    return key
        return None

    def select(self, key: str) -> None:
        self._select_key(key)

    def label_for(self, key: str) -> str:
        return NAV_LABELS.get(key, key.replace("_", " ").title())
