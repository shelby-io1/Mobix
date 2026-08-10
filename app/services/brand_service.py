"""Brand service: full CRUD with soft deactivation."""

from __future__ import annotations

from ..core.constants import AUDIT_PRODUCT_CREATED
from ..core.exceptions import DuplicateError, ValidationError
from ..models.brand import Brand
from ..repositories.catalog_repository import BrandRepository
from .audit_service import AuditService
from .base import ServiceBase


class BrandService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = BrandRepository(self.session)

    def _validate(self, name: str, brand_id: int | None = None) -> None:
        if not name or not name.strip():
            raise ValidationError("Brand name is required.")
        existing = self.repo.get_by_name(name)
        if existing is not None and existing.id != brand_id:
            raise DuplicateError(f"Brand '{name}' already exists.")

    def create(self, name: str, description: str = "") -> Brand:
        self.require_permission("PRODUCTS_MANAGE")
        self._validate(name)
        brand = Brand(name=name.strip(), description=description.strip() or None)
        self.repo.add(brand)
        self.session.flush()
        AuditService(self.session, self.current_user).log(
            AUDIT_PRODUCT_CREATED, "Brand", brand.id, f"Created brand {brand.name}"
        )
        return brand

    def update(self, brand_id: int, name: str, description: str = "") -> Brand:
        self.require_permission("PRODUCTS_MANAGE")
        brand = self.repo.get_or_404(brand_id)
        self._validate(name, brand_id)
        brand.name = name.strip()
        brand.description = description.strip() or None
        self.session.flush()
        return brand

    def get(self, brand_id: int) -> Brand:
        self.require_permission("PRODUCTS_VIEW")
        return self.repo.get_or_404(brand_id)

    def list(self, search: str = "") -> list[Brand]:
        self.require_permission("PRODUCTS_VIEW")
        return self.repo.search(search)

    def deactivate(self, brand_id: int) -> Brand:
        self.require_permission("PRODUCTS_MANAGE")
        brand = self.repo.get_or_404(brand_id)
        brand.active = False
        self.session.flush()
        return brand

    def activate(self, brand_id: int) -> Brand:
        self.require_permission("PRODUCTS_MANAGE")
        brand = self.repo.get_or_404(brand_id)
        brand.active = True
        self.session.flush()
        return brand
