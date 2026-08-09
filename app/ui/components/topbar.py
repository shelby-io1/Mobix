"""Top bar: page title, theme toggle, user chip."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)


class TopBar(QWidget):
    theme_toggled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("topBar")
        self.setFixedHeight(58)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 0, 20, 0)
        layout.setSpacing(12)

        self.title_label = QLabel("Dashboard")
        self.title_label.setObjectName("topBarTitle")
        layout.addWidget(self.title_label)
        layout.addStretch(1)

        self.theme_button = QPushButton("Toggle theme")
        self.theme_button.setProperty("class", "ghost")
        self.theme_button.setFixedWidth(120)
        self.theme_button.clicked.connect(self.theme_toggled.emit)
        layout.addWidget(self.theme_button)

        self.user_label = QLabel("Owner")
        self.user_label.setObjectName("topBarUser")
        layout.addWidget(self.user_label)

    def set_title(self, title: str) -> None:
        self.title_label.setText(title)

    def set_user(self, display: str) -> None:
        self.user_label.setText(display)
