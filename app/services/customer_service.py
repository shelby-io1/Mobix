"""Customer service: CRUD, search, credit payments, history and balances."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select

from ..core.constants import AUDIT_PAYMENT_RECEIVED
from ..core.exceptions import DuplicateError, ValidationError
from ..models.customer import Customer
from ..models.enums import PaymentMethod, SaleStatus
from ..models.payment import Payment
from ..models.sale import Sale
from ..repositories.customer_repository import CustomerRepository
from ..repositories.payment_repository import PaymentRepository
from ..repositories.sale_repository import SaleRepository
from .audit_service import AuditService
from .base import ServiceBase
from .cash_register_service import CashRegisterService


@dataclass
class CustomerData:
    customer_code: str
    name: str
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    notes: str | None = None
    credit_limit: float = 0.0


@dataclass
class CustomerSummary:
    total_purchases: float
    total_paid: float
    outstanding: float
    purchase_count: int
    last_purchase_date: datetime | None


class CustomerService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = CustomerRepository(self.session)
        self.payment_repo = PaymentRepository(self.session)
        self.sale_repo = SaleRepository(self.session)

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
        self.require_permission("CUSTOMERS_VIEW")
        return self.repo.get_or_404(customer_id)

    def search(self, term: str, limit: int = 100) -> list[Customer]:
        self.require_permission("CUSTOMERS_VIEW")
        if not term.strip():
            return list(self.repo.list_all(limit=limit))
        return self.repo.search(term, limit)

    def list(self, include_inactive: bool = False) -> list[Customer]:
        self.require_permission("CUSTOMERS_VIEW")
        customers = list(self.repo.list_all())
        return customers if include_inactive else [c for c in customers if c.active]

    def count(self) -> int:
        self.require_permission("CUSTOMERS_VIEW")
        return self.repo.count()

    # ---- POS walk-in helpers ----
    def get_or_create_by_name(self, name: str, phone: str | None = None) -> Customer:
        """Return the customer matching ``name`` or create a new one.

        Used by the POS walk-in flow so a typed name becomes a real
        customer record visible in the Customers section.
        """
        name = name.strip()
        if not name:
            raise ValidationError("Customer name is required.")
        existing = self.repo.find_by_name(name)
        if existing is not None:
            if phone and not existing.phone:
                existing.phone = phone
            return existing
        return self.create(CustomerData(customer_code=self._next_code(), name=name, phone=phone))

    def _next_code(self) -> str:
        """Generate the next unique ``CUS-####`` customer code."""
        counter = int(self.repo.count())
        while True:
            counter += 1
            code = f"CUS-{counter:04d}"
            if self.repo.get_by_code(code) is None:
                return code

    def next_code(self) -> str:
        """Return the next available auto-generated ``CUS-####`` code."""
        return self._next_code()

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

    # ---- Credit / receivables ----
    def outstanding(self, customer_id: int) -> float:
        """Total unpaid balance for a customer across active sales."""
        self.require_permission("CUSTOMERS_VIEW")
        amount = self.session.scalar(
            select(func.coalesce(func.sum(Sale.balance), 0)).where(
                Sale.customer_id == customer_id,
                Sale.status != SaleStatus.VOIDED,
            )
        )
        return float(amount or 0)

    def outstanding_map(self) -> dict[int, float]:
        """Customer_id -> outstanding balance (only customers with debt)."""
        self.require_permission("CUSTOMERS_VIEW")
        rows = self.session.execute(
            select(Sale.customer_id, func.coalesce(func.sum(Sale.balance), 0))
            .where(
                Sale.customer_id.is_not(None),
                Sale.status != SaleStatus.VOIDED,
            )
            .group_by(Sale.customer_id)
            .having(func.coalesce(func.sum(Sale.balance), 0) > 0)
        ).all()
        return {int(row[0]): float(row[1] or 0) for row in rows}

    def total_receivables(self) -> float:
        self.require_permission("CUSTOMERS_VIEW")
        total = self.session.scalar(
            select(func.coalesce(func.sum(Sale.balance), 0)).where(
                Sale.status != SaleStatus.VOIDED,
            )
        )
        return float(total or 0)

    def summary(self, customer_id: int) -> CustomerSummary:
        self.require_permission("CUSTOMERS_VIEW")
        sales = list(
            self.sale_repo.list_filtered(customer_id=customer_id, limit=1000)
        )
        total_purchases = sum(float(s.total or 0) for s in sales)
        total_paid = sum(float(s.paid or 0) for s in sales)
        outstanding = sum(float(s.balance or 0) for s in sales)
        last = max((s.sale_date for s in sales), default=None)
        return CustomerSummary(
            total_purchases=round(total_purchases, 2),
            total_paid=round(total_paid, 2),
            outstanding=round(outstanding, 2),
            purchase_count=len(sales),
            last_purchase_date=last,
        )

    def purchase_history(self, customer_id: int, limit: int = 200) -> list[Sale]:
        self.require_permission("CUSTOMERS_VIEW")
        return self.sale_repo.list_filtered(customer_id=customer_id, limit=limit)

    def payment_history(self, customer_id: int, limit: int = 200) -> list[Payment]:
        self.require_permission("CUSTOMERS_VIEW")
        return self.payment_repo.for_customer(customer_id, limit)

    def record_payment(
        self,
        customer_id: int,
        amount: float,
        method: PaymentMethod = PaymentMethod.CASH,
        reference: str | None = None,
        notes: str | None = None,
        payment_date: datetime | None = None,
    ) -> list[Payment]:
        """Receive a credit payment and allocate it FIFO to open invoices.

        Runs in a SAVEPOINT: a failure leaves sale balances untouched.
        One Payment row is created per sale settled, with the last row
        carrying the remainder.
        """
        self.require_permission("CUSTOMERS_MANAGE")
        customer = self.repo.get_or_404(customer_id)
        if amount <= 0:
            raise ValidationError("Payment amount must be positive.")
        outstanding = self.outstanding(customer_id)
        if amount > outstanding + 0.005:
            raise ValidationError(
                f"Payment ({amount:.2f}) exceeds the outstanding balance "
                f"({outstanding:.2f}) for {customer.name}."
            )

        open_sales = list(
            self.session.scalars(
                select(Sale)
                .where(
                    Sale.customer_id == customer_id,
                    Sale.status != SaleStatus.VOIDED,
                    Sale.balance > 0,
                )
                .order_by(Sale.sale_date.asc(), Sale.id.asc())
            ).all()
        )
        remaining = amount
        created: list[Payment] = []
        stamp = payment_date or datetime.now()
        with self.session.begin_nested():
            for sale in open_sales:
                if remaining <= 0.005:
                    break
                alloc = min(float(sale.balance), remaining)
                sale.balance = round(float(sale.balance) - alloc, 2)
                sale.paid = round(float(sale.paid) + alloc, 2)
                remaining = round(remaining - alloc, 2)
                payment = Payment(
                    sale_id=sale.id,
                    customer_id=customer.id,
                    amount=alloc,
                    method=method,
                    payment_date=stamp,
                    reference=reference,
                    notes=notes,
                    created_by=self.current_user.id if self.current_user else None,
                )
                self.payment_repo.add(payment)
                created.append(payment)
            AuditService(self.session, self.current_user).log(
                AUDIT_PAYMENT_RECEIVED,
                "Customer",
                customer.id,
                f"Payment of {amount:.2f} received from {customer.name}",
            )
            if method == PaymentMethod.CASH:
                CashRegisterService(
                    self.session, self.current_user
                ).record_customer_payment(
                    amount=amount,
                    reference=reference,
                    description=f"Payment from {customer.name}",
                )
            self.session.flush()
        return created

    # ---- Store credit ----
    def store_credit_balance(self, customer_id: int) -> float:
        customer = self.repo.get_or_404(customer_id)
        return float(customer.store_credit or 0)

    def redeem_store_credit(
        self,
        customer_id: int,
        amount: float,
        reference: str | None = None,
    ) -> list[Payment]:
        """Apply a customer's store credit to their oldest open invoices.

        Reduces the store-credit balance and records STORE_CREDIT payment
        rows, mirroring the FIFO allocation of ``record_payment``.
        """
        self.require_permission("CUSTOMERS_MANAGE")
        customer = self.repo.get_or_404(customer_id)
        if amount <= 0:
            raise ValidationError("Store credit amount must be positive.")
        balance = float(customer.store_credit or 0)
        if amount > balance + 0.005:
            raise ValidationError(
                f"Store credit available is {balance:.2f}, not {amount:.2f}."
            )
        outstanding = self.outstanding(customer_id)
        if amount > outstanding + 0.005:
            raise ValidationError(
                f"Store credit redemption ({amount:.2f}) exceeds the "
                f"outstanding balance ({outstanding:.2f})."
            )

        open_sales = list(
            self.session.scalars(
                select(Sale)
                .where(
                    Sale.customer_id == customer_id,
                    Sale.status != SaleStatus.VOIDED,
                    Sale.balance > 0,
                )
                .order_by(Sale.sale_date.asc(), Sale.id.asc())
            ).all()
        )
        if not open_sales:
            raise ValidationError(
                f"{customer.name} has no outstanding invoices to redeem "
                "store credit against."
            )

        remaining = amount
        created: list[Payment] = []
        stamp = datetime.now()
        with self.session.begin_nested():
            for sale in open_sales:
                if remaining <= 0.005:
                    break
                alloc = min(float(sale.balance), remaining)
                sale.balance = round(float(sale.balance) - alloc, 2)
                sale.paid = round(float(sale.paid) + alloc, 2)
                remaining = round(remaining - alloc, 2)
                payment = Payment(
                    sale_id=sale.id,
                    customer_id=customer.id,
                    amount=alloc,
                    method=PaymentMethod.STORE_CREDIT,
                    payment_date=stamp,
                    reference=reference or "Store credit redemption",
                    created_by=self.current_user.id if self.current_user else None,
                )
                self.payment_repo.add(payment)
                created.append(payment)
            customer.store_credit = round(balance - amount, 2)
            AuditService(self.session, self.current_user).log(
                AUDIT_PAYMENT_RECEIVED,
                "Customer",
                customer.id,
                f"Store credit of {amount:.2f} redeemed by {customer.name}",
            )
            self.session.flush()
        return created
