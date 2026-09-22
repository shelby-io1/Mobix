"""Cash register repositories: sessions and per-session transactions."""

from __future__ import annotations

from sqlalchemy import select

from ..models.cash_register import (
    CashRegisterSession,
    CashRegisterTransaction,
)
from ..models.enums import CashSessionStatus
from .base import BaseRepository


class CashRegisterSessionRepository(BaseRepository[CashRegisterSession]):
    model = CashRegisterSession

    def open_session(self) -> CashRegisterSession | None:
        return self.session.scalar(
            select(CashRegisterSession)
            .where(CashRegisterSession.status == CashSessionStatus.OPEN.value)
            .order_by(CashRegisterSession.id.desc())
            .limit(1)
        )

    def list_sessions(
        self,
        limit: int = 100,
        start=None,
        end=None,
    ) -> list[CashRegisterSession]:
        stmt = select(CashRegisterSession).order_by(
            CashRegisterSession.opened_at.desc(), CashRegisterSession.id.desc()
        )
        if start is not None:
            stmt = stmt.where(CashRegisterSession.opened_at >= start)
        if end is not None:
            stmt = stmt.where(CashRegisterSession.opened_at <= end)
        return list(self.session.scalars(stmt.limit(limit)).all())


class CashRegisterTransactionRepository(BaseRepository[CashRegisterTransaction]):
    model = CashRegisterTransaction

    def for_session(
        self, session_id: int, limit: int = 1000
    ) -> list[CashRegisterTransaction]:
        stmt = (
            select(CashRegisterTransaction)
            .where(CashRegisterTransaction.session_id == session_id)
            .order_by(CashRegisterTransaction.id.desc())
        )
        return list(self.session.scalars(stmt.limit(limit)).all())
