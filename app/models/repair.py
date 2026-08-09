"""Repair tickets and repair parts."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin
from .enums import RepairStatus


class Repair(Base, TimestampMixin):
    __tablename__ = "repairs"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_number: Mapped[str] = mapped_column(
        String(32), unique=True, nullable=False, index=True
    )
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))
    device_name: Mapped[str] = mapped_column(String(128), nullable=False)
    imei: Mapped[str | None] = mapped_column(String(32), index=True)
    problem_description: Mapped[str | None] = mapped_column(Text)
    diagnosis: Mapped[str | None] = mapped_column(Text)
    technician_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    estimated_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    final_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    parts_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    customer_charge: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    other_costs: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    profit: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    status: Mapped[RepairStatus] = mapped_column(
        String(24), nullable=False, default=RepairStatus.RECEIVED, index=True
    )
    received_date: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    expected_date: Mapped[date | None] = mapped_column(Date)
    completed_date: Mapped[datetime | None] = mapped_column(DateTime)
    delivered_date: Mapped[datetime | None] = mapped_column(DateTime)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    customer: Mapped["Customer"] = relationship(back_populates="repairs")  # noqa: F821
    technician: Mapped["User"] = relationship(  # noqa: F821
        back_populates="repairs", foreign_keys=[technician_id]
    )
    parts: Mapped[list["RepairPart"]] = relationship(  # noqa: F821
        back_populates="repair", cascade="all, delete-orphan"
    )


class RepairPart(Base):
    __tablename__ = "repair_parts"

    id: Mapped[int] = mapped_column(primary_key=True)
    repair_id: Mapped[int] = mapped_column(
        ForeignKey("repairs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_price: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)

    repair: Mapped[Repair] = relationship(back_populates="parts")
    product: Mapped["Product"] = relationship()  # noqa: F821
