"""Return repository: numbering, listing and per-item returned quantities."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, or_, select

from ..models.customer import Customer
from ..models.returns import Return, ReturnItem
from .base import BaseRepository


class ReturnRepository(BaseRepository[Return]):
    model = Return

    def next_sequence(self) -> int:
        current = self.session.scalar(select(func.max(Return.id)))
        return (current or 0) + 1

    def returned_quantities(self, sale_id: int) -> dict[int, int]:
        """sale_item_id -> total quantity already returned for that item."""
        rows = self.session.execute(
            select(ReturnItem.sale_item_id, func.sum(ReturnItem.quantity))
            .join(Return, ReturnItem.return_id == Return.id)
            .where(Return.sale_id == sale_id)
            .group_by(ReturnItem.sale_item_id)
        ).all()
        return {int(row[0]): int(row[1] or 0) for row in rows}

    def list_filtered(
        self,
        search: str = "",
        customer_id: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
    ) -> list[Return]:
        stmt = select(Return).outerjoin(Customer).order_by(
            Return.return_date.desc(), Return.id.desc()
        )
        if search.strip():
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    Return.return_number.ilike(term),
                    Customer.name.ilike(term),
                    Customer.phone.ilike(term),
                )
            )
        if customer_id:
            stmt = stmt.where(Return.customer_id == customer_id)
        if start:
            stmt = stmt.where(Return.return_date >= start)
        if end:
            stmt = stmt.where(Return.return_date <= end)
        return list(self.session.scalars(stmt.limit(limit)).all())
