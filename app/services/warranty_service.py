"""Warranty service: tracking, auto-expiry and claims."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select

from ..core.constants import AUDIT_WARRANTY_CLAIMED, AUDIT_WARRANTY_CREATED
from ..core.exceptions import BusinessRuleError, ValidationError
from ..models.enums import ProductType, WarrantyClaimStatus, WarrantyStatus
from ..models.product import Product
from ..models.product_unit import ProductUnit
from ..models.sale import Sale
from ..models.warranty import Warranty, WarrantyClaim
from ..repositories.warranty_repository import (
    WarrantyClaimRepository,
    WarrantyRepository,
)
from .audit_service import AuditService
from .base import ServiceBase
from .settings_service import SettingsService


@dataclass
class WarrantyData:
    product_id: int
    product_unit_id: int | None = None
    customer_id: int | None = None
    sale_id: int | None = None
    warranty_start: date | None = None
    duration_days: int = 0
    terms: str | None = None


class WarrantyService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = WarrantyRepository(self.session)
        self.claim_repo = WarrantyClaimRepository(self.session)
        self.settings = SettingsService(self.session)

    # ---- Creation ----
    def create(self, data: WarrantyData) -> Warranty:
        self.require_permission("WARRANTY_MANAGE")
        product = self.session.get(Product, data.product_id)
        if product is None:
            raise ValidationError(f"Product #{data.product_id} not found.")
        if data.duration_days < 0:
            raise ValidationError("Warranty duration cannot be negative.")
        start = data.warranty_start or date.today()
        duration = data.duration_days or (
            product.warranty_duration_days
            or self.settings.get_int("default_warranty_days")
        )
        end = start + timedelta(days=duration)
        warranty = Warranty(
            product_id=product.id,
            product_unit_id=data.product_unit_id,
            customer_id=data.customer_id,
            sale_id=data.sale_id,
            warranty_start=start,
            warranty_end=end,
            status=WarrantyStatus.ACTIVE,
            terms=data.terms,
        )
        self.repo.add(warranty)
        if data.product_unit_id:
            unit = self.session.get(ProductUnit, data.product_unit_id)
            if unit is not None:
                unit.warranty_start = start
                unit.warranty_end = end
        AuditService(self.session, self.current_user).log(
            AUDIT_WARRANTY_CREATED,
            "Warranty",
            warranty.id,
            f"Warranty created for product #{product.id}",
        )
        return warranty

    def register_from_sale(self, sale: Sale, product: Product, unit) -> Warranty | None:
        """Auto-register a warranty when a serialized unit is sold (phase 9).

        Duration comes from the product, falling back to the default setting.
        Returns None when no warranty applies (duration <= 0).
        """
        duration = product.warranty_duration_days or self.settings.get_int(
            "default_warranty_days"
        )
        if not duration or duration <= 0:
            return None
        start = sale.sale_date.date()
        end = start + timedelta(days=duration)
        warranty = Warranty(
            product_id=product.id,
            product_unit_id=unit.id,
            customer_id=sale.customer_id,
            sale_id=sale.id,
            warranty_start=start,
            warranty_end=end,
            status=WarrantyStatus.ACTIVE,
            terms=f"{duration} days warranty",
        )
        self.repo.add(warranty)
        unit.warranty_start = start
        unit.warranty_end = end
        return warranty

    # ---- Expiry ----
    def expire_overdue(self) -> int:
        """Mark ACTIVE warranties whose end date has passed as EXPIRED."""
        today = date.today()
        stmt = select(Warranty).where(
            Warranty.status == WarrantyStatus.ACTIVE.value,
            Warranty.warranty_end < today,
        )
        rows = list(self.session.scalars(stmt).all())
        for warranty in rows:
            warranty.status = WarrantyStatus.EXPIRED
        return len(rows)

    def expiring_within(self, days: int) -> list[Warranty]:
        self.require_permission("WARRANTY_VIEW")
        self.expire_overdue()
        return self.repo.expiring_within(days)

    def list(
        self,
        search: str = "",
        status: WarrantyStatus | None = None,
        expiring_within_days: int | None = None,
    ) -> list[Warranty]:
        self.require_permission("WARRANTY_VIEW")
        self.expire_overdue()
        return self.repo.list_filtered(
            search=search, status=status, expiring_within_days=expiring_within_days
        )

    def get(self, warranty_id: int) -> Warranty:
        self.require_permission("WARRANTY_VIEW")
        return self.repo.get_or_404(warranty_id)

    # ---- Claims ----
    def file_claim(self, warranty_id: int, notes: str = "") -> WarrantyClaim:
        self.require_permission("WARRANTY_MANAGE")
        warranty = self.repo.get_or_404(warranty_id)
        if warranty.status == WarrantyStatus.VOID.value:
            raise BusinessRuleError("This warranty is void.")
        if warranty.status == WarrantyStatus.CLAIMED.value:
            raise BusinessRuleError("A claim is already open for this warranty.")
        if warranty.status == WarrantyStatus.EXPIRED.value:
            raise BusinessRuleError("This warranty has expired.")
        warranty.status = WarrantyStatus.CLAIMED
        claim = WarrantyClaim(
            warranty_id=warranty.id,
            claim_date=datetime.now(),
            status=WarrantyClaimStatus.PENDING,
            notes=notes,
        )
        self.claim_repo.add(claim)
        AuditService(self.session, self.current_user).log(
            AUDIT_WARRANTY_CLAIMED,
            "Warranty",
            warranty.id,
            f"Claim filed for warranty #{warranty.id}",
        )
        return claim

    def resolve_claim(
        self, claim_id: int, approved: bool, resolution: str = ""
    ) -> WarrantyClaim:
        self.require_permission("WARRANTY_MANAGE")
        claim = self.claim_repo.get_or_404(claim_id)
        if claim.status == WarrantyClaimStatus.CLOSED.value:
            raise BusinessRuleError("This claim is already closed.")
        claim.status = (
            WarrantyClaimStatus.APPROVED if approved else WarrantyClaimStatus.REJECTED
        )
        claim.resolution = resolution
        return claim

    def close_claim(self, claim_id: int, resolution: str = "") -> WarrantyClaim:
        self.require_permission("WARRANTY_MANAGE")
        claim = self.claim_repo.get_or_404(claim_id)
        claim.status = WarrantyClaimStatus.CLOSED
        if resolution:
            claim.resolution = resolution
        return claim

    def list_claims(self, warranty_id: int) -> list[WarrantyClaim]:
        self.require_permission("WARRANTY_VIEW")
        return self.claim_repo.list_for_warranty(warranty_id)

    def is_warranty_expired_for_sale(self, sale: Sale) -> bool:
        """Return True if every warranty on this sale has expired.

        Only returns True when warranty records exist AND all of them are
        expired (or void).  Returns False when no warranty was ever created,
        so the refund deduction fee is not auto-applied.
        """
        from datetime import date as _date

        self.expire_overdue()
        today = _date.today()
        items = sale.items
        if not items:
            return False

        has_warranty = False
        for item in items:
            product = item.product
            if product is None:
                continue
            if product.product_type == ProductType.SERIALIZED and item.product_unit_id:
                w = self.session.scalar(
                    select(Warranty).where(
                        Warranty.product_unit_id == item.product_unit_id,
                    ).order_by(Warranty.warranty_end.desc())
                )
                if w is None:
                    continue
                has_warranty = True
                if w.status == WarrantyStatus.ACTIVE and w.warranty_end >= today:
                    return False
            else:
                w = self.session.scalar(
                    select(Warranty).where(
                        Warranty.sale_id == sale.id,
                        Warranty.product_id == product.id,
                    ).order_by(Warranty.warranty_end.desc())
                )
                if w is None:
                    continue
                has_warranty = True
                if w.status == WarrantyStatus.ACTIVE and w.warranty_end >= today:
                    return False

        return has_warranty
