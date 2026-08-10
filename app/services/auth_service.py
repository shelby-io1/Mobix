"""Authentication: verify credentials and manage the current user's password."""

from __future__ import annotations

from sqlalchemy import select

from ..core.constants import AUDIT_LOGIN, AUDIT_PASSWORD_CHANGED
from ..core.exceptions import AuthenticationError, NotFoundError, ValidationError
from ..core.security import hash_password, verify_password
from ..models.user import User
from ..repositories.user_repository import UserRepository
from .audit_service import AuditService
from .base import ServiceBase


class AuthService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = UserRepository(self.session)

    def has_users(self) -> bool:
        """True when at least one user exists (used to gate first-run setup)."""
        return self.session.scalar(select(User.id).limit(1)) is not None

    def authenticate(self, username: str, password: str) -> User:
        """Validate credentials and return the active user.

        Raises ``AuthenticationError`` on unknown user, wrong password or an
        inactive account.
        """
        user = self.repo.get_by_username(username)
        if user is None or not user.active:
            raise AuthenticationError("Invalid username or password.")
        if not verify_password(password, user.password_hash):
            raise AuthenticationError("Invalid username or password.")
        AuditService(self.session, user).log(AUDIT_LOGIN, "User", user.id, f"Login: {user.username}")
        return user

    def change_password(self, user_id: int, old_password: str, new_password: str) -> None:
        """Change a password after verifying the old one (self-service)."""
        if not new_password or len(new_password) < 4:
            raise ValidationError("New password must be at least 4 characters.")
        user = self.session.get(User, user_id)
        if user is None:
            raise NotFoundError("User not found.")
        if not verify_password(old_password, user.password_hash):
            raise ValidationError("Current password is incorrect.")
        user.password_hash = hash_password(new_password)
        AuditService(self.session, self.current_user or user).log(
            AUDIT_PASSWORD_CHANGED, "User", user.id, f"Password changed for {user.username}"
        )
