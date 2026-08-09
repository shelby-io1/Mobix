"""Standard dialogs: confirmations, errors, information."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...core.logging_config import get_logger

logger = get_logger(__name__)


def _message(parent: QWidget | None, icon, title: str, text: str) -> None:
    box = QMessageBox(icon, title, text, QMessageBox.StandardButton.Ok, parent)
    box.exec()


def show_error(parent: QWidget | None, title: str, text: str) -> None:
    logger.error("%s: %s", title, text)
    _message(parent, QMessageBox.Icon.Critical, title, text)


def show_warning(parent: QWidget | None, title: str, text: str) -> None:
    _message(parent, QMessageBox.Icon.Warning, title, text)


def show_info(parent: QWidget | None, title: str, text: str) -> None:
    _message(parent, QMessageBox.Icon.Information, title, text)


def confirm(parent: QWidget | None, title: str, text: str, destructive: bool = False) -> bool:
    """Ask the user to confirm an action. Returns True if accepted."""
    box = QMessageBox(
        QMessageBox.Icon.Warning if destructive else QMessageBox.Icon.Question,
        title,
        text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        parent,
    )
    yes_button = box.button(QMessageBox.StandardButton.Yes)
    yes_button.setText("Yes")
    yes_button.setFocus()
    box.exec()
    return box.standardButton(box.clickedButton()) == QMessageBox.StandardButton.Yes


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

        self.content = QWidget(self)
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(10)
        self._layout.addWidget(self.content)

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
