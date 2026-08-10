"""Employees page: user accounts, roles/permissions and the audit log."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...models.role import Role
from ...models.user import User
from ...services.audit_service import AuditService
from ...services.role_service import RoleService
from ...services.user_service import UserService
from ...utils.formatters import format_date, format_datetime
from ..dialogs.base import confirm, show_error, show_info
from ..dialogs.employee_dialogs import RoleDialog, UserDialog
from .base import BasePage


def _make_table(columns: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    return table


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item


class EmployeesPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Employees",
            "Manage user accounts, roles and permissions, and review the audit log.",
            parent=parent,
        )
        self.current_user = current_user
        self.session = create_session()

        self.tabs = QTabWidget()
        self.content_layout.addWidget(self.tabs)

        self.users_tab = self._build_users_tab()
        self.roles_tab = self._build_roles_tab()
        self.audit_tab = self._build_audit_tab()
        self.tabs.addTab(self.users_tab, "Users")
        self.tabs.addTab(self.roles_tab, "Roles & Permissions")
        self.tabs.addTab(self.audit_tab, "Audit Log")

    # ---- Users tab ----
    def _build_users_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(12)

        toolbar = QHBoxLayout()
        self.new_user_btn = QPushButton("New user")
        self.new_user_btn.setProperty("class", "primary")
        self.edit_user_btn = QPushButton("Edit")
        self.toggle_user_btn = QPushButton("Deactivate")
        self.reset_pwd_btn = QPushButton("Reset password")
        self.refresh_users_btn = QPushButton("Refresh")
        self.users_hint = QLabel()
        self.users_hint.setObjectName("cardTitle")
        self.users_hint.setText("User accounts")

        self.new_user_btn.clicked.connect(self._new_user)
        self.edit_user_btn.clicked.connect(self._edit_user)
        self.toggle_user_btn.clicked.connect(self._toggle_user)
        self.reset_pwd_btn.clicked.connect(self._reset_password)
        self.refresh_users_btn.clicked.connect(self._reload_users)

        toolbar.addWidget(self.users_hint, 1)
        toolbar.addWidget(self.refresh_users_btn)
        toolbar.addWidget(self.reset_pwd_btn)
        toolbar.addWidget(self.toggle_user_btn)
        toolbar.addWidget(self.edit_user_btn)
        toolbar.addWidget(self.new_user_btn)
        layout.addLayout(toolbar)

        self.users_table = _make_table(
            ["Username", "Full name", "Role", "Status", "Permissions"]
        )
        self.users_table.itemSelectionChanged.connect(self._update_user_buttons)
        layout.addWidget(self.users_table)
        return tab

    # ---- Roles tab ----
    def _build_roles_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(12)

        toolbar = QHBoxLayout()
        self.new_role_btn = QPushButton("New role")
        self.new_role_btn.setProperty("class", "primary")
        self.edit_role_btn = QPushButton("Edit role")
        self.delete_role_btn = QPushButton("Delete role")
        self.roles_hint = QLabel("Roles")
        self.roles_hint.setObjectName("cardTitle")

        self.new_role_btn.clicked.connect(self._new_role)
        self.edit_role_btn.clicked.connect(self._edit_role)
        self.delete_role_btn.clicked.connect(self._delete_role)

        toolbar.addWidget(self.roles_hint, 1)
        toolbar.addWidget(self.delete_role_btn)
        toolbar.addWidget(self.edit_role_btn)
        toolbar.addWidget(self.new_role_btn)
        layout.addLayout(toolbar)

        self.roles_table = _make_table(
            ["Role", "Description", "Users", "Permissions", "System"]
        )
        layout.addWidget(self.roles_table)
        return tab

    # ---- Audit tab ----
    def _build_audit_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(12)

        toolbar = QHBoxLayout()
        self.refresh_audit_btn = QPushButton("Refresh")
        self.refresh_audit_btn.setProperty("class", "primary")
        self.audit_hint = QLabel("Recent activity (most recent first)")
        self.audit_hint.setObjectName("cardTitle")
        self.refresh_audit_btn.clicked.connect(self._reload_audit)
        toolbar.addWidget(self.audit_hint, 1)
        toolbar.addWidget(self.refresh_audit_btn)
        layout.addLayout(toolbar)

        self.audit_table = _make_table(
            ["Timestamp", "User", "Action", "Entity", "ID", "Details"]
        )
        layout.addWidget(self.audit_table)
        return tab

    # ---- Users actions ----
    def _selected_user(self) -> User | None:
        row = self.users_table.currentRow()
        if row < 0:
            return None
        user_id = self.users_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if user_id is None:
            return None
        return UserService(self.session, self.current_user).get(int(user_id))

    def _new_user(self) -> None:
        dialog = UserDialog(self, roles=self._roles(), current_user=self.current_user)
        if dialog.exec():
            self._reload_users()
            self._notify("User created")

    def _edit_user(self) -> None:
        user = self._selected_user()
        if user is None:
            show_info(self, "No selection", "Select a user to edit.")
            return
        dialog = UserDialog(self, user_id=user.id, roles=self._roles(), current_user=self.current_user)
        if dialog.exec():
            self._reload_users()
            self._notify("User updated")

    def _toggle_user(self) -> None:
        user = self._selected_user()
        if user is None:
            show_info(self, "No selection", "Select a user.")
            return
        service = UserService(self.session, self.current_user)
        try:
            if user.active:
                if not confirm(self, "Deactivate user", f"Deactivate '{user.username}'?", destructive=True):
                    return
                service.deactivate(user.id)
            else:
                service.activate(user.id)
            self.session.commit()
            self._reload_users()
            self._notify("User status changed")
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Action failed", str(exc))

    def _reset_password(self) -> None:
        user = self._selected_user()
        if user is None:
            show_info(self, "No selection", "Select a user.")
            return
        from PySide6.QtWidgets import QInputDialog

        new_password, ok = QInputDialog.getText(
            self, "Reset password", f"New password for '{user.username}':",
            echo=QInputDialog.EchoMode.Password,
        )
        if not ok:
            return
        try:
            UserService(self.session, self.current_user).reset_password(user.id, new_password)
            self.session.commit()
            self._notify("Password reset")
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Reset failed", str(exc))

    def _roles(self) -> list[Role]:
        return RoleService(self.session, self.current_user).list_roles()

    def _reload_users(self) -> None:
        service = UserService(self.session, self.current_user)
        users = service.list()
        self.users_table.setRowCount(0)
        for user in users:
            row = self.users_table.rowCount()
            self.users_table.insertRow(row)
            username_item = _cell(user.username)
            username_item.setData(Qt.ItemDataRole.UserRole, user.id)
            perms = len(user.role.permissions) if user.role else 0
            cells = [
                username_item,
                _cell(user.full_name),
                _cell(user.role.name if user.role else "—"),
                _cell("Active" if user.active else "Inactive"),
                _cell(str(perms)),
            ]
            for col, item in enumerate(cells):
                self.users_table.setItem(row, col, item)
        self._update_user_buttons()

    def _update_user_buttons(self) -> None:
        user = self._selected_user()
        self.toggle_user_btn.setText("Deactivate" if user and user.active else "Activate")

    # ---- Roles actions ----
    def _selected_role(self) -> Role | None:
        row = self.roles_table.currentRow()
        if row < 0:
            return None
        role_id = self.roles_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if role_id is None:
            return None
        return RoleService(self.session, self.current_user).get_role(int(role_id))

    def _new_role(self) -> None:
        dialog = RoleDialog(self, permissions=self._permissions(), current_user=self.current_user)
        if dialog.exec():
            self._reload_roles()
            self._notify("Role created")

    def _edit_role(self) -> None:
        role = self._selected_role()
        if role is None:
            show_info(self, "No selection", "Select a role to edit.")
            return
        dialog = RoleDialog(self, role_id=role.id, permissions=self._permissions(), current_user=self.current_user)
        if dialog.exec():
            self._reload_roles()
            self._reload_users()
            self._notify("Role updated")

    def _delete_role(self) -> None:
        role = self._selected_role()
        if role is None:
            show_info(self, "No selection", "Select a role to delete.")
            return
        if not confirm(self, "Delete role", f"Delete role '{role.name}'?", destructive=True):
            return
        try:
            RoleService(self.session, self.current_user).delete_role(role.id)
            self.session.commit()
            self._reload_roles()
            self._notify("Role deleted")
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Delete failed", str(exc))

    def _permissions(self):
        return RoleService(self.session, self.current_user).list_permissions()

    def _reload_roles(self) -> None:
        service = RoleService(self.session, self.current_user)
        roles = service.list_roles()
        self.roles_table.setRowCount(0)
        for role in roles:
            row = self.roles_table.rowCount()
            self.roles_table.insertRow(row)
            name_item = _cell(role.name)
            name_item.setData(Qt.ItemDataRole.UserRole, role.id)
            cells = [
                name_item,
                _cell(role.description or ""),
                _cell(str(len(role.users))),
                _cell(str(len(role.permissions))),
                _cell("Yes" if role.is_system else "No"),
            ]
            for col, item in enumerate(cells):
                self.roles_table.setItem(row, col, item)

    # ---- Audit ----
    def _reload_audit(self) -> None:
        entries = AuditService(self.session, self.current_user).list(limit=500)
        self.audit_table.setRowCount(0)
        for entry in entries:
            row = self.audit_table.rowCount()
            self.audit_table.insertRow(row)
            user = entry.user
            cells = [
                _cell(format_datetime(entry.timestamp)),
                _cell(user.username if user else "—"),
                _cell(entry.action),
                _cell(entry.entity or ""),
                _cell(entry.entity_id or ""),
                _cell(entry.details or ""),
            ]
            for col, item in enumerate(cells):
                self.audit_table.setItem(row, col, item)

    def _reload(self) -> None:
        self._reload_users()
        self._reload_roles()
        self._reload_audit()

    def on_show(self) -> None:
        self._reload()

    def _notify(self, message: str) -> None:
        window = self.window()
        if hasattr(window, "notify"):
            window.notify(message)
