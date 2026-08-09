"""Products (serialized and non-serialized)."""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Enum as SAEnum

from .base import Base, ActiveMixin, TimestampMixin
from .enums import ProductType, enum_values


class Product(Base, ActiveMixin, TimestampMixin):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("cost_price >= 0", name="cost_price_non_negative"),
        CheckConstraint("selling_price >= 0", name="selling_price_non_negative"),
        CheckConstraint("minimum_stock >= 0", name="minimum_stock_non_negative"),
        CheckConstraint("reorder_quantity >= 0", name="reorder_quantity_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    barcode: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    brand_id: Mapped[int | None] = mapped_column(ForeignKey("brands.id"), nullable=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"), nullable=True)
    description: Mapped[str | None] = mapped_column(Text)
    product_type: Mapped[ProductType] = mapped_column(
        SAEnum(ProductType, native_enum=False, values_callable=enum_values, length=16),
        nullable=False,
        default=ProductType.NON_SERIALIZED,
    )
    unit_type: Mapped[str | None] = mapped_column(String(32))
    cost_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    selling_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    minimum_stock: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reorder_quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    warranty_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    warranty_duration_days: Mapped[int | None] = mapped_column(Integer)

    brand: Mapped["Brand"] = relationship(back_populates="products")  # noqa: F821
    category: Mapped["Category"] = relationship(back_populates="products")  # noqa: F821
    images: Mapped[list["ProductImage"]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )
    units: Mapped[list["ProductUnit"]] = relationship(back_populates="product")  # noqa: F821
    movements: Mapped[list["InventoryMovement"]] = relationship(  # noqa: F821
        back_populates="product"
    )


class ProductImage(Base):
    __tablename__ = "product_images"

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    product: Mapped[Product] = relationship(back_populates="images")
