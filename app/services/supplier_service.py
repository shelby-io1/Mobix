"""Supplier service: CRUD, soft deactivation and outstanding balances."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import func, select

from ..core.exceptions import DuplicateError, ValidationError
from ..models.enums import PurchaseStatus
from ..models.purchase import Purchase
from ..models.supplier import Supplier
from ..repositories.purchase_repository import SupplierRepository
from .base import ServiceBase


@dataclass
class SupplierData:
    supplier_code: str
    name: str
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    notes: str | None = None
    payment_terms: str | None = None


class SupplierService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = SupplierRepository(self.session)

    def _validate(self, data: SupplierData, supplier_id: int | None = None) -> None:
        if not data.supplier_code.strip():
            raise ValidationError("Supplier code is required.")
        if not data.name.strip():
            raise ValidationError("Supplier name is required.")
        existing = self.repo.get_by_code(data.supplier_code)
        if existing is not None and existing.id != supplier_id:
            raise DuplicateError(
                f"Supplier code '{data.supplier_code}' already exists."
            )

    def create(self, data: SupplierData) -> Supplier:
        self.require_permission("SUPPLIERS_MANAGE")
        self._validate(data)
        supplier = Supplier(
            supplier_code=data.supplier_code.strip(),
            name=data.name.strip(),
            phone=data.phone,
            email=data.email,
            address=data.address,
            notes=data.notes,
            payment_terms=data.payment_terms,
        )
        self.repo.add(supplier)
        self.session.flush()
        return supplier

    def update(self, supplier_id: int, data: SupplierData) -> Supplier:
        self.require_permission("SUPPLIERS_MANAGE")
        supplier = self.repo.get_or_404(supplier_id)
        self._validate(data, supplier_id)
        for field_name, value in data.__dict__.items():
            setattr(supplier, field_name, value.strip() if isinstance(value, str) else value)
        self.session.flush()
        return supplier

    def get(self, supplier_id: int) -> Supplier:
        self.require_permission("SUPPLIERS_VIEW")
        return self.repo.get_or_404(supplier_id)

    def list(self, search: str = "", include_inactive: bool = False) -> list[Supplier]:
        self.require_permission("SUPPLIERS_VIEW")
        return self.repo.search(search, include_inactive)

    def count(self) -> int:
        self.require_permission("SUPPLIERS_VIEW")
        return self.repo.count()

    def deactivate(self, supplier_id: int) -> Supplier:
        self.require_permission("SUPPLIERS_MANAGE")
        supplier = self.repo.get_or_404(supplier_id)
        supplier.active = False
        self.session.flush()
        return supplier

    def activate(self, supplier_id: int) -> Supplier:
        self.require_permission("SUPPLIERS_MANAGE")
        supplier = self.repo.get_or_404(supplier_id)
        supplier.active = True
        self.session.flush()
        return supplier

    # ---- Balances ----
    def outstanding(self, supplier_id: int | None = None) -> dict[int, float]:
        """Map supplier_id -> outstanding balance from non-voided purchases."""
        stmt = select(Purchase.supplier_id, func.coalesce(func.sum(Purchase.balance), 0))
        stmt = stmt.where(Purchase.status != PurchaseStatus.VOIDED)
        if supplier_id is not None:
            stmt = stmt.where(Purchase.supplier_id == supplier_id)
        stmt = stmt.group_by(Purchase.supplier_id)
        return {row[0]: float(row[1]) for row in self.session.execute(stmt).all()}

    def total_purchases(self, supplier_id: int) -> float:
        amount = self.session.scalar(
            select(func.coalesce(func.sum(Purchase.total), 0)).where(
                Purchase.supplier_id == supplier_id,
                Purchase.status != PurchaseStatus.VOIDED,
            )
        )
        return float(amount or 0)
