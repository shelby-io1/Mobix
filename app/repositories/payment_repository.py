"""Payment repository: sale and customer payments."""

from __future__ import annotations

from sqlalchemy import select

from ..models.payment import Payment
from .base import BaseRepository


class PaymentRepository(BaseRepository[Payment]):
    model = Payment

    def for_customer(self, customer_id: int, limit: int = 200) -> list[Payment]:
        stmt = (
            select(Payment)
            .where(Payment.customer_id == customer_id)
            .order_by(Payment.payment_date.desc(), Payment.id.desc())
            .limit(limit)
        )
        return list(self.session.scalars(stmt).all())

    def for_sale(self, sale_id: int) -> list[Payment]:
        stmt = (
            select(Payment)
            .where(Payment.sale_id == sale_id)
            .order_by(Payment.payment_date.asc(), Payment.id.asc())
        )
        return list(self.session.scalars(stmt).all())
