"""Login dialog: username + password with audit of failed/successful login."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from ...core.database import create_session
from ...core.exceptions import AuthenticationError, MobixError
from ...models.user import User
from ...services.auth_service import AuthService
from .base import BaseDialog, show_error


class LoginDialog(BaseDialog):
    def __init__(self, parent=None):
        super().__init__(
            "Mobix Login",
            parent,
            ok_text="Login",
            cancel_text="Quit",
            minimum_width=380,
        )
        self.user: User | None = None
        self.session = create_session()

        hint = QLabel("Enter your credentials to open Mobix.")
        hint.setObjectName("pageSubtitle")
        self.content_layout.addWidget(hint)

        form = QFormLayout()
        form.setSpacing(10)
        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("username")
        self.password_edit = QLineEdit()
        self.password_edit.setPlaceholderText("password")
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Username", self.username_edit)
        form.addRow("Password", self.password_edit)
        self.content_layout.addLayout(form)

        self.username_edit.returnPressed.connect(self.password_edit.setFocus)
        self.password_edit.returnPressed.connect(self._try_login)
        self.username_edit.setFocus()

    def _try_login(self) -> None:
        if self.ok():
            self.accept()

    def ok(self) -> bool:
        username = self.username_edit.text().strip()
        password = self.password_edit.text()
        if not username or not password:
            show_error(self, "Login failed", "Please enter both username and password.")
            return False
        try:
            self.user = AuthService(self.session).authenticate(username, password)
            self.session.commit()
        except (AuthenticationError, MobixError) as exc:
            self.session.rollback()
            show_error(self, "Login failed", str(exc))
            return False
        return True

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)
