"""Top bar: refresh button, user chip and logout button."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)


class TopBar(QWidget):
    refresh_requested = Signal()
    logout_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("topBar")
        self.setFixedHeight(58)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 0, 20, 0)
        layout.setSpacing(12)

        layout.addStretch(1)

        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setProperty("class", "ghost")
        self.refresh_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_button.clicked.connect(self.refresh_requested.emit)
        layout.addWidget(self.refresh_button)

        self.user_label = QLabel("Owner")
        self.user_label.setObjectName("topBarUser")
        layout.addWidget(self.user_label)

        self.logout_button = QPushButton("Logout")
        self.logout_button.setProperty("class", "danger")
        self.logout_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.logout_button.clicked.connect(self.logout_requested.emit)
        layout.addWidget(self.logout_button)

    def set_user(self, display: str) -> None:
        self.user_label.setText(display)
