"""Return service: returns, refunds, store credit and exchanges.

A return never deletes the original sale. It records a ``Return`` (with
line items), adjusts inventory (stock back for non-serialized products,
unit status back to IN_STOCK for serialized products so they are
resellable again), applies accounting adjustments to the sale header
(subtotal/total reduced by the returned value, paid reduced by any cash
refund) and issues store credit when requested. Exchanges additionally
sell the replacement product and consume the store credit that was just
issued. Cash refunds are also recorded on the cash register so the
refunded money is tracked.

Every operation runs inside a SAVEPOINT so a failure leaves the sale,
stock and customer balances untouched.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from ..core.constants import AUDIT_RETURN_CREATED, DEFAULT_RETURN_PREFIX
from ..core.exceptions import BusinessRuleError, ValidationError
from ..models.customer import Customer
from ..models.enums import (
    MovementType,
    PaymentMethod,
    ProductType,
    RefundType,
    ReturnType,
    SaleStatus,
    UnitStatus,
)
from ..models.product import Product
from ..models.product_unit import ProductUnit
from ..models.payment import Payment
from ..models.returns import Exchange, Return, ReturnItem
from ..models.sale import Sale
from ..models.sale_item import SaleItem
from ..repositories.return_repository import ReturnRepository
from ..repositories.sale_repository import SaleRepository
from .audit_service import AuditService
from .base import ServiceBase
from .cash_register_service import CashRegisterService
from .inventory_service import InventoryService
from .sale_service import CartItemData, SaleData, SalePaymentData, SaleService
from .settings_service import SettingsService
from .warranty_service import WarrantyService


@dataclass
class ReturnItemData:
    sale_item_id: int
    quantity: int = 1
    product_unit_id: int | None = None


@dataclass
class ExchangeItemData:
    product_id: int
    quantity: int = 1
    unit_ids: list[int] = field(default_factory=list)
    selling_price: float | None = None


@dataclass
class ReturnData:
    sale_id: int
    items: list[ReturnItemData]
    refund_type: RefundType = RefundType.CASH
    refund_amount: float = 0.0
    store_credit: float = 0.0
    is_exchange: bool = False
    exchange_items: list[ExchangeItemData] = field(default_factory=list)
    extra_payment_method: PaymentMethod = PaymentMethod.CASH
    extra_payment_reference: str | None = None
    return_date: datetime | None = None
    notes: str | None = None
    refund_deduction_pct: float | None = None


class ReturnService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = ReturnRepository(self.session)
        self.sale_repo = SaleRepository(self.session)
        self.inventory = InventoryService(self.session, self.current_user)
        self.settings = SettingsService(self.session)

    # ---- Read side ----
    def get_return(self, return_id: int) -> Return:
        self.require_permission("RETURNS_CREATE")
        return self.repo.get_or_404(return_id)

    def list_returns(
        self,
        search: str = "",
        customer_id: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
    ) -> list[Return]:
        self.require_permission("RETURNS_CREATE")
        return self.repo.list_filtered(search, customer_id, start, end, limit)

    def returnable_items(self, sale_id: int) -> list[tuple[SaleItem, int, Product | None, object | None]]:
        """Return (sale_item, remaining_qty, product, unit) for items that can
        still be returned."""
        self.require_permission("RETURNS_CREATE")
        sale = self.sale_repo.get_or_404(sale_id)
        prior = self.repo.returned_quantities(sale.id)
        result: list[tuple[SaleItem, int, Product | None, object | None]] = []
        for item in sale.items:
            remaining = item.quantity - prior.get(item.id, 0)
            if remaining <= 0:
                continue
            product = item.product
            unit = item.unit if product and product.product_type == ProductType.SERIALIZED else None
            result.append((item, remaining, product, unit))
        return result

    def _next_number(self) -> str:
        prefix = self.settings.get("return_prefix") or DEFAULT_RETURN_PREFIX
        return f"{prefix}-{self.repo.next_sequence():06d}"

    # ---- Creation ----
    def create_return(self, data: ReturnData) -> Return:
        self.require_permission("RETURNS_CREATE")
        sale = self.sale_repo.get_or_404(data.sale_id)
        self._validate_sale(sale)
        validated = self._validate_return_items(data.items, sale)
        returned_value = round(sum(value for _, _, _, value in validated), 2)
        self._validate_refund(data, sale, returned_value)
        if data.is_exchange:
            raise BusinessRuleError("Use create_exchange() for exchanges.")

        deduction_fee = self._compute_refund_deduction(
            sale, returned_value, data.refund_deduction_pct
        )

        with self.session.begin_nested():
            ret = self._build_return(
                sale,
                validated,
                refund_type=data.refund_type,
                refund_amount=round(data.refund_amount, 2),
                store_credit=round(data.store_credit, 2),
                is_exchange=False,
                returned_value=returned_value,
                warranty_deduction=deduction_fee,
                return_date=data.return_date,
                notes=data.notes,
            )
            self.session.flush()
        return ret

    def create_exchange(self, data: ReturnData) -> Return:
        self.require_permission("RETURNS_CREATE")
        sale = self.sale_repo.get_or_404(data.sale_id)
        self._validate_sale(sale)
        if sale.customer is None:
            raise ValidationError(
                "An exchange needs a sale recorded against a customer."
            )
        validated = self._validate_return_items(data.items, sale)
        old_value = round(sum(value for _, _, _, value in validated), 2)
        if old_value <= 0:
            raise ValidationError("Select at least one item to return.")
        if not data.exchange_items:
            raise ValidationError("An exchange needs at least one new item.")

        deduction_fee = self._compute_refund_deduction(
            sale, old_value, data.refund_deduction_pct
        )
        net_old_value = round(max(old_value - deduction_fee, 0), 2)

        new_items, new_value = self._validate_exchange_items(data.exchange_items)
        difference = round(new_value - net_old_value, 2)
        customer = self.session.get(Customer, sale.customer_id)
        if customer is None:
            raise ValidationError("Customer no longer exists.")

        with self.session.begin_nested():
            ret = self._build_return(
                sale,
                validated,
                refund_type=RefundType.EXCHANGE,
                refund_amount=0.0,
                store_credit=net_old_value,
                is_exchange=True,
                returned_value=old_value,
                warranty_deduction=deduction_fee,
                return_date=data.return_date,
                notes=data.notes,
            )

            old_unit_ids = [
                unit_id
                for item in sale.items
                for unit_id in ([item.product_unit_id] if item.product_unit_id else [])
            ]
            old_product_id = sale.items[0].product_id if sale.items else None
            first_new = new_items[0]
            new_unit_id = first_new.unit_ids[0] if first_new.unit_ids else None
            self.session.add(
                Exchange(
                    return_id=ret.id,
                    customer_id=sale.customer_id,
                    old_product_id=old_product_id,
                    old_product_unit_id=old_unit_ids[0] if old_unit_ids else None,
                    new_product_id=first_new.product_id,
                    new_product_unit_id=new_unit_id,
                    old_value=net_old_value,
                    new_value=new_value,
                    difference=difference,
                    exchange_date=data.return_date or datetime.now(),
                )
            )

            payments: list[SalePaymentData] = []
            if difference > 0:
                payments.append(
                    SalePaymentData(
                        amount=difference,
                        method=data.extra_payment_method,
                        reference=data.extra_payment_reference,
                    )
                )
            store_credit_used = round(min(net_old_value, new_value), 2)
            if store_credit_used > 0:
                payments.append(
                    SalePaymentData(
                        amount=store_credit_used,
                        method=PaymentMethod.STORE_CREDIT,
                        reference=ret.return_number,
                    )
                )
            if not payments:
                raise ValidationError(
                    "Exchange reconciliation produced no payments."
                )

            new_sale = SaleService(self.session, self.current_user).create_sale(
                SaleData(
                    customer_id=sale.customer_id,
                    items=new_items,
                    payments=payments,
                    notes=f"Exchange against {ret.return_number}",
                )
            )
            if float(new_sale.balance or 0) > 0.005:
                raise ValidationError(
                    "Exchange reconciliation failed: new sale not fully paid."
                )

            customer.store_credit = round(
                float(customer.store_credit or 0) - store_credit_used, 2
            )
            AuditService(self.session, self.current_user).log(
                AUDIT_RETURN_CREATED,
                "Return",
                ret.id,
                f"Exchange {ret.return_number} created (old {old_value:.2f}, "
                f"new {new_value:.2f}, deduction {deduction_fee:.2f})",
            )
            self.session.flush()
        return ret

    # ---- Validation helpers ----
    def _validate_sale(self, sale: Sale) -> None:
        if sale.status == SaleStatus.VOIDED:
            raise BusinessRuleError("Cannot return items from a voided sale.")

    def _validate_return_items(
        self,
        items: list[ReturnItemData],
        sale: Sale,
    ) -> list[tuple[SaleItem, int, object | None, float]]:
        if not items:
            raise ValidationError("Select at least one item to return.")
        prior = self.repo.returned_quantities(sale.id)
        sale_items = {item.id: item for item in sale.items}
        validated: list[tuple[SaleItem, int, object | None, float]] = []
        for request in items:
            sale_item = sale_items.get(request.sale_item_id)
            if sale_item is None:
                raise ValidationError(
                    f"Line item #{request.sale_item_id} does not belong to this sale."
                )
            if request.quantity <= 0:
                raise ValidationError("Return quantity must be greater than zero.")
            remaining = sale_item.quantity - prior.get(sale_item.id, 0)
            if request.quantity > remaining:
                raise ValidationError(
                    f"Only {remaining} of '{sale_item.product.name}' can be returned."
                )

            product = sale_item.product
            unit = None
            if product.product_type == ProductType.SERIALIZED:
                unit_id = request.product_unit_id or sale_item.product_unit_id
                if unit_id is None:
                    raise ValidationError(
                        f"'{product.name}' is serialized; specify the unit to return."
                    )
                unit = self.session.get(ProductUnit, unit_id)
                if (
                    unit is None
                    or unit.product_id != product.id
                    or unit.status != UnitStatus.SOLD
                    or unit.sale_id != sale.id
                ):
                    raise ValidationError(
                        f"Unit #{unit_id} was not sold on this sale and "
                        "cannot be returned."
                    )
                if request.quantity != 1:
                    raise ValidationError(
                        "Serialized items are returned one unit at a time."
                    )

            unit_value = round(float(sale_item.line_total) / sale_item.quantity, 2)
            value = round(request.quantity * unit_value, 2)
            validated.append((sale_item, request.quantity, unit, value))
        return validated

    def _validate_refund(
        self,
        data: ReturnData,
        sale: Sale,
        returned_value: float,
    ) -> None:
        refund = round(data.refund_amount, 2)
        credit = round(data.store_credit, 2)
        if refund < 0 or credit < 0:
            raise ValidationError("Refund amounts cannot be negative.")
        if data.refund_type == RefundType.CASH:
            if refund > returned_value + 0.005:
                raise ValidationError(
                    f"Cash refund ({refund:.2f}) cannot exceed the returned "
                    f"value ({returned_value:.2f})."
                )
            if refund > float(sale.paid or 0) + 0.005:
                raise ValidationError(
                    f"Cash refund ({refund:.2f}) exceeds what was paid "
                    f"({float(sale.paid or 0):.2f})."
                )
        elif data.refund_type == RefundType.STORE_CREDIT:
            if sale.customer_id is None:
                raise ValidationError(
                    "Store credit needs a sale recorded against a customer."
                )
            if credit > returned_value + 0.005:
                raise ValidationError(
                    f"Store credit ({credit:.2f}) cannot exceed the returned "
                    f"value ({returned_value:.2f})."
                )
        else:
            raise BusinessRuleError("Use create_exchange() for exchanges.")

    def _validate_exchange_items(
        self,
        items: list[ExchangeItemData],
    ) -> tuple[list[CartItemData], float]:
        subtotal = 0.0
        new_items: list[CartItemData] = []
        for item in items:
            if item.quantity <= 0:
                raise ValidationError("Exchange item quantity must be positive.")
            product = self.session.get(Product, item.product_id)
            if product is None or not product.active:
                raise ValidationError("Exchange product not found or inactive.")
            price = (
                item.selling_price
                if item.selling_price is not None
                else float(product.selling_price or 0)
            )
            if price <= 0:
                raise ValidationError(f"'{product.name}' has no selling price.")
            subtotal += item.quantity * price
            new_items.append(
                CartItemData(
                    product_id=item.product_id,
                    quantity=item.quantity,
                    unit_ids=list(item.unit_ids),
                    selling_price=price,
                )
            )
        taxable = subtotal
        tax = (
            round(taxable * self.settings.get_float("tax_rate") / 100, 2)
            if self.settings.get_bool("tax_enabled")
            else 0.0
        )
        new_value = round(subtotal + tax, 2)
        return new_items, new_value

    # ---- Refund deduction fee ----
    def _compute_refund_deduction(
        self, sale: Sale, returned_value: float, deduction_pct: float | None = None
    ) -> float:
        """Calculate deduction amount.

        When the user explicitly selects a percentage in the dialog, it is
        always applied.  Otherwise falls back to the setting default when
        warranty has expired.
        """
        if returned_value <= 0:
            return 0.0
        if deduction_pct is not None and deduction_pct > 0:
            return round(returned_value * deduction_pct / 100, 2)
        if deduction_pct is None:
            warranty_svc = WarrantyService(self.session, self.current_user)
            if not warranty_svc.is_warranty_expired_for_sale(sale):
                return 0.0
            pct = self.settings.get_float("return_deduction_pct")
            if pct > 0:
                return round(returned_value * pct / 100, 2)
        return 0.0

    def preview_refund_deduction(self, sale_id: int) -> tuple[bool, float]:
        """Return (is_expired, deduction_pct) for the UI to display info."""
        sale = self.sale_repo.get_or_404(sale_id)
        warranty_svc = WarrantyService(self.session, self.current_user)
        is_expired = warranty_svc.is_warranty_expired_for_sale(sale)
        pct = self.settings.get_float("return_deduction_pct") if is_expired else 0.0
        return is_expired, pct

    # ---- Effects ----
    def _build_return(
        self,
        sale: Sale,
        validated: list[tuple[SaleItem, int, object | None, float]],
        refund_type: RefundType,
        refund_amount: float,
        store_credit: float,
        is_exchange: bool,
        returned_value: float,
        warranty_deduction: float = 0.0,
        return_date: datetime | None = None,
        notes: str | None = None,
    ) -> Return:
        net_value = round(max(returned_value - warranty_deduction, 0), 2)
        refund_amount = min(refund_amount, net_value)
        store_credit = min(store_credit, net_value)

        ret = Return(
            return_number=self._next_number(),
            sale_id=sale.id,
            customer_id=sale.customer_id,
            return_date=return_date or datetime.now(),
            return_type=ReturnType.FULL,
            refund_type=refund_type,
            refund_amount=refund_amount,
            store_credit=store_credit,
            warranty_deduction=warranty_deduction,
            is_exchange=is_exchange,
            status="COMPLETED",
            notes=notes,
            created_by=self.current_user.id if self.current_user else None,
        )
        self.repo.add(ret)

        for sale_item, quantity, unit, value in validated:
            self.session.add(
                ReturnItem(
                    return_id=ret.id,
                    sale_item_id=sale_item.id,
                    product_id=sale_item.product_id,
                    product_unit_id=unit.id if unit is not None else None,
                    quantity=quantity,
                    amount=value,
                )
            )
            self._restore_stock(sale, sale_item, unit, quantity, ret)
        self._apply_sale_accounting(sale, returned_value, refund_amount, ret)
        self._update_sale_status(sale, ret)

        if store_credit > 0 and sale.customer_id is not None:
            customer = self.session.get(Customer, sale.customer_id)
            if customer is None:
                raise ValidationError("Customer no longer exists.")
            customer.store_credit = round(
                float(customer.store_credit or 0) + store_credit, 2
            )

        AuditService(self.session, self.current_user).log(
            AUDIT_RETURN_CREATED,
            "Return",
            ret.id,
            f"Return {ret.return_number} created "
            f"({returned_value:.2f} on {sale.invoice_number})",
        )
        return ret

    def _restore_stock(
        self,
        sale: Sale,
        sale_item: SaleItem,
        unit: object | None,
        quantity: int,
        ret: Return,
    ) -> None:
        product = sale_item.product
        if product.product_type == ProductType.SERIALIZED:
            if unit is None:
                return
            unit.status = UnitStatus.IN_STOCK
            unit.sale_id = None
            self.session.add(
                self.inventory.movement(
                    product,
                    quantity,
                    MovementType.RETURN,
                    reference=ret.return_number,
                    reason=f"Return {ret.return_number} of {sale.invoice_number}",
                    user_id=self.current_user.id if self.current_user else None,
                )
            )
        else:
            self.inventory._apply_movement(
                product,
                quantity,
                MovementType.RETURN,
                reference=ret.return_number,
                reason=f"Return {ret.return_number} of {sale.invoice_number}",
                user_id=self.current_user.id if self.current_user else None,
            )

    def _apply_sale_accounting(
        self,
        sale: Sale,
        returned_value: float,
        refund_amount: float,
        ret: Return,
    ) -> None:
        sale.subtotal = max(round(float(sale.subtotal or 0) - returned_value, 2), 0)
        sale.total = max(round(float(sale.total or 0) - returned_value, 2), 0)
        if refund_amount > 0:
            sale.paid = max(round(float(sale.paid or 0) - refund_amount, 2), 0)
            self.session.add(
                Payment(
                    sale_id=sale.id,
                    customer_id=sale.customer_id,
                    amount=-refund_amount,
                    method=PaymentMethod.CASH,
                    payment_date=ret.return_date,
                    reference=ret.return_number,
                    notes=f"Cash refund on return {ret.return_number}",
                    created_by=self.current_user.id if self.current_user else None,
                )
            )
            CashRegisterService(self.session, self.current_user).record_cash_refund(
                amount=refund_amount,
                reference=ret.return_number,
                description=f"Cash refund on return {ret.return_number}",
            )
        sale.balance = max(round(float(sale.total or 0) - float(sale.paid or 0), 2), 0)

    def _update_sale_status(
        self,
        sale: Sale,
        ret: Return,
    ) -> None:
        # Return items are flushed by _restore_stock, so the repository's
        # returned_quantities already reflects the current return.
        quantities = self.repo.returned_quantities(sale.id)
        all_full = True
        for sale_item in sale.items:
            if quantities.get(sale_item.id, 0) < sale_item.quantity:
                all_full = False
                break
        sale.status = SaleStatus.RETURNED_FULL if all_full else SaleStatus.RETURNED_PARTIAL
        ret.return_type = ReturnType.FULL if all_full else ReturnType.PARTIAL
