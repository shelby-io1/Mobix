"""Purchase service: atomic purchase transactions with stock-in and IMEI entry."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import select

from ..core.constants import AUDIT_PURCHASE_CREATED
from ..core.exceptions import (
    BalanceExceededError,
    BusinessRuleError,
    ValidationError,
)
from ..models.enums import MovementType, PaymentMethod, ProductType, PurchaseStatus
from ..models.inventory import InventoryMovement
from ..models.product import Product
from ..models.product_unit import ProductUnit
from ..models.purchase import Purchase
from ..models.purchase_item import PurchaseItem, PurchasePayment
from ..repositories.purchase_repository import (
    PurchaseItemRepository,
    PurchasePaymentRepository,
    PurchaseRepository,
)
from .audit_service import AuditService
from .base import ServiceBase
from .cash_register_service import CashRegisterService
from .inventory_service import InventoryService
from .settings_service import SettingsService
from .unit_service import ProductUnitService, UnitData


@dataclass
class PurchaseItemData:
    product_id: int
    quantity: int
    cost_price: float
    warranty_days: int | None = None
    units: list[UnitData] = field(default_factory=list)


@dataclass
class PurchasePaymentData:
    amount: float
    method: PaymentMethod = PaymentMethod.CASH
    reference: str | None = None
    notes: str | None = None


@dataclass
class PurchaseData:
    supplier_id: int | None
    items: list[PurchaseItemData]
    payments: list[PurchasePaymentData] = field(default_factory=list)
    purchase_date: datetime | None = None
    discount: float = 0.0
    notes: str | None = None


class PurchaseService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = PurchaseRepository(self.session)
        self.item_repo = PurchaseItemRepository(self.session)
        self.payment_repo = PurchasePaymentRepository(self.session)
        self.inventory = InventoryService(self.session, self.current_user)
        self.units = ProductUnitService(self.session, self.current_user)
        self.settings = SettingsService(self.session)

    def _validate(self, data: PurchaseData) -> None:
        if not data.items:
            raise ValidationError("A purchase needs at least one item.")
        if data.discount < 0:
            raise ValidationError("Discount cannot be negative.")
        seen: set[int] = set()
        for item in data.items:
            if item.quantity <= 0:
                raise ValidationError("Item quantity must be greater than zero.")
            if item.cost_price < 0:
                raise ValidationError("Item cost cannot be negative.")
            if item.product_id in seen:
                raise ValidationError("Each product can appear once per purchase.")
            seen.add(item.product_id)
            product = self.session.get(Product, item.product_id)
            if product is None:
                raise ValidationError(f"Product #{item.product_id} not found.")
            if (
                product.product_type == ProductType.SERIALIZED
                and len(item.units) != item.quantity
            ):
                raise ValidationError(
                    f"'{product.name}' needs exactly {item.quantity} IMEI entry/entries "
                    f"(got {len(item.units)})."
                )

    def create_purchase(self, data: PurchaseData) -> Purchase:
        """Create a purchase atomically: items + stock-in + payments.

        Runs inside a SAVEPOINT so a failure rolls back only this purchase
        (stock is never partially applied) while preserving other uncommitted
        work on the shared session.
        """
        self.require_permission("PURCHASES_CREATE")
        self._validate(data)
        with self.session.begin_nested():
            purchase = self._build(data)
            self.session.flush()
            self._apply_items(purchase, data.items)
            self._apply_payments(purchase, data.payments)
            AuditService(self.session, self.current_user).log(
                AUDIT_PURCHASE_CREATED,
                "Purchase",
                purchase.id,
                f"Purchase {purchase.purchase_number} created",
            )
            self.session.flush()
        return purchase

    def _build(self, data: PurchaseData) -> Purchase:
        subtotal = round(sum(i.quantity * i.cost_price for i in data.items), 2)
        taxable = subtotal - data.discount
        tax = (
            round(taxable * self.settings.get_float("tax_rate") / 100, 2)
            if self.settings.get_bool("tax_enabled")
            else 0.0
        )
        total = round(subtotal - data.discount + tax, 2)
        paid = round(sum(p.amount for p in data.payments), 2)
        if paid > total + 0.005:
            raise ValidationError(
                f"Payments ({paid:.2f}) exceed purchase total ({total:.2f})."
            )
        balance = round(total - paid, 2)

        prefix = self.settings.get("purchase_prefix") or "PO"
        purchase = Purchase(
            purchase_number=f"{prefix}-{self.repo.next_sequence():06d}",
            supplier_id=data.supplier_id,
            purchase_date=data.purchase_date or datetime.now(),
            status=PurchaseStatus.COMPLETED,
            subtotal=subtotal,
            discount=data.discount,
            tax=tax,
            total=total,
            paid=paid,
            balance=balance,
            notes=data.notes,
            created_by=self.current_user.id if self.current_user else None,
        )
        self.repo.add(purchase)
        return purchase

    def _apply_items(self, purchase: Purchase, items: list[PurchaseItemData]) -> None:
        reference = f"PUR-{purchase.id}"
        for item in items:
            product = self.session.get(Product, item.product_id)
            purchase_item = PurchaseItem(
                purchase_id=purchase.id,
                product_id=item.product_id,
                quantity=item.quantity,
                cost_price=item.cost_price,
                line_total=round(item.quantity * item.cost_price, 2),
                warranty_days=item.warranty_days,
            )
            self.item_repo.add(purchase_item)

            if product.product_type == ProductType.SERIALIZED:
                units = self._units_for(item, product)
                self.units.register_units(
                    product,
                    units,
                    purchase_id=purchase.id,
                    purchase_item_id=purchase_item.id,
                    reason=f"Purchase {purchase.purchase_number}",
                    require_permission=False,
                )
            else:
                self.inventory._apply_movement(
                    product,
                    item.quantity,
                    MovementType.PURCHASE,
                    reference=reference,
                    reason=f"Purchase {purchase.purchase_number}",
                    user_id=self.current_user.id if self.current_user else None,
                )

    def _units_for(self, item: PurchaseItemData, product: Product) -> list[UnitData]:
        warranty_days = (
            item.warranty_days
            or self.settings.get_int("default_warranty_days")
            or (product.warranty_duration_days if product.warranty_enabled else None)
        )
        today = date.today()
        end = today + timedelta(days=warranty_days) if warranty_days else None
        result: list[UnitData] = []
        for unit in item.units:
            result.append(
                UnitData(
                    imei1=unit.imei1,
                    imei2=unit.imei2,
                    serial_number=unit.serial_number,
                    purchase_price=item.cost_price,
                    selling_price=unit.selling_price,
                    warranty_start=today if end else None,
                    warranty_end=end,
                )
            )
        return result

    def _apply_payments(
        self, purchase: Purchase, payments: list[PurchasePaymentData]
    ) -> None:
        register = CashRegisterService(self.session, self.current_user)
        for payment in payments:
            if payment.amount <= 0:
                raise ValidationError("Payment amounts must be positive.")
            self.payment_repo.add(
                PurchasePayment(
                    purchase_id=purchase.id,
                    supplier_id=purchase.supplier_id,
                    amount=payment.amount,
                    method=payment.method,
                    payment_date=datetime.now(),
                    reference=payment.reference,
                    notes=payment.notes,
                    created_by=self.current_user.id if self.current_user else None,
                )
            )
            if payment.method == PaymentMethod.CASH:
                register.record_supplier_payment(
                    amount=payment.amount,
                    reference=purchase.purchase_number,
                    description=f"Purchase {purchase.purchase_number}",
                )
        purchase.paid = round(sum(p.amount for p in payments), 2)
        purchase.balance = round(purchase.total - purchase.paid, 2)

    # ---- Read side ----
    def get_purchase(self, purchase_id: int) -> Purchase:
        self.require_permission("PURCHASES_VIEW")
        return self.repo.get_or_404(purchase_id)

    def list_purchases(
        self,
        search: str = "",
        supplier_id: int | None = None,
        status: PurchaseStatus | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
    ) -> list[Purchase]:
        self.require_permission("PURCHASES_VIEW")
        return self.repo.list_filtered(
            search, supplier_id, status, start, end, limit
        )

    # ---- Payments ----
    def record_payment(
        self,
        purchase_id: int,
        amount: float,
        method: PaymentMethod = PaymentMethod.CASH,
        reference: str | None = None,
        notes: str | None = None,
    ) -> Purchase:
        self.require_permission("PURCHASES_CREATE")
        purchase = self.repo.get_or_404(purchase_id)
        if purchase.status == PurchaseStatus.VOIDED:
            raise BusinessRuleError("Cannot pay a voided purchase.")
        if amount <= 0:
            raise ValidationError("Payment amount must be positive.")
        if amount > purchase.balance + 0.005:
            raise BalanceExceededError(
                f"Payment ({amount:.2f}) exceeds outstanding balance "
                f"({purchase.balance:.2f})."
            )
        self.payment_repo.add(
            PurchasePayment(
                purchase_id=purchase.id,
                supplier_id=purchase.supplier_id,
                amount=amount,
                method=method,
                payment_date=datetime.now(),
                reference=reference,
                notes=notes,
                created_by=self.current_user.id if self.current_user else None,
            )
        )
        if method == PaymentMethod.CASH:
            CashRegisterService(self.session, self.current_user).record_supplier_payment(
                amount=amount,
                reference=reference or purchase.purchase_number,
                description=f"Payment on purchase {purchase.purchase_number}",
            )
        purchase.paid = round(purchase.paid + amount, 2)
        purchase.balance = round(purchase.balance - amount, 2)
        self.session.flush()
        return purchase

    # ---- Voiding ----
    def void_purchase(self, purchase_id: int, reason: str = "") -> Purchase:
        """Void a purchase and reverse its stock movement atomically."""
        self.require_permission("PURCHASES_CREATE")
        purchase = self.repo.get_or_404(purchase_id)
        if purchase.status == PurchaseStatus.VOIDED:
            raise BusinessRuleError("Purchase is already voided.")
        with self.session.begin_nested():
            for item in purchase.items:
                product = self.session.get(Product, item.product_id)
                if product is None:
                    continue
                if product.product_type == ProductType.SERIALIZED:
                    units = [
                        u for u in purchase.units if u.purchase_item_id == item.id
                    ]
                    for unit in units:
                        self.session.delete(unit)
                    self.session.add(
                        InventoryMovement(
                            product_id=product.id,
                            movement_type=MovementType.ADJUSTMENT,
                            quantity=-item.quantity,
                            reference=f"VOID-{purchase.purchase_number}",
                            reason=reason or "Purchase voided",
                            user_id=self.current_user.id if self.current_user else None,
                        )
                    )
                else:
                    self.inventory._apply_movement(
                        product,
                        -item.quantity,
                        MovementType.ADJUSTMENT,
                        reference=f"VOID-{purchase.purchase_number}",
                        reason=reason or "Purchase voided",
                        user_id=self.current_user.id if self.current_user else None,
                    )
            purchase.status = PurchaseStatus.VOIDED
            self.session.flush()
        return purchase
