"""Customer service: CRUD, search and outstanding credit."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select

from ..core.exceptions import DuplicateError, ValidationError
from ..models.customer import Customer
from ..models.enums import SaleStatus
from ..models.sale import Sale
from ..repositories.customer_repository import CustomerRepository
from .base import ServiceBase


@dataclass
class CustomerData:
    customer_code: str
    name: str
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    notes: str | None = None
    credit_limit: float = 0.0


class CustomerService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = CustomerRepository(self.session)

    def _validate(self, data: CustomerData, customer_id: int | None = None) -> None:
        if not data.customer_code.strip():
            raise ValidationError("Customer code is required.")
        if not data.name.strip():
            raise ValidationError("Customer name is required.")
        if data.credit_limit < 0:
            raise ValidationError("Credit limit cannot be negative.")
        existing = self.repo.get_by_code(data.customer_code)
        if existing is not None and existing.id != customer_id:
            raise DuplicateError(f"Customer code '{data.customer_code}' already exists.")

    def create(self, data: CustomerData) -> Customer:
        self.require_permission("CUSTOMERS_MANAGE")
        self._validate(data)
        customer = Customer(
            customer_code=data.customer_code.strip(),
            name=data.name.strip(),
            phone=data.phone,
            email=data.email,
            address=data.address,
            notes=data.notes,
            credit_limit=data.credit_limit,
        )
        self.repo.add(customer)
        self.session.flush()
        return customer

    def update(self, customer_id: int, data: CustomerData) -> Customer:
        self.require_permission("CUSTOMERS_MANAGE")
        customer = self.repo.get_or_404(customer_id)
        self._validate(data, customer_id)
        for field_name, value in data.__dict__.items():
            setattr(customer, field_name, value.strip() if isinstance(value, str) else value)
        self.session.flush()
        return customer

    def get(self, customer_id: int) -> Customer:
        return self.repo.get_or_404(customer_id)

    def search(self, term: str, limit: int = 100) -> list[Customer]:
        if not term.strip():
            return list(self.repo.list_all(limit=limit))
        return self.repo.search(term, limit)

    def list(self) -> list[Customer]:
        return list(self.repo.list_all())

    def count(self) -> int:
        return self.repo.count()

    def deactivate(self, customer_id: int) -> Customer:
        self.require_permission("CUSTOMERS_MANAGE")
        customer = self.repo.get_or_404(customer_id)
        customer.active = False
        self.session.flush()
        return customer

    def activate(self, customer_id: int) -> Customer:
        self.require_permission("CUSTOMERS_MANAGE")
        customer = self.repo.get_or_404(customer_id)
        customer.active = True
        self.session.flush()
        return customer

    # ---- Credit ----
    def outstanding(self, customer_id: int) -> float:
        amount = self.session.scalar(
            select(func.coalesce(func.sum(Sale.balance), 0)).where(
                Sale.customer_id == customer_id,
                Sale.status != SaleStatus.VOIDED,
            )
        )
        return float(amount or 0)
