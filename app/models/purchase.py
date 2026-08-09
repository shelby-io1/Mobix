"""Purchase orders."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin
from .enums import PurchaseStatus


class Purchase(Base, TimestampMixin):
    __tablename__ = "purchases"

    id: Mapped[int] = mapped_column(primary_key=True)
    purchase_number: Mapped[str] = mapped_column(
        String(32), unique=True, nullable=False, index=True
    )
    supplier_id: Mapped[int | None] = mapped_column(
        ForeignKey("suppliers.id"), nullable=True
    )
    purchase_date: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    status: Mapped[PurchaseStatus] = mapped_column(
        String(16), nullable=False, default=PurchaseStatus.COMPLETED
    )
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    discount: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    paid: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    balance: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    supplier: Mapped["Supplier"] = relationship(back_populates="purchases")  # noqa: F821
    items: Mapped[list["PurchaseItem"]] = relationship(  # noqa: F821
        back_populates="purchase", cascade="all, delete-orphan"
    )
    payments: Mapped[list["PurchasePayment"]] = relationship(  # noqa: F821
        back_populates="purchase", cascade="all, delete-orphan"
    )
    units: Mapped[list["ProductUnit"]] = relationship(  # noqa: F821
        back_populates="purchase", foreign_keys="ProductUnit.purchase_id"
    )
