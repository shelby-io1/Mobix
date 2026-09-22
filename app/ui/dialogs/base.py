"""Standard dialogs: themed in-app overlay popups, confirmations, alerts."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...core.logging_config import get_logger

logger = get_logger(__name__)

# --- Color palette per popup type ---
_TYPE_COLORS = {
    "info":    {"accent": "#4f8cff", "icon": "\u2139"},
    "warning": {"accent": "#f0a93b", "icon": "\u26a0"},
    "error":   {"accent": "#e55a6f", "icon": "\u2716"},
    "confirm": {"accent": "#9b6cff", "icon": "\u2753"},
    "success": {"accent": "#35c48d", "icon": "\u2714"},
}


class _PopupOverlay(QWidget):
    """In-app modal overlay: dark backdrop + centered colored popup card."""

    closed = Signal(str)

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setStyleSheet("background: rgba(0, 0, 0, 120);")
        self._card: QWidget | None = None
        self._result = ""

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._center_card()

    def _center_card(self) -> None:
        if self._card is None:
            return
        pw, ph = self.width(), self.height()
        cw = min(self._card.sizeHint().width(), min(pw - 40, 480))
        self._card.setFixedWidth(cw)
        self._card.adjustSize()
        ch = self._card.height()
        self._card.move((pw - cw) // 2, (ph - ch) // 2)

    def show_card(
        self,
        popup_type: str,
        title: str,
        text: str,
        buttons: list[tuple[str, str]] | None = None,
        destructive: bool = False,
    ) -> None:
        colors = _TYPE_COLORS.get(popup_type, _TYPE_COLORS["info"])
        accent = colors["accent"]

        text_white = "#FFFFFF"
        text_semi = "rgba(255, 255, 255, 0.80)"
        border_semi = "rgba(255, 255, 255, 0.25)"
        hover_light = "rgba(255, 255, 255, 0.15)"

        card = QWidget()
        card.setStyleSheet(
            f"background-color: {accent}; border-radius: 14px;"
        )
        card.setMaximumWidth(480)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.setSpacing(0)

        header = QWidget()
        header.setStyleSheet("background: transparent;")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(24, 20, 14, 10)
        header_layout.setSpacing(12)

        icon_circle = QLabel(colors["icon"])
        icon_circle.setFixedSize(44, 44)
        icon_circle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_circle.setStyleSheet(
            f"background-color: rgba(255, 255, 255, 0.20); color: {text_white};"
            f" font-size: 22px; border-radius: 22px; font-weight: bold;"
        )
        header_layout.addWidget(icon_circle)

        title_label = QLabel(title)
        title_label.setWordWrap(True)
        title_label.setStyleSheet(
            f"font-size: 17px; font-weight: 700; color: {text_white}; background: transparent;"
        )
        header_layout.addWidget(title_label, 1)

        close_btn = QPushButton("\u2715")
        close_btn.setFixedSize(30, 30)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(
            f"QPushButton {{ background-color: transparent; color: {text_semi};"
            f" border: none; font-size: 17px; font-weight: bold; border-radius: 15px; }}"
            f"QPushButton:hover {{ background-color: {hover_light}; color: {text_white}; }}"
            f"QPushButton:pressed {{ background-color: rgba(255, 255, 255, 0.25); }}"
        )
        close_btn.clicked.connect(lambda: self._finish(""))
        header_layout.addWidget(close_btn)
        card_layout.addWidget(header)

        content = QWidget()
        content.setStyleSheet("background: transparent;")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(24, 4, 24, 20)
        content_layout.setSpacing(6)

        msg_label = QLabel(text)
        msg_label.setWordWrap(True)
        msg_label.setStyleSheet(
            f"font-size: 13px; color: {text_semi}; background: transparent; line-height: 1.6;"
        )
        content_layout.addWidget(msg_label)
        content_layout.addStretch(1)
        card_layout.addWidget(content)

        if buttons is None:
            if popup_type == "confirm":
                buttons = [("Cancel", "solid"), ("Confirm", "hollow")]
            else:
                buttons = [("OK", "hollow")]

        btn_bar = QWidget()
        btn_bar.setStyleSheet("background: transparent;")
        btn_layout = QHBoxLayout(btn_bar)
        btn_layout.setContentsMargins(24, 14, 24, 20)
        btn_layout.setSpacing(10)
        btn_layout.addStretch(1)

        for label, style in buttons:
            btn = QPushButton(label)
            btn.setMinimumWidth(100)
            btn.setMinimumHeight(38)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)

            if style == "solid":
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: #FFFFFF; color: {accent};"
                    f" border: none; border-radius: 8px; padding: 8px 22px;"
                    f" font-size: 13px; font-weight: 700; }}"
                    f"QPushButton:hover {{ background-color: rgba(255, 255, 255, 0.88); }}"
                    f"QPushButton:pressed {{ background-color: rgba(255, 255, 255, 0.75); }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: transparent; color: {text_white};"
                    f" border: 1.5px solid {border_semi}; border-radius: 8px;"
                    f" padding: 8px 22px; font-size: 13px; font-weight: 700; }}"
                    f"QPushButton:hover {{ background-color: {hover_light};"
                    f" border-color: rgba(255, 255, 255, 0.50); }}"
                    f"QPushButton:pressed {{ background-color: rgba(255, 255, 255, 0.20); }}"
                )

            btn.clicked.connect(lambda checked, l=label: self._finish(l))
            btn_layout.addWidget(btn)

        card_layout.addWidget(btn_bar)

        if self._card is not None:
            self._card.deleteLater()
        self._card = card
        card.setParent(self)
        card.show()
        self._center_card()
        self.show()
        self.raise_()

    def _finish(self, result: str) -> None:
        self._result = result
        self.hide()
        if self._card:
            self._card.hide()
        self.closed.emit(result)

    def mousePressEvent(self, event) -> None:
        if self._card and not self._card.geometry().contains(event.position().toPoint()):
            self._finish("")
        super().mousePressEvent(event)


# ---------------------------------------------------------------------------
# Public API — overlay popups
# ---------------------------------------------------------------------------

def _find_main_widget(parent: QWidget | None) -> QWidget:
    """Walk up to find the top-level QMainWindow / main widget."""
    w = parent
    while w is not None:
        if w.isWindow():
            return w
        w = w.parentWidget()
    return parent or QWidget()


def _show(
    popup_type: str,
    parent: QWidget | None,
    title: str,
    text: str,
    destructive: bool = False,
) -> None:
    from PySide6.QtCore import QEventLoop

    main = _find_main_widget(parent)
    overlay = _PopupOverlay(main)
    overlay.setGeometry(main.rect())
    overlay.raise_()

    loop = QEventLoop()
    overlay.closed.connect(loop.quit)

    overlay.show_card(popup_type, title, text, destructive=destructive)

    try:
        loop.exec()
    finally:
        overlay.deleteLater()


def show_info(parent: QWidget | None, title: str, text: str) -> None:
    logger.info("%s: %s", title, text)
    _show("info", parent, title, text)


def show_warning(parent: QWidget | None, title: str, text: str) -> None:
    _show("warning", parent, title, text)


def show_error(parent: QWidget | None, title: str, text: str) -> None:
    logger.error("%s: %s", title, text)
    _show("error", parent, title, text)


def confirm(
    parent: QWidget | None, title: str, text: str, destructive: bool = False,
) -> bool:
    """Ask the user to confirm an action. Returns True if accepted."""
    from PySide6.QtCore import QEventLoop

    main = _find_main_widget(parent)
    overlay = _PopupOverlay(main)
    overlay.setGeometry(main.rect())
    overlay.raise_()

    loop = QEventLoop()
    overlay.closed.connect(loop.quit)

    overlay.show_card("confirm", title, text, destructive=destructive)

    try:
        loop.exec()
    finally:
        result = overlay._result
        overlay.deleteLater()

    return result == "Confirm"


# ---------------------------------------------------------------------------
# BaseDialog — original form dialog (unchanged)
# ---------------------------------------------------------------------------

class BaseDialog(QDialog):
    """Dialog with title, content area and OK/Cancel buttons."""

    def __init__(
        self,
        title: str,
        parent: QWidget | None = None,
        ok_text: str = "Save",
        cancel_text: str = "Cancel",
        minimum_width: int = 460,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(minimum_width)

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(20, 18, 20, 16)
        self._layout.setSpacing(14)

        self.heading = QLabel(title)
        self.heading.setObjectName("pageTitle")
        self._layout.addWidget(self.heading)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollArea > QWidget > QWidget { background: transparent; }"
        )

        self.content = QWidget()
        self.content.setStyleSheet("background: transparent;")
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(10)

        self._scroll.setWidget(self.content)
        self._layout.addWidget(self._scroll, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QPushButton(cancel_text)
        self.cancel_button.clicked.connect(self.reject)
        self.ok_button = QPushButton(ok_text)
        self.ok_button.setProperty("class", "primary")
        self.ok_button.clicked.connect(self.accept)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.ok_button)
        self._layout.addLayout(buttons)

    def ok(self) -> bool:
        """Subclasses override to validate before accepting."""
        return True

    def accept(self) -> None:  # type: ignore[override]
        if self.ok():
            super().accept()

    def set_ok_enabled(self, enabled: bool) -> None:
        self.ok_button.setEnabled(enabled)
