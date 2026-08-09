"""Customers."""

from __future__ import annotations

from sqlalchemy import Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, ActiveMixin, TimestampMixin


class Customer(Base, ActiveMixin, TimestampMixin):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_code: Mapped[str] = mapped_column(
        String(32), unique=True, nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), index=True)
    email: Mapped[str | None] = mapped_column(String(128))
    address: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    credit_limit: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    store_credit: Mapped[float] = mapped_column(
        Numeric(14, 2), default=0, nullable=False
    )

    sales: Mapped[list["Sale"]] = relationship(back_populates="customer")  # noqa: F821
    payments: Mapped[list["Payment"]] = relationship(back_populates="customer")  # noqa: F821
    returns: Mapped[list["Return"]] = relationship(back_populates="customer")  # noqa: F821
    repairs: Mapped[list["Repair"]] = relationship(back_populates="customer")  # noqa: F821
    warranties: Mapped[list["Warranty"]] = relationship(  # noqa: F821
        back_populates="customer"
    )
