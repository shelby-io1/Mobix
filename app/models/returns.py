"""Returns, refunds, store credit and exchanges."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin
from .enums import RefundType, ReturnType


class Return(Base, TimestampMixin):
    __tablename__ = "returns"

    id: Mapped[int] = mapped_column(primary_key=True)
    return_number: Mapped[str] = mapped_column(
        String(32), unique=True, nullable=False, index=True
    )
    sale_id: Mapped[int | None] = mapped_column(ForeignKey("sales.id"), nullable=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))
    return_date: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    return_type: Mapped[ReturnType] = mapped_column(
        String(16), nullable=False, default=ReturnType.FULL
    )
    refund_type: Mapped[RefundType] = mapped_column(
        String(16), nullable=False, default=RefundType.CASH
    )
    refund_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    store_credit: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    warranty_deduction: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    is_exchange: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="COMPLETED", nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    sale: Mapped["Sale"] = relationship(back_populates="returns")  # noqa: F821
    customer: Mapped["Customer"] = relationship(back_populates="returns")  # noqa: F821
    items: Mapped[list["ReturnItem"]] = relationship(  # noqa: F821
        back_populates="return_", cascade="all, delete-orphan"
    )
    exchange: Mapped["Exchange"] = relationship(back_populates="return_")  # noqa: F821


class ReturnItem(Base):
    __tablename__ = "return_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    return_id: Mapped[int] = mapped_column(
        ForeignKey("returns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sale_item_id: Mapped[int | None] = mapped_column(ForeignKey("sale_items.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), nullable=False)
    product_unit_id: Mapped[int | None] = mapped_column(ForeignKey("product_units.id"))
    quantity: Mapped[int] = mapped_column(nullable=False)
    amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)

    return_: Mapped[Return] = relationship(back_populates="items")
    sale_item: Mapped["SaleItem"] = relationship(back_populates="return_items")  # noqa: F821


class Exchange(Base, TimestampMixin):
    __tablename__ = "exchanges"

    id: Mapped[int] = mapped_column(primary_key=True)
    return_id: Mapped[int | None] = mapped_column(ForeignKey("returns.id"))
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))
    old_product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"))
    old_product_unit_id: Mapped[int | None] = mapped_column(ForeignKey("product_units.id"))
    new_product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"))
    new_product_unit_id: Mapped[int | None] = mapped_column(ForeignKey("product_units.id"))
    old_value: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    new_value: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    difference: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    exchange_date: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    return_: Mapped[Return] = relationship(back_populates="exchange")
