"""Expense service: recording, listing and summaries."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..core.constants import AUDIT_EXPENSE_CREATED, EXPENSE_CATEGORIES
from ..core.exceptions import ValidationError
from ..models.enums import PaymentMethod
from ..models.expense import Expense
from ..repositories.expense_repository import ExpenseRepository
from .audit_service import AuditService
from .base import ServiceBase
from .cash_register_service import CashRegisterService


@dataclass
class ExpenseData:
    category: str
    amount: float
    expense_date: datetime | None = None
    payment_method: PaymentMethod = PaymentMethod.CASH
    description: str | None = None
    reference: str | None = None


class ExpenseService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = ExpenseRepository(self.session)

    @staticmethod
    def categories() -> list[str]:
        return list(EXPENSE_CATEGORIES)

    def create(self, data: ExpenseData) -> Expense:
        self.require_permission("EXPENSES_MANAGE")
        category = data.category.strip()
        if not category:
            raise ValidationError("Expense category is required.")
        if data.amount <= 0:
            raise ValidationError("Expense amount must be positive.")
        with self.begin_nested():
            expense = Expense(
                category=category,
                amount=round(data.amount, 2),
                expense_date=data.expense_date or datetime.now(),
                payment_method=data.payment_method,
                description=data.description,
                reference=data.reference,
                created_by=self.current_user.id if self.current_user else None,
            )
            self.repo.add(expense)
            if data.payment_method == PaymentMethod.CASH:
                CashRegisterService(
                    self.session, self.current_user
                ).record_cash_expense(
                    amount=expense.amount,
                    reference=data.reference or f"EXP-{expense.id}",
                    description=category,
                )
            AuditService(self.session, self.current_user).log(
                AUDIT_EXPENSE_CREATED,
                "Expense",
                expense.id,
                f"Expense {category} {expense.amount:.2f} recorded",
            )
        return expense

    def list(
        self,
        search: str = "",
        category: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[Expense]:
        self.require_permission("EXPENSES_VIEW")
        return self.repo.list_filtered(search, category, start, end)

    def summary(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> dict:
        self.require_permission("EXPENSES_VIEW")
        rows = self.repo.summary(start, end)
        return {
            "by_category": dict(rows),
            "total": round(sum(total for _, total in rows), 2),
        }
