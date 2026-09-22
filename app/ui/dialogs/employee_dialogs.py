"""Employee (user) and role/permission dialogs."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QWidget,
)

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...models.role import Permission, Role
from ...models.user import User
from ...services.role_service import RoleData, RoleService
from ...services.user_service import UserData, UserService
from .base import BaseDialog, show_error


class UserDialog(BaseDialog):
    """Create or edit a user account."""

    def __init__(self, parent=None, user_id: int | None = None, roles: list[Role] | None = None, current_user=None):
        super().__init__(
            "Edit User" if user_id else "New User",
            parent,
            ok_text="Save",
            minimum_width=520,
        )
        self.user_id = user_id
        self.current_user = current_user
        self.session = create_session()
        role_service = RoleService(self.session, current_user)
        self.roles = roles if roles is not None else role_service.list_roles()

        form = QFormLayout()
        form.setSpacing(10)
        self.username_edit = QLineEdit()
        self.full_name_edit = QLineEdit()
        self.role_combo = QComboBox()
        for role in self.roles:
            self.role_combo.addItem(role.name, role.id)
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText(
            "Leave blank to keep current" if user_id else "Required"
        )
        self.active_check = QCheckBox("Active")
        self.active_check.setChecked(True)

        form.addRow("Username *", self.username_edit)
        form.addRow("Full name *", self.full_name_edit)
        form.addRow("Role *", self.role_combo)
        form.addRow("Password", self.password_edit)
        form.addRow("", self.active_check)
        self.content_layout.addLayout(form)

        if user_id is not None:
            self._load(user_id)

    def _load(self, user_id: int) -> None:
        user = UserService(self.session, self.current_user).get(user_id)
        self.username_edit.setText(user.username)
        self.full_name_edit.setText(user.full_name)
        self.active_check.setChecked(user.active)
        index = self.role_combo.findData(user.role_id)
        if index >= 0:
            self.role_combo.setCurrentIndex(index)

    def _data(self) -> UserData:
        role_id = self.role_combo.currentData()
        return UserData(
            username=self.username_edit.text().strip(),
            full_name=self.full_name_edit.text().strip(),
            role_id=role_id,
            password=self.password_edit.text() or None,
            active=self.active_check.isChecked(),
        )

    def ok(self) -> bool:
        service = UserService(self.session, self.current_user)
        try:
            if self.user_id is None:
                user = service.create(self._data())
                self.user_id = user.id
            else:
                service.update(self.user_id, self._data())
        except MobixError as exc:
            show_error(self, "User save failed", str(exc))
            return False
        self.session.commit()
        return True

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)


class RoleDialog(BaseDialog):
    """Create or edit a role and its permission set.

    System roles (Owner, Manager, Cashier, Technician) keep their names but
    their permissions are still editable.
    """

    def __init__(
        self,
        parent=None,
        role_id: int | None = None,
        permissions: list[Permission] | None = None,
        current_user=None,
    ):
        super().__init__(
            "Edit Role" if role_id else "New Role",
            parent,
            ok_text="Save",
            minimum_width=520,
        )
        self.role_id = role_id
        self.current_user = current_user
        self.session = create_session()
        role_service = RoleService(self.session, current_user)
        self.permissions = permissions if permissions is not None else role_service.list_permissions()
        self._role: Role | None = None
        if role_id is not None:
            self._role = role_service.get_role(role_id)

        form = QFormLayout()
        form.setSpacing(10)
        self.name_edit = QLineEdit()
        self.description_edit = QLineEdit()
        form.addRow("Role name *", self.name_edit)
        form.addRow("Description", self.description_edit)
        self.content_layout.addLayout(form)

        self.perms_list = QListWidget()
        self.perms_list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self._perm_items: dict[str, QCheckBox] = {}
        for perm in self.permissions:
            item = QListWidgetItem()
            check = QCheckBox(f"{perm.label}  ({perm.code})")
            self._perm_items[perm.code] = check
            self.perms_list.addItem(item)
            self.perms_list.setItemWidget(item, check)
        self.perms_list.setMaximumHeight(260)
        self.content_layout.addWidget(self.perms_list)

        if role_id is not None:
            self._load()

    def _load(self) -> None:
        assert self._role is not None
        self.name_edit.setText(self._role.name)
        self.description_edit.setText(self._role.description or "")
        if self._role.is_system:
            self.name_edit.setEnabled(False)
        selected = {p.code for p in self._role.permissions}
        for code, check in self._perm_items.items():
            check.setChecked(code in selected)

    def _data(self):
        codes = [code for code, check in self._perm_items.items() if check.isChecked()]
        return self.name_edit.text().strip(), self.description_edit.text().strip(), codes

    def ok(self) -> bool:
        name, description, codes = self._data()
        service = RoleService(self.session, self.current_user)
        try:
            if self.role_id is None:
                role = service.create_role(RoleData(name, description, codes))
                self.role_id = role.id
            else:
                service.update_role(self.role_id, RoleData(name, description, codes))
        except MobixError as exc:
            show_error(self, "Role save failed", str(exc))
            return False
        self.session.commit()
        return True

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)
