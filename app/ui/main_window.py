"""Main application window: login page first, then sidebar + top bar + pages.

The window is opened once and reused: the login screen fills the whole window
(no separate dialog). After a successful login a blank screen with the Mobix
brand fades in, then fades out, and the application shell fades in. On logout
the shell fades out and the login screen fades back in.
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QTimer
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from ..core.database import create_session
from ..core.constants import NAV_PERMISSIONS
from ..services.backup_service import BackupService
from ..services.user_service import UserService
from .components.cards import Toast
from .components.sidebar import NavSidebar, NAV_LABELS
from .components.splash import SplashOverlay
from .components.topbar import TopBar
from .pages.cash_register import CashRegisterPage
from .pages.credit import CreditPage
from .pages.customers import CustomersPage
from .pages.dashboard import DashboardPage
from .pages.data import DataManagementPage
from .pages.employees import EmployeesPage
from .pages.expenses import ExpensesPage
from .pages.insights import InsightsPage
from .pages.login_page import LoginPage
from .pages.placeholder import PlaceholderPage
from .pages.payables import PayablesPage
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
        self._root = QHBoxLayout(central)
        self._root.setContentsMargins(0, 0, 0, 0)
        self._root.setSpacing(0)
        self.setCentralWidget(central)

        self._shell = None
        self._logged_in = False
        self._splash_action = None

        self.splash = SplashOverlay(self)
        self.splash.finished.connect(self._on_splash_finished)

        self.login_page = LoginPage()
        self.login_page.login_succeeded.connect(self._on_login_succeeded)
        self.login_page.quit_requested.connect(self.close)
        self._root.addWidget(self.login_page, 1)

        if current_user is not None:
            QTimer.singleShot(0, lambda: self.complete_setup(current_user))

    # ---------- Login / entry flow ----------

    def _on_login_succeeded(self, user) -> None:
        self.current_user = user
        self._enter_app()

    def complete_setup(self, user) -> None:
        """Enter the app after the first-run owner setup dialog."""
        self.current_user = user
        self._enter_app()

    def _enter_app(self) -> None:
        if self._logged_in:
            return
        self._logged_in = True
        self.login_page.hide()
        self._build_shell(self.current_user)
        self._shell.hide()
        self._splash_action = self._reveal_app
        self.splash.play()

    def _reveal_app(self) -> None:
        self._fade_in_widget(self._shell)

    def _on_splash_finished(self) -> None:
        action = self._splash_action
        self._splash_action = None
        if action is not None:
            action()

    def _on_logout(self) -> None:
        """Fade the app shell out, then return to the login screen."""
        if self._shell is None:
            return
        self._fade_out_widget(self._shell, on_done=self._finish_logout)

    def _finish_logout(self) -> None:
        if hasattr(self, "_clock_timer"):
            self._clock_timer.stop()
        if hasattr(self, "_backup_timer"):
            self._backup_timer.stop()

        if self._shell is not None:
            self._root.removeWidget(self._shell)
            self._shell.deleteLater()
            self._shell = None
        self.sidebar = None
        self.topbar = None
        self.stack = None
        self.pages = {}
        self.toast = None

        status = self.statusBar()
        if status is not None:
            self.setStatusBar(None)
            status.deleteLater()

        self._logged_in = False
        self.current_user = None
        self.login_page.reset()
        self.login_page.show()
        self._fade_in_widget(self.login_page.card_overlay)
        self.login_page.focus_login()

    # ---------- Fade helpers ----------

    @staticmethod
    def _fade_widget(
        widget: QWidget,
        start: float,
        end: float,
        duration_ms: int,
        on_done=None,
    ) -> None:
        widget.show()
        widget.raise_()
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(start)
        widget.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", widget)
        anim.setDuration(duration_ms)
        anim.setStartValue(start)
        anim.setEndValue(end)
        anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        if on_done is not None:
            anim.finished.connect(on_done)
        anim.start()
        widget._fade_anim = anim  # type: ignore[attr-defined]
        widget._fade_effect = effect  # type: ignore[attr-defined]

    def _fade_in_widget(self, widget: QWidget, on_done=None) -> None:
        self._fade_widget(widget, 0.0, 1.0, 350, on_done)

    def _fade_out_widget(self, widget: QWidget, on_done=None) -> None:
        self._fade_widget(widget, 1.0, 0.0, 350, on_done)

    # ---------- Application shell ----------

    def _build_shell(self, user) -> None:
        self._allowed_codes = None
        if user is not None:
            session = create_session()
            try:
                self._allowed_codes = set(UserService(session, user).role_codes(user))
            finally:
                session.close()

        self._shell = QWidget()
        shell_layout = QHBoxLayout(self._shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        self.sidebar = NavSidebar(allowed_codes=self._allowed_codes)
        self.sidebar.navigation_requested.connect(self.show_page)
        shell_layout.addWidget(self.sidebar)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        self.topbar = TopBar()
        self.topbar.refresh_requested.connect(self._refresh_all)
        self.topbar.logout_requested.connect(self._on_logout)
        display = user.full_name or user.username if user is not None else ""
        self.topbar.set_user(display)
        right_layout.addWidget(self.topbar)

        self.stack = QStackedWidget()
        right_layout.addWidget(self.stack, 1)
        shell_layout.addWidget(right, 1)

        self._root.addWidget(self._shell, 1)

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
            elif key == "payables":
                page = PayablesPage(current_user=user)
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
            elif key == "insights":
                page = InsightsPage(current_user=user)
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

    def _refresh_all(self) -> None:
        """Reload every page's data straight from the database."""
        for page in self.pages.values():
            session = getattr(page, "session", None)
            if session is not None:
                try:
                    session.expire_all()
                except Exception:  # noqa: BLE001
                    pass
            for name in ("_reload", "_refresh"):
                reload = getattr(page, name, None)
                if callable(reload):
                    try:
                        reload()
                    except Exception:  # noqa: BLE001
                        pass
        current = self.stack.currentWidget()
        if current is not None and hasattr(current, "on_show"):
            current.on_show()
        self.notify("Data refreshed")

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
