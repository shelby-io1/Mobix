"""Product catalog service: full CRUD, filters, images, details."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import or_, select

from ..core.constants import AUDIT_PRODUCT_CREATED, AUDIT_PRODUCT_UPDATED
from ..core.exceptions import DuplicateError, NotFoundError, ValidationError
from ..models.enums import ProductType
from ..models.product import Product, ProductImage
from ..repositories.product_repository import ProductRepository
from ..utils.storage import save_product_image
from .audit_service import AuditService
from .base import ServiceBase
from .inventory_service import InventoryService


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


@dataclass
class ProductDetails:
    product: Product
    stock: int
    units_in_stock: int


class ProductService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = ProductRepository(self.session)
        self.inventory = InventoryService(self.session, self.current_user)

    def _validate(self, data: ProductData) -> None:
        if not data.sku.strip():
            raise ValidationError("SKU is required.")
        if not data.name.strip():
            raise ValidationError("Product name is required.")
        if data.cost_price < 0 or data.selling_price < 0:
            raise ValidationError("Prices cannot be negative.")
        if data.warranty_enabled and (not data.warranty_duration_days or data.warranty_duration_days <= 0):
            raise ValidationError("Warranty duration must be a positive number of days.")
        if self.repo.get_by_sku(data.sku) is not None:
            raise DuplicateError(f"SKU '{data.sku}' already exists.")
        if data.barcode and self.repo.get_by_barcode(data.barcode) is not None:
            raise DuplicateError(f"Barcode '{data.barcode}' already exists.")

    def create(self, data: ProductData) -> Product:
        self.require_permission("PRODUCTS_MANAGE")
        self._validate(data)
        product = Product(**data.__dict__)
        self.repo.add(product)
        self.session.flush()
        AuditService(self.session, self.current_user).log(
            AUDIT_PRODUCT_CREATED, "Product", product.id, f"Created product {product.name}"
        )
        return product

    def update(self, product_id: int, data: ProductData) -> Product:
        self.require_permission("PRODUCTS_MANAGE")
        product = self.repo.get_or_404(product_id)
        existing = self.repo.get_by_sku(data.sku)
        if existing is not None and existing.id != product_id:
            raise DuplicateError(f"SKU '{data.sku}' already exists.")
        if data.barcode:
            match = self.repo.get_by_barcode(data.barcode)
            if match is not None and match.id != product_id:
                raise DuplicateError(f"Barcode '{data.barcode}' already exists.")
        for field_name, value in data.__dict__.items():
            setattr(product, field_name, value)
        self.session.flush()
        AuditService(self.session, self.current_user).log(
            AUDIT_PRODUCT_UPDATED, "Product", product.id, f"Updated product {product.name}"
        )
        return product

    def get(self, product_id: int) -> Product:
        self.require_permission("PRODUCTS_VIEW")
        return self.repo.get_or_404(product_id)

    def get_details(self, product_id: int) -> ProductDetails:
        self.require_permission("PRODUCTS_VIEW")
        product = self.repo.get_or_404(product_id)
        stock = self.inventory.stock_for_product(product)
        units_in_stock = (
            len([u for u in product.units if u.status.value == "IN_STOCK"])
            if product.product_type == ProductType.SERIALIZED
            else 0
        )
        return ProductDetails(product=product, stock=stock, units_in_stock=units_in_stock)

    def search(self, term: str) -> list[Product]:
        self.require_permission("PRODUCTS_VIEW")
        return self.repo.search(term)

    def list(self) -> list[Product]:
        self.require_permission("PRODUCTS_VIEW")
        return list(self.repo.list_all())

    def list_filtered(
        self,
        search: str = "",
        category_id: int | None = None,
        brand_id: int | None = None,
        product_type: ProductType | None = None,
        include_inactive: bool = False,
        limit: int = 500,
    ) -> list[Product]:
        self.require_permission("PRODUCTS_VIEW")
        stmt = select(Product).outerjoin(Product.brand)
        if search.strip():
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    Product.name.ilike(term),
                    Product.sku.ilike(term),
                    Product.barcode.ilike(term),
                )
            )
        if category_id:
            stmt = stmt.where(Product.category_id == category_id)
        if brand_id:
            stmt = stmt.where(Product.brand_id == brand_id)
        if product_type:
            stmt = stmt.where(Product.product_type == product_type)
        if not include_inactive:
            stmt = stmt.where(Product.active.is_(True))
        stmt = stmt.order_by(Product.name).limit(limit)
        return list(self.session.scalars(stmt).all())

    def count(self) -> int:
        self.require_permission("PRODUCTS_VIEW")
        return self.repo.count()

    def next_sku(self) -> str:
        """Return the next available auto-generated SKU (``SKU-####``)."""
        counter = int(self.repo.count())
        while True:
            counter += 1
            sku = f"SKU-{counter:04d}"
            if self.repo.get_by_sku(sku) is None:
                return sku

    def deactivate(self, product_id: int) -> Product:
        self.require_permission("PRODUCTS_MANAGE")
        product = self.repo.get_or_404(product_id)
        product.active = False
        self.session.flush()
        return product

    def activate(self, product_id: int) -> Product:
        self.require_permission("PRODUCTS_MANAGE")
        product = self.repo.get_or_404(product_id)
        product.active = True
        self.session.flush()
        return product

    # ---- Images ----
    def list_images(self, product_id: int) -> list[ProductImage]:
        stmt = (
            select(ProductImage)
            .where(ProductImage.product_id == product_id)
            .order_by(ProductImage.sort_order, ProductImage.id)
        )
        return list(self.session.scalars(stmt).all())

    def add_images(self, product_id: int, source_paths: list[str]) -> list[ProductImage]:
        self.require_permission("PRODUCTS_MANAGE")
        self.repo.get_or_404(product_id)
        created: list[ProductImage] = []
        for path in source_paths:
            relative = save_product_image(product_id, path)
            image = ProductImage(product_id=product_id, path=relative)
            self.session.add(image)
            self.session.flush()
            created.append(image)
        return created

    def remove_image(self, image_id: int) -> None:
        self.require_permission("PRODUCTS_MANAGE")
        image = self.session.get(ProductImage, image_id)
        if image is None:
            raise NotFoundError(f"Image #{image_id} not found.")
        self.session.delete(image)
        self.session.flush()
