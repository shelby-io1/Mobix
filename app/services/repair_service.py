"""Repair service: tickets, parts consumption and profit.

Repair profit = customer charge - parts cost - other repair costs.
Parts consume inventory at the moment they are used (REPAIR_USAGE) and are
returned to stock if the ticket is cancelled (REPAIR_RETURN).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import select

from ..core.constants import (
    AUDIT_REPAIR_COMPLETED,
    AUDIT_REPAIR_CREATED,
    AUDIT_REPAIR_STATUS_CHANGED,
)
from ..core.exceptions import BusinessRuleError, InsufficientStockError, ValidationError
from ..models.enums import MovementType, ProductType, RepairStatus
from ..models.product import Product
from ..models.repair import Repair, RepairPart
from ..repositories.repair_repository import RepairRepository
from .audit_service import AuditService
from .base import ServiceBase
from .inventory_service import InventoryService

# Allowed forward transitions for the repair workflow.
TRANSITIONS: dict[RepairStatus, set[RepairStatus]] = {
    RepairStatus.RECEIVED: {
        RepairStatus.DIAGNOSING,
        RepairStatus.WAITING_FOR_PART,
        RepairStatus.READY,
        RepairStatus.CANCELLED,
    },
    RepairStatus.DIAGNOSING: {
        RepairStatus.WAITING_FOR_PART,
        RepairStatus.IN_REPAIR,
        RepairStatus.READY,
        RepairStatus.CANCELLED,
    },
    RepairStatus.WAITING_FOR_PART: {
        RepairStatus.IN_REPAIR,
        RepairStatus.CANCELLED,
    },
    RepairStatus.IN_REPAIR: {RepairStatus.READY, RepairStatus.CANCELLED},
    RepairStatus.READY: {RepairStatus.DELIVERED},
    RepairStatus.DELIVERED: set(),
    RepairStatus.CANCELLED: set(),
}

TERMINAL = {RepairStatus.DELIVERED, RepairStatus.CANCELLED}


@dataclass
class RepairData:
    customer_id: int | None = None
    device_name: str = ""
    imei: str | None = None
    problem_description: str | None = None
    diagnosis: str | None = None
    technician_id: int | None = None
    estimated_cost: float = 0.0
    expected_date: date | None = None
    notes: str | None = None


@dataclass
class RepairPartData:
    product_id: int
    quantity: int = 1
    cost_price: float = 0.0


class RepairService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = RepairRepository(self.session)
        self.inventory = InventoryService(self.session, self.current_user)

    # ---- Creation ----
    def create(self, data: RepairData) -> Repair:
        self.require_permission("REPAIRS_MANAGE")
        device = data.device_name.strip()
        if not device:
            raise ValidationError("Device name is required.")
        if data.estimated_cost < 0:
            raise ValidationError("Estimated cost cannot be negative.")
        prefix = self.settings_repair_prefix()
        repair = Repair(
            ticket_number=f"{prefix}-{self.repo.next_sequence():06d}",
            customer_id=data.customer_id,
            device_name=device,
            imei=data.imei,
            problem_description=data.problem_description,
            diagnosis=data.diagnosis,
            technician_id=data.technician_id,
            estimated_cost=round(data.estimated_cost, 2),
            final_cost=0,
            parts_cost=0,
            customer_charge=0,
            other_costs=0,
            profit=0,
            status=RepairStatus.RECEIVED,
            received_date=datetime.now(),
            expected_date=data.expected_date,
            notes=data.notes,
            created_by=self.current_user.id if self.current_user else None,
        )
        self.repo.add(repair)
        AuditService(self.session, self.current_user).log(
            AUDIT_REPAIR_CREATED,
            "Repair",
            repair.id,
            f"Repair {repair.ticket_number} created for {device}",
        )
        return repair

    def settings_repair_prefix(self) -> str:
        from .settings_service import SettingsService

        return SettingsService(self.session).get("repair_prefix") or "REP"

    # ---- Read side ----
    def get(self, repair_id: int) -> Repair:
        self.require_permission("REPAIRS_VIEW")
        return self.repo.get_or_404(repair_id)

    def list(
        self,
        search: str = "",
        status: RepairStatus | None = None,
        technician_id: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[Repair]:
        self.require_permission("REPAIRS_VIEW")
        return self.repo.list_filtered(
            search, status, technician_id, start, end
        )

    def technicians(self):
        self.require_permission("REPAIRS_VIEW")
        return self.repo.list_technicians()

    def profit(self, repair: Repair) -> float:
        return round(float(repair.customer_charge or 0) - float(repair.parts_cost or 0)
                     - float(repair.other_costs or 0), 2)

    # ---- Ticket updates ----
    def update_details(
        self,
        repair_id: int,
        diagnosis: str | None = None,
        notes: str | None = None,
        technician_id: int | None = None,
        expected_date: date | None = None,
        customer_charge: float | None = None,
        other_costs: float | None = None,
    ) -> Repair:
        self.require_permission("REPAIRS_MANAGE")
        repair = self.repo.get_or_404(repair_id)
        if repair.status in TERMINAL:
            raise BusinessRuleError(
                "Delivered or cancelled tickets cannot be edited."
            )
        if diagnosis is not None:
            repair.diagnosis = diagnosis
        if notes is not None:
            repair.notes = notes
        if technician_id is not None:
            repair.technician_id = technician_id
        if expected_date is not None:
            repair.expected_date = expected_date
        if customer_charge is not None:
            if customer_charge < 0:
                raise ValidationError("Customer charge cannot be negative.")
            repair.customer_charge = round(customer_charge, 2)
        if other_costs is not None:
            if other_costs < 0:
                raise ValidationError("Other repair costs cannot be negative.")
            repair.other_costs = round(other_costs, 2)
        return repair

    def change_status(self, repair_id: int, new_status: RepairStatus) -> Repair:
        self.require_permission("REPAIRS_MANAGE")
        repair = self.repo.get_or_404(repair_id)
        current = RepairStatus(repair.status)
        if new_status not in TRANSITIONS.get(current, set()):
            raise BusinessRuleError(
                f"Cannot move repair from {current.value} to {new_status.value}."
            )
        with self.session.begin_nested():
            repair.status = new_status.value
            if new_status == RepairStatus.READY:
                repair.completed_date = datetime.now()
            elif new_status == RepairStatus.DELIVERED:
                repair.completed_date = repair.completed_date or datetime.now()
                repair.delivered_date = datetime.now()
                repair.final_cost = round(float(repair.customer_charge or 0), 2)
                repair.profit = self.profit(repair)
                AuditService(self.session, self.current_user).log(
                    AUDIT_REPAIR_COMPLETED,
                    "Repair",
                    repair.id,
                    f"Repair {repair.ticket_number} delivered, "
                    f"profit {repair.profit:.2f}",
                )
            elif new_status == RepairStatus.CANCELLED:
                self._return_all_parts(repair)
                repair.parts_cost = 0
                repair.profit = 0
            AuditService(self.session, self.current_user).log(
                AUDIT_REPAIR_STATUS_CHANGED,
                "Repair",
                repair.id,
                f"Repair {repair.ticket_number}: "
                f"{current.value} -> {new_status.value}",
            )
        return repair

    # ---- Parts ----
    def consume_part(
        self,
        repair_id: int,
        product_id: int,
        quantity: int,
        cost_price: float,
    ) -> RepairPart:
        """Consume stock for a part and record it on the ticket."""
        self.require_permission("REPAIRS_MANAGE")
        repair = self.repo.get_or_404(repair_id)
        if repair.status in TERMINAL:
            raise BusinessRuleError(
                "Parts cannot be added to a delivered or cancelled ticket."
            )
        if quantity <= 0:
            raise ValidationError("Part quantity must be greater than zero.")
        product = self.session.get(Product, product_id)
        if product is None:
            raise ValidationError(f"Product #{product_id} not found.")
        if product.product_type == ProductType.SERIALIZED:
            raise ValidationError(
                "Repair parts must be non-serialized products. "
                "Use IMEI management for serialized replacements."
            )
        stock = self.inventory.stock_for_product(product)
        if quantity > stock:
            raise InsufficientStockError(
                f"Insufficient stock for '{product.name}' "
                f"(available: {stock})."
            )
        with self.session.begin_nested():
            self.inventory._apply_movement(
                product,
                -quantity,
                MovementType.REPAIR_USAGE,
                reference=repair.ticket_number,
                reason=f"Parts used in {repair.ticket_number}",
                user_id=self.current_user.id if self.current_user else None,
            )
            part = RepairPart(
                repair_id=repair.id,
                product_id=product.id,
                quantity=quantity,
                cost_price=round(cost_price, 2),
                line_total=round(quantity * cost_price, 2),
            )
            self.session.add(part)
            self.session.flush()
            repair.parts_cost = round(float(repair.parts_cost or 0) + part.line_total, 2)
            repair.profit = self.profit(repair)
        return part

    def remove_part(self, repair_id: int, part_id: int) -> None:
        """Return an unused part to stock and drop it from the ticket."""
        self.require_permission("REPAIRS_MANAGE")
        repair = self.repo.get_or_404(repair_id)
        if repair.status in TERMINAL:
            raise BusinessRuleError(
                "Parts cannot be removed from a delivered or cancelled ticket."
            )
        part = self.session.get(RepairPart, part_id)
        if part is None or part.repair_id != repair.id:
            raise ValidationError("Part not found on this ticket.")
        product = self.session.get(Product, part.product_id)
        with self.session.begin_nested():
            if product is not None:
                self.inventory._apply_movement(
                    product,
                    part.quantity,
                    MovementType.REPAIR_RETURN,
                    reference=repair.ticket_number,
                    reason=f"Part returned from {repair.ticket_number}",
                    user_id=self.current_user.id if self.current_user else None,
                )
            repair.parts_cost = round(
                float(repair.parts_cost or 0) - float(part.line_total or 0), 2
            )
            repair.profit = self.profit(repair)
            self.session.delete(part)
        return None

    def _return_all_parts(self, repair: Repair) -> None:
        for part in list(repair.parts):
            product = self.session.get(Product, part.product_id)
            if product is not None:
                self.inventory._apply_movement(
                    product,
                    part.quantity,
                    MovementType.REPAIR_RETURN,
                    reference=repair.ticket_number,
                    reason=f"Cancelled {repair.ticket_number}",
                    user_id=self.current_user.id if self.current_user else None,
                )
            self.session.delete(part)

    # ---- Summary ----
    def summary(self) -> dict:
        self.require_permission("REPAIRS_VIEW")
        rows = list(self.session.scalars(select(Repair)).all())
        by_status: dict[str, int] = {}
        revenue = 0.0
        parts = 0.0
        profit = 0.0
        for repair in rows:
            status = RepairStatus(repair.status).value
            by_status[status] = by_status.get(status, 0) + 1
            if RepairStatus(repair.status) == RepairStatus.DELIVERED:
                revenue += float(repair.customer_charge or 0)
                parts += float(repair.parts_cost or 0)
                profit += self.profit(repair)
        return {
            "total": len(rows),
            "pending": sum(
                count
                for status, count in by_status.items()
                if RepairStatus(status) not in TERMINAL
            ),
            "by_status": by_status,
            "revenue": round(revenue, 2),
            "parts_cost": round(parts, 2),
            "profit": round(profit, 2),
        }
