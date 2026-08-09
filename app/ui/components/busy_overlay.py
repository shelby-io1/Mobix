"""Busy overlay: blocks input and shows an indeterminate progress state."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)


class BusyOverlay(QWidget):
    """Semi-transparent overlay that shows while a background task runs."""

    def __init__(self, parent: QWidget, message: str = "Working..."):
        super().__init__(parent)
        self.setStyleSheet("background-color: rgba(0, 0, 0, 0)")  # keep parent styling
        self._panel = QWidget(self)
        self._panel.setObjectName("card")
        self._panel.setFixedSize(240, 110)

        layout = QVBoxLayout(self._panel)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        self.label = QLabel(message)
        self.label.setObjectName("cardTitle")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.progress = QProgressBar(self._panel)
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)

        layout.addWidget(self.label)
        layout.addWidget(self.progress)

        self.hide()

    def show_overlay(self, message: str | None = None) -> None:
        if message is not None:
            self.label.setText(message)
        parent = self.parentWidget()
        if parent is not None:
            self.resize(parent.size())
            self._panel.move(
                (self.width() - self._panel.width()) // 2,
                (self.height() - self._panel.height()) // 2,
            )
            self.setStyleSheet("background-color: rgba(20, 24, 33, 0.45)")
        self.show()
        self.raise_()

    def hide_overlay(self) -> None:
        self.setStyleSheet("background-color: rgba(0, 0, 0, 0)")
        self.hide()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._panel.move(
            (self.width() - self._panel.width()) // 2,
            (self.height() - self._panel.height()) // 2,
        )
