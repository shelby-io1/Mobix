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
from ..core.constants import NAV_PERMISSIONS
from ..services.backup_service import BackupService
from ..services.settings_service import SettingsService
from ..services.user_service import UserService
from .components.cards import Toast
from .components.sidebar import NavSidebar, NAV_LABELS
from .components.topbar import TopBar
from .pages.cash_register import CashRegisterPage
from .pages.credit import CreditPage
from .pages.customers import CustomersPage
from .pages.dashboard import DashboardPage
from .pages.data import DataManagementPage
from .pages.employees import EmployeesPage
from .pages.expenses import ExpensesPage
from .pages.placeholder import PlaceholderPage
from .pages.pos import PosPage
from .pages.products import ProductsPage
from .pages.purchases import NewPurchasePage, PurchasesHistoryPage
from .pages.repairs import RepairsPage
from .pages.reports import ReportsPage
from .pages.returns import ReturnsPage
from .pages.sales import SalesHistoryPage
from .pages.settings_page import SettingsPage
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

        self._allowed_codes = None
        if current_user is not None:
            session = create_session()
            try:
                self._allowed_codes = set(UserService(session, current_user).role_codes(current_user))
            finally:
                session.close()

        self.sidebar = NavSidebar(allowed_codes=self._allowed_codes)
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

        self.show_page(self.sidebar.first_key() or "dashboard")
        self._start_backup_timer()

    def _build_pages(self) -> None:
        self.pages: dict[str, QWidget] = {}
        user = self.current_user
        allowed = self._allowed_codes
        for key, label in NAV_LABELS.items():
            required = NAV_PERMISSIONS.get(key)
            if required is not None and allowed is not None and required not in allowed:
                continue
            if key == "dashboard":
                page: QWidget = DashboardPage(current_user=user)
            elif key == "products":
                page = ProductsPage(current_user=user)
            elif key == "pos":
                page = PosPage(current_user=user)
            elif key == "sales_history":
                page = SalesHistoryPage(current_user=user)
            elif key == "stock":
                page = StockPage(current_user=user)
            elif key == "imei":
                page = ImeiPage(current_user=user)
            elif key == "movements":
                page = MovementsPage(current_user=user)
            elif key == "suppliers":
                page = SuppliersPage(current_user=user)
            elif key == "purchases_new":
                page = NewPurchasePage(current_user=user)
            elif key == "purchases_history":
                page = PurchasesHistoryPage(current_user=user)
            elif key == "customers":
                page = CustomersPage(current_user=user)
            elif key == "credit":
                page = CreditPage(current_user=user)
            elif key == "returns":
                page = ReturnsPage(current_user=user)
            elif key == "repairs":
                page = RepairsPage(current_user=user)
            elif key == "warranty":
                page = WarrantiesPage(current_user=user)
            elif key == "expenses":
                page = ExpensesPage(current_user=user)
            elif key == "cash_register":
                page = CashRegisterPage(current_user=user)
            elif key == "reports":
                page = ReportsPage(current_user=user)
            elif key == "employees":
                page = EmployeesPage(current_user=user)
            elif key == "data":
                page = DataManagementPage(current_user=user)
            elif key == "settings":
                page = SettingsPage(current_user=user)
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
        if hasattr(page, "on_show"):
            page.on_show()

    def _toggle_theme(self) -> None:
        name = ThemeManager(self.app).toggle()
        with create_session() as session:
            SettingsService(session, self.current_user).set("theme", name, category="general")
            session.commit()
        current = self.stack.currentWidget()
        if current is not None and hasattr(current, "on_show"):
            current.on_show()
        self.notify(f"Theme switched to {name.capitalize()}")

    def _update_clock(self) -> None:
        self._clock_label.setText(datetime.now().strftime("%d %b %Y  %I:%M:%S %p"))

    def _start_backup_timer(self) -> None:
        """Check for due automatic backups shortly after startup, then hourly."""

        def _run_auto_backup() -> None:
            try:
                with BackupService() as service:
                    if service.auto_backup_if_due() is not None:
                        self.notify("Automatic backup created")
            except Exception:  # noqa: BLE001 - never crash the app on a backup issue
                pass

        QTimer.singleShot(10_000, _run_auto_backup)
        self._backup_timer = QTimer(self)
        self._backup_timer.timeout.connect(_run_auto_backup)
        self._backup_timer.start(60 * 60 * 1000)
