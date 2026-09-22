"""Supplier service: CRUD, soft deactivation, outstanding balances and payables."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select

from ..core.constants import AUDIT_PAYMENT_RECEIVED
from ..core.exceptions import DuplicateError, ValidationError
from ..models.enums import PaymentMethod, PurchaseStatus
from ..models.purchase import Purchase
from ..models.purchase_item import PurchasePayment
from ..models.supplier import Supplier
from ..repositories.purchase_repository import SupplierRepository
from .audit_service import AuditService
from .base import ServiceBase
from .cash_register_service import CashRegisterService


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

    def next_code(self) -> str:
        """Return the next available auto-generated ``SUP-####`` code."""
        counter = int(self.repo.count())
        while True:
            counter += 1
            code = f"SUP-{counter:04d}"
            if self.repo.get_by_code(code) is None:
                return code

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

    def total_outstanding(self) -> float:
        """Sum of all outstanding supplier balances."""
        result = self.session.scalar(
            select(func.coalesce(func.sum(Purchase.balance), 0)).where(
                Purchase.status != PurchaseStatus.VOIDED,
                Purchase.balance > 0,
            )
        )
        return round(float(result or 0), 2)

    # ---- Payables ----
    def record_payment(
        self,
        supplier_id: int,
        amount: float,
        method: PaymentMethod = PaymentMethod.CASH,
        reference: str | None = None,
        notes: str | None = None,
        payment_date: datetime | None = None,
    ) -> list[PurchasePayment]:
        """Pay down supplier debt FIFO across their oldest open purchases."""
        self.require_permission("SUPPLIERS_MANAGE")
        supplier = self.repo.get_or_404(supplier_id)
        if amount <= 0:
            raise ValidationError("Payment amount must be positive.")
        outstanding = self.outstanding(supplier_id).get(supplier_id, 0)
        if amount > outstanding + 0.005:
            raise ValidationError(
                f"Payment ({amount:.2f}) exceeds outstanding balance "
                f"({outstanding:.2f}) for {supplier.name}."
            )

        open_purchases = list(
            self.session.scalars(
                select(Purchase)
                .where(
                    Purchase.supplier_id == supplier_id,
                    Purchase.status != PurchaseStatus.VOIDED,
                    Purchase.balance > 0,
                )
                .order_by(Purchase.purchase_date.asc(), Purchase.id.asc())
            ).all()
        )
        remaining = amount
        created: list[PurchasePayment] = []
        stamp = payment_date or datetime.now()
        with self.session.begin_nested():
            for purchase in open_purchases:
                if remaining <= 0.005:
                    break
                alloc = min(float(purchase.balance), remaining)
                purchase.balance = round(float(purchase.balance) - alloc, 2)
                purchase.paid = round(float(purchase.paid) + alloc, 2)
                remaining = round(remaining - alloc, 2)
                payment = PurchasePayment(
                    purchase_id=purchase.id,
                    supplier_id=supplier.id,
                    amount=alloc,
                    method=method,
                    payment_date=stamp,
                    reference=reference,
                    notes=notes,
                    created_by=self.current_user.id if self.current_user else None,
                )
                self.session.add(payment)
                created.append(payment)
            AuditService(self.session, self.current_user).log(
                AUDIT_PAYMENT_RECEIVED,
                "Supplier",
                supplier.id,
                f"Payment of {amount:.2f} made to {supplier.name}",
            )
            if method == PaymentMethod.CASH:
                CashRegisterService(
                    self.session, self.current_user
                ).record_supplier_payment(
                    amount=amount,
                    reference=reference,
                    description=f"Payment to {supplier.name}",
                )
            self.session.flush()
        return created

    def recent_payments(
        self,
        supplier_id: int | None = None,
        limit: int = 100,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[PurchasePayment]:
        """Recent supplier payments, newest first."""
        self.require_permission("SUPPLIERS_VIEW")
        stmt = (
            select(PurchasePayment)
            .order_by(PurchasePayment.payment_date.desc(), PurchasePayment.id.desc())
            .limit(limit)
        )
        if supplier_id is not None:
            stmt = stmt.where(PurchasePayment.supplier_id == supplier_id)
        if start is not None:
            stmt = stmt.where(PurchasePayment.payment_date >= start)
        if end is not None:
            stmt = stmt.where(PurchasePayment.payment_date <= end)
        return list(self.session.scalars(stmt).all())
