"""User management: create, update, activate/deactivate, reset passwords.

All mutating operations require the ``EMPLOYEES_MANAGE`` permission and are
written to the audit log.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from ..core.constants import (
    AUDIT_PASSWORD_CHANGED,
    AUDIT_USER_ACTIVATED,
    AUDIT_USER_CREATED,
    AUDIT_USER_DEACTIVATED,
    AUDIT_USER_UPDATED,
)
from ..core.exceptions import DuplicateError, NotFoundError, ValidationError
from ..core.security import hash_password
from ..models.role import Role
from ..models.user import User
from ..repositories.user_repository import UserRepository
from .audit_service import AuditService
from .base import ServiceBase


@dataclass
class UserData:
    username: str
    full_name: str
    role_id: int | None
    password: str | None = None
    active: bool = True


class UserService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = UserRepository(self.session)

    # ---- Reads ----
    def list(self, search: str = "", include_inactive: bool = True) -> list[User]:
        stmt = select(User).order_by(User.full_name)
        if not include_inactive:
            stmt = stmt.where(User.active.is_(True))
        users = list(self.session.scalars(stmt).all())
        term = search.strip().lower()
        if term:
            users = [
                u
                for u in users
                if term in u.username.lower() or term in u.full_name.lower()
            ]
        return users

    def get(self, user_id: int) -> User:
        user = self.session.get(User, user_id)
        if user is None:
            raise NotFoundError("User not found.")
        return user

    def get_by_username(self, username: str) -> User | None:
        return self.repo.get_by_username(username)

    # ---- Mutations ----
    def create(self, data: UserData) -> User:
        self.require_permission("EMPLOYEES_MANAGE")
        self._validate_username(data.username)
        if not data.password:
            raise ValidationError("A password is required for a new user.")
        role = self.session.get(Role, data.role_id) if data.role_id else None
        user = User(
            username=data.username.strip(),
            password_hash=hash_password(data.password),
            full_name=data.full_name.strip(),
            role=role,
            active=data.active,
        )
        self.session.add(user)
        self.session.flush()
        AuditService(self.session, self.current_user).log(
            AUDIT_USER_CREATED, "User", user.id, f"User '{user.username}' created"
        )
        return user

    def update(self, user_id: int, data: UserData) -> User:
        self.require_permission("EMPLOYEES_MANAGE")
        user = self.get(user_id)
        self._validate_username(data.username, exclude=user_id)
        if not data.full_name.strip():
            raise ValidationError("Full name is required.")
        user.username = data.username.strip()
        user.full_name = data.full_name.strip()
        if data.role_id is not None:
            role = self.session.get(Role, data.role_id)
            if role is None:
                raise ValidationError("Selected role does not exist.")
            user.role = role
        elif user.role is not None:
            user.role = None
        if data.password:
            user.password_hash = hash_password(data.password)
        AuditService(self.session, self.current_user).log(
            AUDIT_USER_UPDATED, "User", user.id, f"User '{user.username}' updated"
        )
        return user

    def deactivate(self, user_id: int) -> User:
        self.require_permission("EMPLOYEES_MANAGE")
        user = self.get(user_id)
        if self.current_user is not None and user.id == self.current_user.id:
            raise ValidationError("You cannot deactivate your own account.")
        if not user.active:
            return user
        user.active = False
        AuditService(self.session, self.current_user).log(
            AUDIT_USER_DEACTIVATED, "User", user.id, f"User '{user.username}' deactivated"
        )
        return user

    def activate(self, user_id: int) -> User:
        self.require_permission("EMPLOYEES_MANAGE")
        user = self.get(user_id)
        if user.active:
            return user
        user.active = True
        AuditService(self.session, self.current_user).log(
            AUDIT_USER_ACTIVATED, "User", user.id, f"User '{user.username}' activated"
        )
        return user

    def reset_password(self, user_id: int, new_password: str) -> User:
        """Admin-initiated password reset (no old-password check)."""
        self.require_permission("EMPLOYEES_MANAGE")
        user = self.get(user_id)
        if not new_password or len(new_password) < 4:
            raise ValidationError("New password must be at least 4 characters.")
        user.password_hash = hash_password(new_password)
        AuditService(self.session, self.current_user).log(
            AUDIT_PASSWORD_CHANGED, "User", user.id, f"Password reset for '{user.username}'"
        )
        return user

    def _validate_username(self, username: str, exclude: int | None = None) -> None:
        name = (username or "").strip()
        if not name:
            raise ValidationError("Username is required.")
        if " " in name:
            raise ValidationError("Username cannot contain spaces.")
        existing = self.repo.get_by_username(name)
        if existing is not None and existing.id != exclude:
            raise DuplicateError(f"Username '{name}' is already in use.")

    def role_codes(self, user: User) -> set[str]:
        """Return the permission codes granted to a user's role."""
        if user is None or user.role is None:
            return set()
        return {p.code for p in user.role.permissions}
