"""Cash register sessions and per-session cash transactions."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin
from .enums import CashSessionStatus, CashTransactionType


class CashRegisterSession(Base, TimestampMixin):
    __tablename__ = "cash_register_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    opened_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    opened_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    opened_cash: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    expected_closing: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    actual_closing: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    difference: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    status: Mapped[CashSessionStatus] = mapped_column(
        String(8), nullable=False, default=CashSessionStatus.OPEN, index=True
    )
    notes: Mapped[str | None] = mapped_column(String(255))

    transactions: Mapped[list["CashRegisterTransaction"]] = relationship(  # noqa: F821
        back_populates="session", cascade="all, delete-orphan"
    )


class CashRegisterTransaction(Base, TimestampMixin):
    __tablename__ = "cash_register_transactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("cash_register_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    transaction_type: Mapped[CashTransactionType] = mapped_column(
        String(24), nullable=False
    )
    amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(String(255))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    session: Mapped[CashRegisterSession] = relationship(back_populates="transactions")
