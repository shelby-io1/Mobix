"""First-run initialization: roles, permissions, default settings, owner.

No fake business data is inserted. The owner account is created only when
the wizard supplies credentials.
"""

from __future__ import annotations

from sqlalchemy import select

from ..core.constants import (
    DEFAULT_ROLES,
    PERMISSIONS,
    ROLE_PERMISSIONS,
)
from ..models.role import Permission, Role
from ..models.user import User
from ..repositories.user_repository import PermissionRepository, RoleRepository
from .base import ServiceBase
from .settings_service import SettingsService


class InitializationService(ServiceBase):
    def seed_roles_and_permissions(self) -> None:
        """Create permission catalogue and default roles (idempotent)."""
        perm_repo = PermissionRepository(self.session)
        role_repo = RoleRepository(self.session)
        existing = {p.code for p in perm_repo.list_all()}
        for entry in PERMISSIONS:
            if entry["code"] not in existing:
                self.session.add(Permission(code=entry["code"], label=entry["label"]))
        self.session.flush()

        role_names = {r.name: r for r in role_repo.list_all()}
        for name, description in DEFAULT_ROLES.items():
            role = role_names.get(name)
            if role is None:
                role = Role(name=name, description=description, is_system=True)
                self.session.add(role)
                self.session.flush()
            # Refresh permission set for system roles each run.
            allowed_codes = ROLE_PERMISSIONS.get(name, [])
            role.permissions = [
                p
                for p in perm_repo.list_all()
                if p.code in allowed_codes
            ]
        self.session.flush()

    def create_owner(self, username: str, password_hash: str, full_name: str) -> User:
        from ..core.exceptions import DuplicateError

        owner_role = RoleRepository(self.session).get_by_name("Owner")
        existing = self.session.scalar(
            select(User).where(User.username == username)
        )
        if existing is not None:
            raise DuplicateError(f"Username '{username}' is already in use.")
        owner = User(
            username=username,
            password_hash=password_hash,
            full_name=full_name,
            role=owner_role,
            active=True,
        )
        self.session.add(owner)
        self.session.flush()
        return owner

    def initialize(self) -> bool:
        """Run all initialization steps. Returns True if a fresh install."""
        settings = SettingsService(self.session)
        settings.ensure_defaults()
        self.seed_roles_and_permissions()
        self.session.commit()
        return True
