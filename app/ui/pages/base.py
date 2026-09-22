"""Base page: consistent header + scrollable content area."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)


class BasePage(QWidget):
    """Every module page extends this and fills ``content_layout``."""

    title_changed = Signal(str)

    def __init__(self, title: str, subtitle: str = "", parent=None, current_user=None):
        super().__init__(parent)
        self.page_title = title
        self.current_user = current_user
        self.setObjectName("pageContainer")

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)

        header = QWidget()
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(2)
        title_label = QLabel(title)
        title_label.setObjectName("pageTitle")
        subtitle_label = QLabel(subtitle)
        subtitle_label.setObjectName("pageSubtitle")
        subtitle_label.setWordWrap(True)
        header_layout.addWidget(title_label)
        if subtitle:
            header_layout.addWidget(subtitle_label)
        root.addWidget(header)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content_host = QWidget()
        self.content_layout = QVBoxLayout(self.content_host)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(16)
        self.scroll.setWidget(self.content_host)
        root.addWidget(self.scroll, 1)

    def set_subtitle(self, subtitle: str) -> None:
        pass

    def on_show(self) -> None:
        """Hook called whenever the page becomes visible in the stack."""

    @property
    def _print_disabled(self) -> bool:
        """True when the current user's role should not have print access."""
        if self.current_user is None:
            return False
        role_name = (self.current_user.role.name if self.current_user.role else "") or ""
        return role_name in ("Cashier", "Technician")
