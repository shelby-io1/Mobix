"""Sales and invoice header."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin
from .enums import SaleStatus


class Sale(Base, TimestampMixin):
    __tablename__ = "sales"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_number: Mapped[str] = mapped_column(
        String(32), unique=True, nullable=False, index=True
    )
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"), nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    sale_date: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    status: Mapped[SaleStatus] = mapped_column(
        String(24), nullable=False, default=SaleStatus.COMPLETED, index=True
    )
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    discount: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    paid: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    change: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    balance: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)

    customer: Mapped["Customer"] = relationship(back_populates="sales")  # noqa: F821
    cashier: Mapped["User"] = relationship(back_populates="sales")  # noqa: F821
    items: Mapped[list["SaleItem"]] = relationship(  # noqa: F821
        back_populates="sale", cascade="all, delete-orphan"
    )
    payments: Mapped[list["Payment"]] = relationship(  # noqa: F821
        back_populates="sale", cascade="all, delete-orphan"
    )
    returns: Mapped[list["Return"]] = relationship(back_populates="sale")  # noqa: F821
    units: Mapped[list["ProductUnit"]] = relationship(back_populates="sale")  # noqa: F821
    warranties: Mapped[list["Warranty"]] = relationship(back_populates="sale")  # noqa: F821
