"""Main application window: sidebar + top bar + stacked pages."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from ..core.database import create_session
from ..core.theme import ThemeManager
from ..services.settings_service import SettingsService
from .components.cards import Toast
from .components.sidebar import NavSidebar, NAV_LABELS
from .components.topbar import TopBar
from .pages.dashboard import DashboardPage
from .pages.cash_register import CashRegisterPage
from .pages.credit import CreditPage
from .pages.customers import CustomersPage
from .pages.expenses import ExpensesPage
from .pages.placeholder import PlaceholderPage
from .pages.products import ProductsPage
from .pages.pos import PosPage
from .pages.purchases import NewPurchasePage, PurchasesHistoryPage
from .pages.repairs import RepairsPage
from .pages.reports import ReportsPage
from .pages.returns import ReturnsPage
from .pages.sales import SalesHistoryPage
from .pages.stock import ImeiPage, MovementsPage, StockPage
from .pages.suppliers import SuppliersPage
from .pages.warranties import WarrantiesPage


class MainWindow(QMainWindow):
    def __init__(self, app, current_user=None):
        super().__init__()
        self.app = app
        self.current_user = current_user
        self.setObjectName("mainWindow")
        self.setWindowTitle("Mobix")
        self.resize(1360, 820)
        self.setMinimumSize(1100, 700)

        central = QWidget()
        central.setObjectName("pageContainer")
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = NavSidebar()
        self.sidebar.navigation_requested.connect(self.show_page)
        root.addWidget(self.sidebar)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        self.topbar = TopBar()
        self.topbar.theme_toggled.connect(self._toggle_theme)
        right_layout.addWidget(self.topbar)

        self.stack = QStackedWidget()
        right_layout.addWidget(self.stack, 1)
        root.addWidget(right, 1)

        self.setCentralWidget(central)

        self._build_pages()
        self._install_toast()

        status = QStatusBar()
        self.setStatusBar(status)
        self._clock_label = QLabel()
        status.addPermanentWidget(self._clock_label)
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start(1000)
        self._update_clock()

        self.show_page("dashboard")

    def _build_pages(self) -> None:
        self.pages: dict[str, QWidget] = {}
        for key, label in NAV_LABELS.items():
            if key == "dashboard":
                page: QWidget = DashboardPage()
            elif key == "products":
                page = ProductsPage()
            elif key == "pos":
                page = PosPage()
            elif key == "sales_history":
                page = SalesHistoryPage()
            elif key == "stock":
                page = StockPage()
            elif key == "imei":
                page = ImeiPage()
            elif key == "movements":
                page = MovementsPage()
            elif key == "suppliers":
                page = SuppliersPage()
            elif key == "purchases_new":
                page = NewPurchasePage()
            elif key == "purchases_history":
                page = PurchasesHistoryPage()
            elif key == "customers":
                page = CustomersPage()
            elif key == "credit":
                page = CreditPage()
            elif key == "returns":
                page = ReturnsPage()
            elif key == "repairs":
                page = RepairsPage()
            elif key == "warranty":
                page = WarrantiesPage()
            elif key == "expenses":
                page = ExpensesPage()
            elif key == "cash_register":
                page = CashRegisterPage()
            elif key == "reports":
                page = ReportsPage()
            else:
                page = PlaceholderPage(key, label)
            self.stack.addWidget(page)
            self.pages[key] = page

    def _install_toast(self) -> None:
        self.toast = Toast(self)
        self.toast.hide()

    def notify(self, message: str, duration_ms: int = 3000) -> None:
        self.toast.show_message(message, duration_ms)

    def show_page(self, key: str) -> None:
        page = self.pages.get(key)
        if page is None:
            return
        self.stack.setCurrentWidget(page)
        self.topbar.set_title(self.sidebar.label_for(key))
        if hasattr(page, "on_show"):
            page.on_show()

    def _toggle_theme(self) -> None:
        name = ThemeManager(self.app).toggle()
        with create_session() as session:
            SettingsService(session).set("theme", name, category="general")
            session.commit()
        self.notify(f"Theme switched to {name.capitalize()}")

    def _update_clock(self) -> None:
        self._clock_label.setText(datetime.now().strftime("%d %b %Y  %I:%M:%S %p"))
