"""User, role and settings repositories."""

from __future__ import annotations

from sqlalchemy import select

from ..models.role import Permission, Role
from ..models.settings import Setting
from ..models.user import User
from .base import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    def get_by_username(self, username: str) -> User | None:
        return self.session.scalar(
            select(User).where(User.username == username.strip())
        )


class RoleRepository(BaseRepository[Role]):
    model = Role

    def get_by_name(self, name: str) -> Role | None:
        return self.session.scalar(select(Role).where(Role.name == name))


class PermissionRepository(BaseRepository[Permission]):
    model = Permission


class SettingsRepository(BaseRepository[Setting]):
    model = Setting

    def get_by_key(self, key: str) -> Setting | None:
        return self.session.scalar(select(Setting).where(Setting.key == key))

    def all_as_dict(self) -> dict[str, str]:
        rows = self.session.scalars(select(Setting)).all()
        return {row.key: row.value or "" for row in rows}
