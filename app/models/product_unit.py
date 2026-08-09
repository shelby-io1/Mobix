"""Physical units of serialized products (IMEI/serial tracking)."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, ForeignKey, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Enum as SAEnum

from .base import Base, TimestampMixin
from .enums import UnitStatus, enum_values


class ProductUnit(Base, TimestampMixin):
    __tablename__ = "product_units"

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id"), nullable=False, index=True
    )
    imei1: Mapped[str | None] = mapped_column(String(32), unique=True, index=True)
    imei2: Mapped[str | None] = mapped_column(String(32))
    serial_number: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    purchase_id: Mapped[int | None] = mapped_column(ForeignKey("purchases.id"))
    purchase_item_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_items.id"))
    sale_id: Mapped[int | None] = mapped_column(ForeignKey("sales.id"))
    status: Mapped[UnitStatus] = mapped_column(
        SAEnum(UnitStatus, native_enum=False, values_callable=enum_values, length=16),
        nullable=False,
        default=UnitStatus.IN_STOCK,
        index=True,
    )
    purchase_price: Mapped[float | None] = mapped_column(Numeric(14, 2))
    selling_price: Mapped[float | None] = mapped_column(Numeric(14, 2))
    warranty_start: Mapped[date | None] = mapped_column(Date)
    warranty_end: Mapped[date | None] = mapped_column(Date)

    product: Mapped["Product"] = relationship(back_populates="units")  # noqa: F821
    sale: Mapped["Sale"] = relationship(back_populates="units")  # noqa: F821
    purchase: Mapped["Purchase"] = relationship(back_populates="units")  # noqa: F821
