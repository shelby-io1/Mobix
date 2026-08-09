"""Expense repository: filtered listings and category summaries."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, or_, select

from ..models.expense import Expense
from .base import BaseRepository


class ExpenseRepository(BaseRepository[Expense]):
    model = Expense

    def list_filtered(
        self,
        search: str = "",
        category: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
    ) -> list[Expense]:
        stmt = select(Expense).order_by(
            Expense.expense_date.desc(), Expense.id.desc()
        )
        if search.strip():
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    Expense.category.ilike(term),
                    Expense.description.ilike(term),
                    Expense.reference.ilike(term),
                )
            )
        if category:
            stmt = stmt.where(Expense.category == category)
        if start is not None:
            stmt = stmt.where(Expense.expense_date >= start)
        if end is not None:
            stmt = stmt.where(Expense.expense_date <= end)
        return list(self.session.scalars(stmt.limit(limit)).all())

    def summary(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[tuple[str, float]]:
        stmt = (
            select(
                Expense.category,
                func.coalesce(func.sum(Expense.amount), 0),
            )
            .group_by(Expense.category)
            .order_by(Expense.category.asc())
        )
        if start is not None:
            stmt = stmt.where(Expense.expense_date >= start)
        if end is not None:
            stmt = stmt.where(Expense.expense_date <= end)
        return [(category, float(total)) for category, total in self.session.execute(stmt).all()]
