"""Audit service: record important operations."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.exceptions import NotFoundError
from ..models.audit_log import AuditLog
from .base import ServiceBase


class AuditService(ServiceBase):
    def log(
        self,
        action: str,
        entity: str | None = None,
        entity_id: str | int | None = None,
        details: str | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            user_id=self.current_user.id if self.current_user else None,
            action=action,
            entity=entity,
            entity_id=str(entity_id) if entity_id is not None else None,
            details=details,
        )
        self.session.add(entry)
        return entry

    def list(
        self,
        limit: int = 200,
        action: str | None = None,
        user_id: int | None = None,
        session: Session | None = None,
    ) -> list[AuditLog]:
        stmt = select(AuditLog).order_by(AuditLog.timestamp.desc()).limit(limit)
        if action:
            stmt = stmt.where(AuditLog.action == action)
        if user_id:
            stmt = stmt.where(AuditLog.user_id == user_id)
        return list(self.session.scalars(stmt).all())
