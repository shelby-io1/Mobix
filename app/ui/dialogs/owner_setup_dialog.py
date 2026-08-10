"""First-run owner setup dialog: create the initial Owner account."""

from __future__ import annotations

from PySide6.QtWidgets import QFormLayout, QLabel, QLineEdit

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...core.security import hash_password
from ...services.initialization_service import InitializationService
from .base import BaseDialog, show_error


class OwnerSetupDialog(BaseDialog):
    """Collects credentials for the first (Owner) account."""

    def __init__(self, parent=None):
        super().__init__(
            "Welcome to Mobix",
            parent,
            ok_text="Create account",
            cancel_text="Quit",
            minimum_width=440,
        )
        self.session = create_session()
        self.user = None

        hint = QLabel(
            "This looks like a fresh install. Create the Owner account — "
            "it has full access to every module."
        )
        hint.setObjectName("pageSubtitle")
        hint.setWordWrap(True)
        self.content_layout.addWidget(hint)

        form = QFormLayout()
        form.setSpacing(10)
        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("e.g. owner")
        self.full_name_edit = QLineEdit()
        self.full_name_edit.setPlaceholderText("e.g. Store Owner")
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm_edit = QLineEdit()
        self.confirm_edit.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Username *", self.username_edit)
        form.addRow("Full name *", self.full_name_edit)
        form.addRow("Password *", self.password_edit)
        form.addRow("Confirm password *", self.confirm_edit)
        self.content_layout.addLayout(form)

        self.username_edit.setFocus()

    def ok(self) -> bool:
        username = self.username_edit.text().strip()
        full_name = self.full_name_edit.text().strip()
        password = self.password_edit.text()
        if not username or not full_name:
            show_error(self, "Missing details", "Please enter both a username and a full name.")
            return False
        if len(password) < 6:
            show_error(self, "Weak password", "Password must be at least 6 characters.")
            return False
        if password != self.confirm_edit.text():
            show_error(self, "Passwords differ", "The two passwords do not match.")
            return False
        try:
            service = InitializationService(self.session)
            service.initialize()
            self.user = service.create_owner(username, hash_password(password), full_name)
            self.session.commit()
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Setup failed", str(exc))
            return False
        return True

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)
