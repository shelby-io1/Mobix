"""Reusable widgets: stat cards, empty states, toasts, busy overlay."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)


class StatCard(QFrame):
    """Dashboard KPI card with title, value and optional caption."""

    def __init__(self, title: str, value: str = "-", caption: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("statCard")
        self.setMinimumWidth(180)
        self.setMinimumHeight(92)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(4)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("statTitle")
        self.value_label = QLabel(value)
        self.value_label.setObjectName("statValue")
        self.caption_label = QLabel(caption)
        self.caption_label.setObjectName("statCaption")

        layout.addWidget(self.title_label)
        layout.addWidget(self.value_label)
        layout.addWidget(self.caption_label)
        self.set_caption_visible(bool(caption))

    def set_value(self, value: str) -> None:
        self.value_label.setText(value)

    def set_caption(self, caption: str) -> None:
        self.caption_label.setText(caption)
        self.set_caption_visible(bool(caption))

    def set_caption_visible(self, visible: bool) -> None:
        self.caption_label.setVisible(visible)

    def set_accent_color(self, color: str | None) -> None:
        """Apply a full-card colored background. Pass None to reset."""
        if color:
            r, g, b = int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)
            self.setStyleSheet(
                f"QFrame#statCard {{ "
                f"background-color: rgba({r}, {g}, {b}, 0.15); "
                f"border: 1px solid rgba({r}, {g}, {b}, 0.35); "
                f"border-radius: 12px; }}"
            )
        else:
            self.setStyleSheet("")


class EmptyState(QWidget):
    """Friendly empty-state block with title and message."""

    def __init__(self, title: str, message: str, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(6)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("emptyTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setWordWrap(True)
        self.message_label = QLabel(message)
        self.message_label.setObjectName("emptyMessage")
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setWordWrap(True)

        layout.addWidget(self.title_label)
        layout.addWidget(self.message_label)


class Toast(QWidget):
    """Floating toast notification shown over a parent widget."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        self.label = QLabel()
        self.label.setObjectName("toastLabel")
        layout.addWidget(self.label)

        self.hide()
        self._timer = None

    def show_message(self, message: str, duration_ms: int = 3000) -> None:
        from PySide6.QtCore import QTimer

        self.label.setText(message)
        self.adjustSize()
        parent = self.parentWidget()
        if parent is not None:
            self.move(
                parent.width() - self.width() - 24,
                parent.height() - self.height() - 24,
            )
        self.show()
        self.raise_()
        if self._timer is not None:
            self._timer.stop()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self._timer.start(duration_ms)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        parent = self.parentWidget()
        if parent is not None:
            self.move(
                parent.width() - self.width() - 24,
                parent.height() - self.height() - 24,
            )
