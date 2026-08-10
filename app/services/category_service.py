"""Category service: full CRUD with soft deactivation."""

from __future__ import annotations

from ..core.constants import AUDIT_PRODUCT_CREATED
from ..core.exceptions import DuplicateError, NotFoundError, ValidationError
from ..models.category import Category
from ..repositories.catalog_repository import CategoryRepository
from .audit_service import AuditService
from .base import ServiceBase


class CategoryService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = CategoryRepository(self.session)

    def _validate(self, name: str, category_id: int | None = None) -> None:
        if not name or not name.strip():
            raise ValidationError("Category name is required.")
        existing = self.repo.get_by_name(name)
        if existing is not None and existing.id != category_id:
            raise DuplicateError(f"Category '{name}' already exists.")

    def create(self, name: str, description: str = "") -> Category:
        self.require_permission("PRODUCTS_MANAGE")
        self._validate(name)
        category = Category(name=name.strip(), description=description.strip() or None)
        self.repo.add(category)
        self.session.flush()
        AuditService(self.session, self.current_user).log(
            AUDIT_PRODUCT_CREATED, "Category", category.id, f"Created category {category.name}"
        )
        return category

    def update(self, category_id: int, name: str, description: str = "") -> Category:
        self.require_permission("PRODUCTS_MANAGE")
        category = self.repo.get_or_404(category_id)
        self._validate(name, category_id)
        category.name = name.strip()
        category.description = description.strip() or None
        self.session.flush()
        return category

    def get(self, category_id: int) -> Category:
        self.require_permission("PRODUCTS_VIEW")
        return self.repo.get_or_404(category_id)

    def list(self, search: str = "") -> list[Category]:
        self.require_permission("PRODUCTS_VIEW")
        return self.repo.search(search)

    def deactivate(self, category_id: int) -> Category:
        self.require_permission("PRODUCTS_MANAGE")
        category = self.repo.get_or_404(category_id)
        category.active = False
        self.session.flush()
        return category

    def activate(self, category_id: int) -> Category:
        self.require_permission("PRODUCTS_MANAGE")
        category = self.repo.get_or_404(category_id)
        category.active = True
        self.session.flush()
        return category
