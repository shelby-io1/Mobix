"""Repair repository: ticket numbering and filtered listing."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, or_, select

from ..models.customer import Customer
from ..models.enums import RepairStatus
from ..models.repair import Repair
from ..models.user import User
from .base import BaseRepository


class RepairRepository(BaseRepository[Repair]):
    model = Repair

    def next_sequence(self) -> int:
        current = self.session.scalar(select(func.max(Repair.id)))
        return (current or 0) + 1

    def list_filtered(
        self,
        search: str = "",
        status: RepairStatus | None = None,
        technician_id: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
    ) -> list[Repair]:
        stmt = (
            select(Repair)
            .outerjoin(Customer, Repair.customer_id == Customer.id)
            .order_by(Repair.received_date.desc(), Repair.id.desc())
        )
        if search.strip():
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    Repair.ticket_number.ilike(term),
                    Repair.device_name.ilike(term),
                    Repair.imei.ilike(term),
                    Customer.name.ilike(term),
                    Customer.phone.ilike(term),
                )
            )
        if status is not None:
            stmt = stmt.where(Repair.status == status.value)
        if technician_id:
            stmt = stmt.where(Repair.technician_id == technician_id)
        if start:
            stmt = stmt.where(Repair.received_date >= start)
        if end:
            stmt = stmt.where(Repair.received_date <= end)
        return list(self.session.scalars(stmt.limit(limit)).all())

    def list_technicians(self) -> list[User]:
        """Active users whose role name is Technician (fallback: all active)."""
        stmt = (
            select(User)
            .outerjoin(User.role)
            .where(User.active.is_(True))
            .order_by(User.full_name)
        )
        users = list(self.session.scalars(stmt).all())
        technicians = [
            u for u in users if u.role is not None and u.role.name.lower() == "technician"
        ]
        return technicians or users
