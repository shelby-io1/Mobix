"""Role and permission management (configurable roles)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select

from ..core.constants import (
    AUDIT_PERMISSIONS_CHANGED,
    AUDIT_ROLE_CREATED,
    AUDIT_ROLE_DELETED,
    AUDIT_ROLE_UPDATED,
    PERMISSIONS,
)
from ..core.exceptions import DuplicateError, NotFoundError, ValidationError
from ..models.role import Permission, Role
from ..repositories.user_repository import PermissionRepository, RoleRepository
from .audit_service import AuditService
from .base import ServiceBase


@dataclass
class RoleData:
    name: str
    description: str = ""
    permission_codes: list[str] | None = None


class RoleService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.role_repo = RoleRepository(self.session)
        self.perm_repo = PermissionRepository(self.session)

    # ---- Reads ----
    def list_roles(self) -> list[Role]:
        return list(self.session.scalars(select(Role).order_by(Role.name)).all())

    def list_permissions(self) -> list[Permission]:
        return list(self.session.scalars(select(Permission).order_by(Permission.id)).all())

    def permission_catalogue(self) -> list[dict[str, str]]:
        return [{"code": p["code"], "label": p["label"]} for p in PERMISSIONS]

    def get_role(self, role_id: int) -> Role:
        role = self.session.get(Role, role_id)
        if role is None:
            raise NotFoundError("Role not found.")
        return role

    def role_permissions(self, role_id: int) -> list[Permission]:
        return list(self.get_role(role_id).permissions)

    # ---- Mutations ----
    def create_role(self, data: RoleData) -> Role:
        self.require_permission("EMPLOYEES_MANAGE")
        name = data.name.strip()
        if not name:
            raise ValidationError("Role name is required.")
        if self.role_repo.get_by_name(name) is not None:
            raise DuplicateError(f"Role '{name}' already exists.")
        role = Role(name=name, description=data.description.strip(), is_system=False)
        self.session.add(role)
        self.session.flush()
        self._apply_permissions(role, data.permission_codes or [])
        AuditService(self.session, self.current_user).log(
            AUDIT_ROLE_CREATED, "Role", role.id, f"Role '{role.name}' created"
        )
        return role

    def update_role(self, role_id: int, data: RoleData) -> Role:
        self.require_permission("EMPLOYEES_MANAGE")
        role = self.get_role(role_id)
        name = data.name.strip()
        if not name:
            raise ValidationError("Role name is required.")
        existing = self.role_repo.get_by_name(name)
        if existing is not None and existing.id != role.id:
            raise DuplicateError(f"Role '{name}' already exists.")
        if role.is_system and name != role.name:
            raise ValidationError("System roles cannot be renamed.")
        role.name = name
        role.description = data.description.strip()
        if data.permission_codes is not None:
            self._apply_permissions(role, data.permission_codes)
        AuditService(self.session, self.current_user).log(
            AUDIT_ROLE_UPDATED, "Role", role.id, f"Role '{role.name}' updated"
        )
        return role

    def set_role_permissions(self, role_id: int, codes: list[str]) -> Role:
        self.require_permission("EMPLOYEES_MANAGE")
        role = self.get_role(role_id)
        self._apply_permissions(role, codes)
        AuditService(self.session, self.current_user).log(
            AUDIT_PERMISSIONS_CHANGED, "Role", role.id, f"Permissions updated for '{role.name}'"
        )
        return role

    def delete_role(self, role_id: int) -> None:
        self.require_permission("EMPLOYEES_MANAGE")
        role = self.get_role(role_id)
        if role.is_system:
            raise ValidationError("System roles cannot be deleted.")
        if role.users:
            raise ValidationError(
                f"Role '{role.name}' is assigned to users and cannot be deleted."
            )
        name = role.name
        self.session.delete(role)
        AuditService(self.session, self.current_user).log(
            AUDIT_ROLE_DELETED, "Role", role_id, f"Role '{name}' deleted"
        )

    def _apply_permissions(self, role: Role, codes: list[str]) -> None:
        allowed = set(codes)
        role.permissions = [
            p for p in self.perm_repo.list_all() if p.code in allowed
        ]
        self.session.flush()
