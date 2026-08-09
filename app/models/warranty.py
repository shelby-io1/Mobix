"""Warranties and warranty claims."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin
from .enums import WarrantyClaimStatus, WarrantyStatus


class Warranty(Base, TimestampMixin):
    __tablename__ = "warranties"

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), nullable=False)
    product_unit_id: Mapped[int | None] = mapped_column(ForeignKey("product_units.id"))
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))
    sale_id: Mapped[int | None] = mapped_column(ForeignKey("sales.id"))
    warranty_start: Mapped[date] = mapped_column(Date, nullable=False)
    warranty_end: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    status: Mapped[WarrantyStatus] = mapped_column(
        String(16), nullable=False, default=WarrantyStatus.ACTIVE, index=True
    )
    terms: Mapped[str | None] = mapped_column(Text)

    customer: Mapped["Customer"] = relationship(  # noqa: F821
        back_populates="warranties"
    )
    product: Mapped["Product"] = relationship()  # noqa: F821
    product_unit: Mapped["ProductUnit"] = relationship()  # noqa: F821
    sale: Mapped["Sale"] = relationship()  # noqa: F821

    claims: Mapped[list["WarrantyClaim"]] = relationship(  # noqa: F821
        back_populates="warranty", cascade="all, delete-orphan"
    )


class WarrantyClaim(Base, TimestampMixin):
    __tablename__ = "warranty_claims"

    id: Mapped[int] = mapped_column(primary_key=True)
    warranty_id: Mapped[int] = mapped_column(
        ForeignKey("warranties.id", ondelete="CASCADE"), nullable=False
    )
    claim_date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    status: Mapped[WarrantyClaimStatus] = mapped_column(
        String(16), nullable=False, default=WarrantyClaimStatus.PENDING
    )
    resolution: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)

    warranty: Mapped[Warranty] = relationship(back_populates="claims")
