"""Sale service: atomic POS transactions with stock/IMEI, payments and voids.

A sale runs inside a SAVEPOINT: any failure (insufficient stock, sold-out
IMEI, credit-limit breach...) rolls back the whole sale, leaving stock and
units untouched while preserving other uncommitted work on the session.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select

from ..core.constants import AUDIT_SALE_CREATED, AUDIT_SALE_VOIDED
from ..core.exceptions import (
    BalanceExceededError,
    BusinessRuleError,
    InsufficientStockError,
    ValidationError,
)
from ..models.enums import (
    MovementType,
    PaymentMethod,
    ProductType,
    SaleStatus,
    UnitStatus,
)
from ..models.product import Product
from ..models.product_unit import ProductUnit
from ..models.sale import Sale
from ..models.sale_item import SaleItem
from ..models.payment import Payment
from ..repositories.sale_repository import SaleRepository
from .audit_service import AuditService
from .base import ServiceBase
from .cash_register_service import CashRegisterService
from .customer_service import CustomerService
from .inventory_service import InventoryService
from .settings_service import SettingsService
from .warranty_service import WarrantyService


@dataclass
class CartItemData:
    product_id: int
    quantity: int = 1
    unit_ids: list[int] = field(default_factory=list)
    selling_price: float | None = None
    discount: float = 0.0


@dataclass
class SalePaymentData:
    amount: float
    method: PaymentMethod = PaymentMethod.CASH
    reference: str | None = None
    notes: str | None = None


@dataclass
class SaleData:
    items: list[CartItemData]
    payments: list[SalePaymentData] = field(default_factory=list)
    customer_id: int | None = None
    discount: float = 0.0
    sale_date: datetime | None = None
    notes: str | None = None
    change: float = 0.0


class SaleService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = SaleRepository(self.session)
        self.inventory = InventoryService(self.session, self.current_user)
        self.settings = SettingsService(self.session)
        self.customers = CustomerService(self.session, self.current_user)

    # ---- Creation ----
    def create_sale(self, data: SaleData) -> Sale:
        self.require_permission("SALES_CREATE")
        self._validate(data)
        with self.session.begin_nested():
            sale = self._build_sale(data)
            self._apply_items(sale, data.items)
            self._apply_payments(sale, data.payments)
            AuditService(self.session, self.current_user).log(
                AUDIT_SALE_CREATED,
                "Sale",
                sale.id,
                f"Sale {sale.invoice_number} created",
            )
            self.session.flush()
        return sale

    def _validate(self, data: SaleData) -> None:
        if not data.items:
            raise ValidationError("A sale needs at least one item.")
        if data.discount < 0:
            raise ValidationError("Discount cannot be negative.")

        subtotal = 0.0
        for item in data.items:
            if item.quantity <= 0:
                raise ValidationError("Item quantity must be greater than zero.")
            if item.discount < 0:
                raise ValidationError("Line discount cannot be negative.")
            product = self.session.get(Product, item.product_id)
            if product is None:
                raise ValidationError(f"Product #{item.product_id} not found.")
            if not product.active:
                raise ValidationError(f"'{product.name}' is inactive.")
            price = item.selling_price if item.selling_price is not None else float(product.selling_price or 0)
            if price <= 0:
                raise ValidationError(f"'{product.name}' has no selling price.")
            line_total = item.quantity * price
            if item.discount > line_total:
                raise ValidationError(
                    f"Discount on '{product.name}' exceeds its line total."
                )
            subtotal += line_total - item.discount

            if product.product_type == ProductType.SERIALIZED:
                if len(item.unit_ids) != item.quantity:
                    raise ValidationError(
                        f"'{product.name}' needs {item.quantity} serialized unit(s)."
                    )
                if len(set(item.unit_ids)) != len(item.unit_ids):
                    raise ValidationError(
                        f"Duplicate serialized unit selected for '{product.name}'."
                    )
                available = {
                    u.id
                    for u in self.inventory.unit_repo.available_for_product(product.id)
                }
                for unit_id in item.unit_ids:
                    if unit_id not in available:
                        raise ValidationError(
                            f"Unit #{unit_id} is no longer available for '{product.name}'."
                        )
            else:
                stock = self.inventory.stock_for_product(product)
                if item.quantity > stock and not self.settings.get_bool("allow_negative_stock"):
                    raise InsufficientStockError(
                        f"Insufficient stock for '{product.name}' "
                        f"(available: {stock})."
                    )
        if data.discount >= subtotal and data.items:
            raise ValidationError("Discount cannot exceed the subtotal.")

    def _build_sale(self, data: SaleData) -> Sale:
        lines: list[tuple[float, float]] = []
        for item in data.items:
            product = self.session.get(Product, item.product_id)
            price = item.selling_price if item.selling_price is not None else float(product.selling_price or 0)
            lines.append((item.quantity * price - item.discount, item.discount))
        subtotal = round(sum(total for total, _discount in lines), 2)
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
                f"Payments ({paid:.2f}) exceed sale total ({total:.2f})."
            )
        balance = round(total - paid, 2)

        if balance > 0 and data.customer_id is None:
            raise ValidationError(
                "Select a customer for a credit sale (unpaid balance)."
            )
        if balance > 0 and data.customer_id is not None:
            customer = self.customers.get(data.customer_id)
            if customer.credit_limit > 0:
                existing = self.customers.outstanding(customer.id)
                if existing + balance > customer.credit_limit:
                    raise BalanceExceededError(
                        f"Customer credit limit exceeded "
                        f"(limit {customer.credit_limit:.2f}, outstanding {existing:.2f})."
                    )

        prefix = self.settings.get("invoice_prefix") or "INV"
        sale = Sale(
            invoice_number=f"{prefix}-{self.repo.next_sequence():06d}",
            customer_id=data.customer_id,
            user_id=self.current_user.id if self.current_user else None,
            sale_date=data.sale_date or datetime.now(),
            status=SaleStatus.COMPLETED,
            subtotal=subtotal,
            discount=data.discount,
            tax=tax,
            total=total,
            paid=paid,
            change=round(float(data.change or 0), 2),
            balance=balance,
            notes=data.notes,
        )
        self.repo.add(sale)
        return sale

    def _apply_items(self, sale: Sale, items: list[CartItemData]) -> None:
        for item in items:
            product = self.session.get(Product, item.product_id)
            price = item.selling_price if item.selling_price is not None else float(product.selling_price or 0)
            line_total = round(item.quantity * price - item.discount, 2)

            if product.product_type == ProductType.SERIALIZED:
                self._sell_units(product, item.unit_ids, sale, price)
                total_disc = round(float(item.discount or 0), 2)
                remaining_disc = total_disc
                count = len(item.unit_ids)
                for idx, uid in enumerate(item.unit_ids):
                    unit = self.session.get(ProductUnit, uid)
                    if unit is not None:
                        WarrantyService(self.session, self.current_user).register_from_sale(
                            sale, product, unit
                        )
                    if idx == count - 1:
                        unit_disc = round(remaining_disc, 2)
                    else:
                        unit_disc = round(total_disc / count, 2)
                        remaining_disc = round(remaining_disc - unit_disc, 2)
                    self.session.add(
                        SaleItem(
                            sale_id=sale.id,
                            product_id=item.product_id,
                            product_unit_id=uid,
                            quantity=1,
                            cost_price=float(product.cost_price or 0),
                            selling_price=price,
                            discount=unit_disc,
                            tax=0,
                            line_total=round(price - unit_disc, 2),
                        )
                    )
                self.session.flush()
            else:
                self.inventory._apply_movement(
                    product,
                    -item.quantity,
                    MovementType.SALE,
                    reference=sale.invoice_number,
                    reason=f"Sale {sale.invoice_number}",
                    user_id=self.current_user.id if self.current_user else None,
                )

                self.session.add(
                    SaleItem(
                        sale_id=sale.id,
                        product_id=item.product_id,
                        product_unit_id=None,
                        quantity=item.quantity,
                        cost_price=float(product.cost_price or 0),
                        selling_price=price,
                        discount=item.discount,
                        tax=0,
                        line_total=line_total,
                    )
                )
                self.session.flush()

    def _sell_units(self, product: Product, unit_ids: list[int], sale: Sale, price: float) -> None:
        for unit_id in unit_ids:
            unit = self.session.get(ProductUnit, unit_id)
            if unit is None or unit.product_id != product.id or unit.status != UnitStatus.IN_STOCK:
                raise ValidationError(f"Unit #{unit_id} is not available.")
            unit.status = UnitStatus.SOLD
            unit.sale_id = sale.id
            unit.selling_price = price
        self.session.add(
            self.inventory.movement(
                product,
                -len(unit_ids),
                MovementType.SALE,
                reference=sale.invoice_number,
                reason=f"Sale {sale.invoice_number}",
                user_id=self.current_user.id if self.current_user else None,
            )
        )

    def _apply_payments(self, sale: Sale, payments: list[SalePaymentData]) -> None:
        register = CashRegisterService(self.session, self.current_user)
        for payment in payments:
            if payment.amount <= 0:
                raise ValidationError("Payment amounts must be positive.")
            self.session.add(
                Payment(
                    sale_id=sale.id,
                    customer_id=sale.customer_id,
                    amount=payment.amount,
                    method=payment.method,
                    payment_date=datetime.now(),
                    reference=payment.reference,
                    notes=payment.notes,
                    created_by=self.current_user.id if self.current_user else None,
                )
            )
            if payment.method == PaymentMethod.CASH:
                register.record_cash_sale(
                    amount=payment.amount,
                    reference=sale.invoice_number,
                    description=f"Sale {sale.invoice_number}",
                )
        sale.paid = round(sum(p.amount for p in payments), 2)
        sale.balance = round(sale.total - sale.paid, 2)
        self.session.flush()

    # ---- Read side ----
    def get_sale(self, sale_id: int) -> Sale:
        self.require_permission("SALES_VIEW")
        return self.repo.get_or_404(sale_id)

    def by_invoice(self, invoice_number: str) -> Sale | None:
        self.require_permission("SALES_VIEW")
        return self.repo.by_invoice(invoice_number)

    def list_sales(
        self,
        search: str = "",
        customer_id: int | None = None,
        status: SaleStatus | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
    ) -> list[Sale]:
        self.require_permission("SALES_VIEW")
        return self.repo.list_filtered(
            search, customer_id, status, start, end, limit
        )

    # ---- Voiding ----
    def void_sale(self, sale_id: int, reason: str = "") -> Sale:
        """Void a sale and reverse its stock. Blocked once any return exists."""
        self.require_permission("SALES_VOID")
        sale = self.repo.get_or_404(sale_id)
        if sale.status == SaleStatus.VOIDED:
            raise BusinessRuleError("Sale is already voided.")
        if sale.returns:
            raise BusinessRuleError(
                "This sale has returns and cannot be voided."
            )
        with self.session.begin_nested():
            for item in sale.items:
                product = self.session.get(Product, item.product_id)
                if product is None:
                    continue
                if product.product_type == ProductType.SERIALIZED:
                    units = [u for u in sale.units if u.product_id == product.id]
                    for unit in units:
                        unit.status = UnitStatus.IN_STOCK
                        unit.sale_id = None
                    self.session.add(
                        self.inventory.movement(
                            product,
                            item.quantity,
                            MovementType.ADJUSTMENT,
                            reference=f"VOID-{sale.invoice_number}",
                            reason=reason or "Sale voided",
                            user_id=self.current_user.id if self.current_user else None,
                        )
                    )
                else:
                    self.inventory._apply_movement(
                        product,
                        item.quantity,
                        MovementType.ADJUSTMENT,
                        reference=f"VOID-{sale.invoice_number}",
                        reason=reason or "Sale voided",
                        user_id=self.current_user.id if self.current_user else None,
                    )
            sale.status = SaleStatus.VOIDED
            AuditService(self.session, self.current_user).log(
                AUDIT_SALE_VOIDED,
                "Sale",
                sale.id,
                f"Sale {sale.invoice_number} voided",
            )
            self.session.flush()
        return sale
