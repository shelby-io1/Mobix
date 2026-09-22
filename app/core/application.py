"""Application bootstrap: QApplication, logging, database, theme, error hook."""

from __future__ import annotations

import sys

from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from .config import get_paths, get_settings
from .database import create_session, init_database
from .logging_config import get_logger, setup_logging
from .theme import ThemeManager
from ..services.initialization_service import InitializationService
from ..services.settings_service import SettingsService

logger = get_logger(__name__)


def install_exception_hook() -> None:
    """Show a friendly dialog for unhandled exceptions and log the details."""

    def hook(exc_type, exc, traceback) -> None:
        if issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
            sys.__excepthook__(exc_type, exc, traceback)
            return
        logger.critical(
            "Unhandled exception", exc_info=(exc_type, exc, traceback)
        )
        try:
            QMessageBox.critical(
                None,
                "Unexpected error",
                f"An unexpected error occurred and the operation was stopped.\n\n{exc}",
            )
        except Exception:
            pass

    sys.excepthook = hook


def build_application(argv: list[str] | None = None) -> QApplication:
    app = QApplication(argv or sys.argv)
    app.setApplicationName("Mobix")
    app.setApplicationDisplayName("Mobix")
    app.setOrganizationName("Mobix")
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    icon_path = get_paths().base_dir / "icon.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    setup_logging()
    install_exception_hook()

    init_database()
    with create_session() as session:
        InitializationService(session).initialize()

    theme = get_settings().default_theme
    with create_session() as session:
        saved_theme = SettingsService(session).get("theme")
        if saved_theme in {"dark", "light"}:
            theme = saved_theme
    ThemeManager(app).apply(theme)
    logger.info("Application started.")
    return app
