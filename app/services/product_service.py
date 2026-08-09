"""Product catalog service (Phase 1 scope: full CRUD)."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select

from ..core.constants import AUDIT_PRODUCT_CREATED, AUDIT_PRODUCT_UPDATED
from ..core.exceptions import DuplicateError, ValidationError
from ..models.enums import ProductType
from ..models.product import Product
from ..repositories.product_repository import ProductRepository
from .audit_service import AuditService
from .base import ServiceBase


@dataclass
class ProductData:
    sku: str
    name: str
    product_type: ProductType = ProductType.NON_SERIALIZED
    brand_id: int | None = None
    category_id: int | None = None
    barcode: str | None = None
    description: str | None = None
    unit_type: str | None = None
    cost_price: float = 0.0
    selling_price: float = 0.0
    minimum_stock: int = 0
    reorder_quantity: int = 0
    warranty_enabled: bool = False
    warranty_duration_days: int | None = None
    active: bool = True


class ProductService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = ProductRepository(self.session)

    def _validate(self, data: ProductData) -> None:
        if not data.sku.strip():
            raise ValidationError("SKU is required.")
        if not data.name.strip():
            raise ValidationError("Product name is required.")
        if data.cost_price < 0 or data.selling_price < 0:
            raise ValidationError("Prices cannot be negative.")
        if self.repo.get_by_sku(data.sku) is not None:
            raise DuplicateError(f"SKU '{data.sku}' already exists.")
        if data.barcode and self.repo.get_by_barcode(data.barcode) is not None:
            raise DuplicateError(f"Barcode '{data.barcode}' already exists.")

    def create(self, data: ProductData) -> Product:
        self._validate(data)
        product = Product(**data.__dict__)
        self.repo.add(product)
        self.session.flush()
        AuditService(self.session, self.current_user).log(
            AUDIT_PRODUCT_CREATED, "Product", product.id, f"Created product {product.name}"
        )
        return product

    def update(self, product_id: int, data: ProductData) -> Product:
        product = self.repo.get_or_404(product_id)
        existing = self.repo.get_by_sku(data.sku)
        if existing is not None and existing.id != product_id:
            raise DuplicateError(f"SKU '{data.sku}' already exists.")
        for field_name, value in data.__dict__.items():
            setattr(product, field_name, value)
        self.session.flush()
        AuditService(self.session, self.current_user).log(
            AUDIT_PRODUCT_UPDATED, "Product", product.id, f"Updated product {product.name}"
        )
        return product

    def get(self, product_id: int) -> Product:
        return self.repo.get_or_404(product_id)

    def search(self, term: str) -> list[Product]:
        return self.repo.search(term)

    def list(self) -> list[Product]:
        return list(self.repo.list_all())

    def count(self) -> int:
        return self.repo.count()
