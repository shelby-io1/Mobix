"""Return service: returns, refunds, store credit and exchanges.

A return never deletes the original sale. It records a ``Return`` (with
line items), adjusts inventory (stock back for non-serialized products,
unit status back to IN_STOCK for serialized products so they are
resellable again), applies accounting adjustments to the sale header
(subtotal/tax/total reduced by the returned value, paid reduced by any
cash refund) and issues store credit when requested. Exchanges
additionally sell the replacement product and consume the store credit
that was just issued. Cash refunds are also recorded on the cash register
so the refunded money is tracked.

Every operation runs inside a SAVEPOINT so a failure leaves the sale,
stock and customer balances untouched.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from sqlalchemy import func, select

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
from ..models.payment import Payment
from ..models.product import Product
from ..models.product_unit import ProductUnit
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

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
HUNDRED = Decimal("100")


def _to_raw_decimal(value: float | int | Decimal | None, field_name: str = "amount") -> Decimal:
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValidationError(f"Invalid {field_name}.")
        return value
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError(f"Invalid {field_name}.") from exc
    if not dec.is_finite():
        raise ValidationError(f"Invalid {field_name}.")
    return dec


def _money(value: float | int | Decimal | None, field_name: str = "amount") -> Decimal:
    return _to_raw_decimal(value, field_name).quantize(CENT, rounding=ROUND_HALF_UP)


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
    deduction_amount: float | None = None


@dataclass
class _ReturnAmounts:
    returned_subtotal: Decimal
    returned_discount: Decimal
    returned_tax: Decimal
    returned_value: Decimal
    is_full_return: bool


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

    def _prior_return_totals(self, sale_id: int) -> tuple[Decimal, Decimal]:
        """Return (prior_cash_refunds, prior_store_credits) already issued on a sale."""
        row = self.session.execute(
            select(
                func.coalesce(func.sum(Return.refund_amount), 0),
                func.coalesce(func.sum(Return.store_credit), 0),
            ).where(Return.sale_id == sale_id)
        ).one()
        return _money(row[0]), _money(row[1])

    # ---- Creation ----
    def create_return(self, data: ReturnData) -> Return:
        self.require_permission("RETURNS_CREATE")
        if data.is_exchange:
            raise BusinessRuleError("Use create_exchange() for exchanges.")
        sale = self.sale_repo.get_or_404(data.sale_id)
        self._validate_sale(sale)
        validated, amounts = self._validate_return_items(data.items, sale)

        with self.session.begin_nested():
            deduction_fee = self._compute_refund_deduction(
                sale,
                amounts.returned_value,
                data.refund_deduction_pct,
                data.deduction_amount,
            )
            net_refundable = amounts.returned_value - deduction_fee
            if net_refundable < ZERO:
                raise ValidationError("Net refundable amount cannot be negative.")

            refund_amount, store_credit, prior_credits = self._validate_refund(
                data, sale, net_refundable
            )

            ret = self._build_return(
                sale,
                validated,
                amounts=amounts,
                refund_type=data.refund_type,
                refund_amount=refund_amount,
                store_credit=store_credit,
                prior_credits=prior_credits,
                is_exchange=False,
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
        validated, amounts = self._validate_return_items(data.items, sale)
        old_value = amounts.returned_value
        if old_value <= ZERO:
            raise ValidationError("Select at least one item to return.")
        if not data.exchange_items:
            raise ValidationError("An exchange needs at least one new item.")

        new_items, new_value = self._validate_exchange_items(data.exchange_items)
        customer = self.session.get(Customer, sale.customer_id)
        if customer is None:
            raise ValidationError("Customer no longer exists.")

        with self.session.begin_nested():
            deduction_fee = self._compute_refund_deduction(
                sale,
                old_value,
                data.refund_deduction_pct,
                data.deduction_amount,
            )
            net_old_value = old_value - deduction_fee
            if net_old_value < ZERO:
                raise ValidationError("Net refundable amount cannot be negative.")

            _, prior_credits = self._prior_return_totals(sale.id)
            available_paid = max(_money(sale.paid) - prior_credits, ZERO)
            if net_old_value > available_paid:
                raise ValidationError(
                    f"Exchange credit ({net_old_value:.2f}) exceeds available paid "
                    f"amount ({available_paid:.2f})."
                )

            difference = new_value - net_old_value

            ret = self._build_return(
                sale,
                validated,
                amounts=amounts,
                refund_type=RefundType.EXCHANGE,
                refund_amount=ZERO,
                store_credit=net_old_value,
                prior_credits=prior_credits,
                is_exchange=True,
                warranty_deduction=deduction_fee,
                return_date=data.return_date,
                notes=data.notes,
            )

            old_unit_ids = [
                unit.id for _, _, unit, _ in validated if unit is not None
            ]
            old_product_id = validated[0][0].product_id if validated else None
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
            if difference > ZERO:
                payments.append(
                    SalePaymentData(
                        amount=float(difference),
                        method=data.extra_payment_method,
                        reference=data.extra_payment_reference,
                    )
                )
            store_credit_used = min(net_old_value, new_value)
            if store_credit_used > ZERO:
                payments.append(
                    SalePaymentData(
                        amount=float(store_credit_used),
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
            if _money(new_sale.balance) > ZERO:
                raise ValidationError(
                    "Exchange reconciliation failed: new sale not fully paid."
                )

            customer.store_credit = _money(customer.store_credit) - store_credit_used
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
    ) -> tuple[list[tuple[SaleItem, int, ProductUnit | None, Decimal]], _ReturnAmounts]:
        if not items:
            raise ValidationError("Select at least one item to return.")
        prior = self.repo.returned_quantities(sale.id)
        sale_items = {item.id: item for item in sale.items}

        requested_by_item: dict[int, int] = {}
        seen_unit_ids: set[int] = set()
        serialized_entries: list[tuple[SaleItem, int, ProductUnit]] = []

        for request in items:
            sale_item = sale_items.get(request.sale_item_id)
            if sale_item is None:
                raise ValidationError(
                    f"Line item #{request.sale_item_id} does not belong to this sale."
                )
            if not isinstance(request.quantity, int) or isinstance(request.quantity, bool) or request.quantity <= 0:
                raise ValidationError("Return quantity must be greater than zero.")

            product = sale_item.product
            if product.product_type == ProductType.SERIALIZED:
                if request.quantity != 1:
                    raise ValidationError(
                        "Serialized items are returned one unit at a time."
                    )
                unit_id = (
                    request.product_unit_id
                    if request.product_unit_id is not None
                    else sale_item.product_unit_id
                )
                if unit_id is None:
                    raise ValidationError(
                        f"'{product.name}' is serialized; specify the unit to return."
                    )
                if unit_id in seen_unit_ids:
                    raise ValidationError(
                        f"Unit #{unit_id} is listed more than once in this return."
                    )
                seen_unit_ids.add(unit_id)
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
                if (
                    sale_item.product_unit_id is not None
                    and sale_item.quantity == 1
                    and unit_id != sale_item.product_unit_id
                ):
                    raise ValidationError(
                        f"Unit #{unit_id} does not match line item #{sale_item.id}."
                    )
                serialized_entries.append((sale_item, 1, unit))
            else:
                if request.product_unit_id is not None:
                    raise ValidationError(
                        f"'{product.name}' is not serialized and cannot specify a unit."
                    )

            requested_by_item[sale_item.id] = (
                requested_by_item.get(sale_item.id, 0) + request.quantity
            )

        # Validate aggregated quantities per sale item against remaining quantities.
        for sale_item_id, total_requested in requested_by_item.items():
            sale_item = sale_items[sale_item_id]
            remaining = sale_item.quantity - prior.get(sale_item_id, 0)
            if total_requested > remaining:
                raise ValidationError(
                    f"Only {remaining} of '{sale_item.product.name}' can be returned."
                )

        # Build deduplicated/aggregated line entries with exact Decimal subtotals.
        raw_lines: list[tuple[SaleItem, int, ProductUnit | None, Decimal]] = []
        serialized_seen: set[int] = set()
        for sale_item, qty, unit in serialized_entries:
            line_subtotal = self._line_return_subtotal(
                sale_item, qty, prior.get(sale_item.id, 0) + (1 if sale_item.id in serialized_seen else 0)
            )
            serialized_seen.add(sale_item.id)
            raw_lines.append((sale_item, qty, unit, line_subtotal))

        for sale_item_id, total_requested in requested_by_item.items():
            sale_item = sale_items[sale_item_id]
            if sale_item.product.product_type == ProductType.SERIALIZED:
                continue
            line_subtotal = self._line_return_subtotal(
                sale_item, total_requested, prior.get(sale_item_id, 0)
            )
            raw_lines.append((sale_item, total_requested, None, line_subtotal))

        # Check whether this return completes returning all items on the sale.
        is_full_return = all(
            prior.get(si.id, 0) + requested_by_item.get(si.id, 0) >= si.quantity
            for si in sale.items
        )

        amounts = self._compute_return_amounts(sale, raw_lines, is_full_return)
        allocated = self._allocate_line_amounts(raw_lines, amounts.returned_value)
        return allocated, amounts

    @staticmethod
    def _line_return_subtotal(sale_item: SaleItem, qty: int, already_returned: int) -> Decimal:
        line_total = _money(sale_item.line_total)
        total_qty = Decimal(sale_item.quantity)
        unit_value = line_total / total_qty
        if already_returned + qty == sale_item.quantity:
            prior_subtotal = (unit_value * Decimal(already_returned)).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
            return max(line_total - prior_subtotal, ZERO)
        return (unit_value * Decimal(qty)).quantize(CENT, rounding=ROUND_HALF_UP)

    @staticmethod
    def _compute_return_amounts(
        sale: Sale,
        raw_lines: list[tuple[SaleItem, int, ProductUnit | None, Decimal]],
        is_full_return: bool,
    ) -> _ReturnAmounts:
        remaining_subtotal = _money(sale.subtotal)
        remaining_tax = _money(sale.tax)
        remaining_total = _money(sale.total)
        remaining_discount = max(
            remaining_subtotal + remaining_tax - remaining_total, ZERO
        )

        if is_full_return:
            return _ReturnAmounts(
                returned_subtotal=remaining_subtotal,
                returned_discount=remaining_discount,
                returned_tax=remaining_tax,
                returned_value=remaining_total,
                is_full_return=True,
            )

        returned_subtotal = sum((val for _, _, _, val in raw_lines), ZERO)
        if remaining_subtotal > ZERO:
            ratio = min(returned_subtotal / remaining_subtotal, Decimal("1"))
        else:
            ratio = Decimal("0")

        returned_discount = (remaining_discount * ratio).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        returned_tax = (remaining_tax * ratio).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        returned_value = returned_subtotal - returned_discount + returned_tax
        returned_value = max(min(returned_value, remaining_total), ZERO)
        return _ReturnAmounts(
            returned_subtotal=min(returned_subtotal, remaining_subtotal),
            returned_discount=returned_discount,
            returned_tax=returned_tax,
            returned_value=returned_value,
            is_full_return=False,
        )

    @staticmethod
    def _allocate_line_amounts(
        raw_lines: list[tuple[SaleItem, int, ProductUnit | None, Decimal]],
        returned_value: Decimal,
    ) -> list[tuple[SaleItem, int, ProductUnit | None, Decimal]]:
        subtotal_sum = sum((val for _, _, _, val in raw_lines), ZERO)
        if not raw_lines:
            return []
        if subtotal_sum == returned_value or subtotal_sum <= ZERO:
            return raw_lines

        allocated: list[tuple[SaleItem, int, ProductUnit | None, Decimal]] = []
        running = ZERO
        last_idx = len(raw_lines) - 1
        for idx, (sale_item, qty, unit, line_sub) in enumerate(raw_lines):
            if idx == last_idx:
                amt = max(returned_value - running, ZERO)
            else:
                amt = (returned_value * (line_sub / subtotal_sum)).quantize(
                    CENT, rounding=ROUND_HALF_UP
                )
                running += amt
            allocated.append((sale_item, qty, unit, amt))
        return allocated

    def _validate_refund(
        self,
        data: ReturnData,
        sale: Sale,
        net_refundable: Decimal,
    ) -> tuple[Decimal, Decimal, Decimal]:
        raw_refund = _to_raw_decimal(data.refund_amount, "refund amount")
        raw_credit = _to_raw_decimal(data.store_credit, "store credit")
        if raw_refund < Decimal("0") or raw_credit < Decimal("0"):
            raise ValidationError("Refund amounts cannot be negative.")

        refund = _money(raw_refund, "refund amount")
        credit = _money(raw_credit, "store credit")

        if data.refund_type not in (RefundType.CASH, RefundType.STORE_CREDIT):
            raise BusinessRuleError("Use create_exchange() for exchanges.")

        if (data.refund_type == RefundType.STORE_CREDIT or credit > ZERO) and sale.customer_id is None:
            raise ValidationError(
                "Store credit needs a sale recorded against a customer."
            )

        combined = refund + credit
        if combined > net_refundable:
            raise ValidationError(
                f"Combined cash refund ({refund:.2f}) and store credit ({credit:.2f}) "
                f"({combined:.2f}) cannot exceed the net refundable amount "
                f"({net_refundable:.2f})."
            )

        _, prior_credits = self._prior_return_totals(sale.id)
        available_paid = max(_money(sale.paid) - prior_credits, ZERO)

        if refund > available_paid:
            raise ValidationError(
                f"Cash refund ({refund:.2f}) exceeds what was paid "
                f"({available_paid:.2f})."
            )
        if combined > available_paid:
            raise ValidationError(
                f"Combined cash refund ({refund:.2f}) and store credit ({credit:.2f}) "
                f"({combined:.2f}) exceeds available paid amount "
                f"({available_paid:.2f})."
            )

        return refund, credit, prior_credits

    def _validate_exchange_items(
        self,
        items: list[ExchangeItemData],
    ) -> tuple[list[CartItemData], Decimal]:
        subtotal = ZERO
        new_items: list[CartItemData] = []
        for item in items:
            if item.quantity <= 0:
                raise ValidationError("Exchange item quantity must be positive.")
            product = self.session.get(Product, item.product_id)
            if product is None or not product.active:
                raise ValidationError("Exchange product not found or inactive.")
            price = _money(
                item.selling_price
                if item.selling_price is not None
                else product.selling_price,
                "selling price",
            )
            if price <= ZERO:
                raise ValidationError(f"'{product.name}' has no selling price.")
            subtotal += Decimal(item.quantity) * price
            new_items.append(
                CartItemData(
                    product_id=item.product_id,
                    quantity=item.quantity,
                    unit_ids=list(item.unit_ids),
                    selling_price=float(price),
                )
            )
        if self.settings.get_bool("tax_enabled"):
            tax_rate = _to_raw_decimal(self.settings.get_float("tax_rate"), "tax rate")
            tax = (subtotal * tax_rate / HUNDRED).quantize(CENT, rounding=ROUND_HALF_UP)
        else:
            tax = ZERO
        new_value = subtotal + tax
        return new_items, new_value

    # ---- Refund deduction fee ----
    def _compute_refund_deduction(
        self,
        sale: Sale,
        returned_value: Decimal,
        deduction_pct: float | Decimal | None = None,
        deduction_amount: float | Decimal | None = None,
    ) -> Decimal:
        """Calculate and validate deduction amount using Decimal.

        Validates that any percentage is within [0, 100], any explicit
        deduction amount is nonnegative and does not exceed returned_value,
        and the resulting net refundable value is nonnegative.
        """
        if deduction_pct is not None:
            pct = _to_raw_decimal(deduction_pct, "deduction percentage")
            if pct < Decimal("0") or pct > HUNDRED:
                raise ValidationError(
                    "Deduction percentage must be between 0 and 100."
                )
        else:
            pct = None

        if deduction_amount is not None:
            raw_amount = _to_raw_decimal(deduction_amount, "deduction amount")
            if raw_amount < Decimal("0"):
                raise ValidationError("Deduction amount cannot be negative.")
            fee = _money(raw_amount, "deduction amount")
            if fee > returned_value:
                raise ValidationError(
                    f"Deduction ({fee:.2f}) cannot exceed returned value "
                    f"({returned_value:.2f})."
                )
            return fee

        if returned_value <= ZERO:
            return ZERO

        if pct is not None:
            fee = (returned_value * pct / HUNDRED).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
        else:
            warranty_svc = WarrantyService(self.session, self.current_user)
            if not warranty_svc.is_warranty_expired_for_sale(sale):
                return ZERO
            setting_pct = _to_raw_decimal(
                self.settings.get_float("return_deduction_pct"),
                "return deduction percentage",
            )
            if setting_pct < Decimal("0") or setting_pct > HUNDRED:
                raise ValidationError(
                    "Configured return deduction percentage must be between 0 and 100."
                )
            fee = (returned_value * setting_pct / HUNDRED).quantize(
                CENT, rounding=ROUND_HALF_UP
            )

        if fee < ZERO:
            raise ValidationError("Deduction amount cannot be negative.")
        if fee > returned_value:
            raise ValidationError(
                f"Deduction ({fee:.2f}) cannot exceed returned value "
                f"({returned_value:.2f})."
            )
        return fee

    def preview_refund_deduction(self, sale_id: int) -> tuple[bool, float]:
        """Return (is_expired, deduction_pct) for the UI to display info."""
        sale = self.sale_repo.get_or_404(sale_id)
        warranty_svc = WarrantyService(self.session, self.current_user)
        is_expired = warranty_svc.is_warranty_expired_for_sale(sale)
        pct = self.settings.get_float("return_deduction_pct") if is_expired else 0.0
        return is_expired, pct

    def preview_return_summary(
        self,
        sale_id: int,
        items: list[ReturnItemData],
        deduction_pct: float | None = None,
        deduction_amount: float | None = None,
    ) -> dict[str, float]:
        """Return reconciled preview totals for the UI dialog using the exact
        same Decimal logic as create_return (including discounts, tax,
        deductions, and prior store credits)."""
        self.require_permission("RETURNS_CREATE")
        sale = self.sale_repo.get_or_404(sale_id)
        _, prior_credits = self._prior_return_totals(sale.id)
        available_paid = max(_money(sale.paid) - prior_credits, ZERO)
        if not items:
            return {
                "returned_value": 0.0,
                "deduction": 0.0,
                "net_value": 0.0,
                "available_paid": float(available_paid),
                "refund_cap": 0.0,
            }
        _, amounts = self._validate_return_items(items, sale)
        deduction_fee = self._compute_refund_deduction(
            sale,
            amounts.returned_value,
            deduction_pct=deduction_pct,
            deduction_amount=deduction_amount,
        )
        net_value = max(amounts.returned_value - deduction_fee, ZERO)
        refund_cap = min(net_value, available_paid)
        return {
            "returned_value": float(amounts.returned_value),
            "deduction": float(deduction_fee),
            "net_value": float(net_value),
            "available_paid": float(available_paid),
            "refund_cap": float(refund_cap),
        }

    # ---- Effects ----
    def _build_return(
        self,
        sale: Sale,
        validated: list[tuple[SaleItem, int, ProductUnit | None, Decimal]],
        amounts: _ReturnAmounts,
        refund_type: RefundType,
        refund_amount: Decimal,
        store_credit: Decimal,
        prior_credits: Decimal,
        is_exchange: bool,
        warranty_deduction: Decimal = ZERO,
        return_date: datetime | None = None,
        notes: str | None = None,
    ) -> Return:
        ret = Return(
            return_number=self._next_number(),
            sale_id=sale.id,
            customer_id=sale.customer_id,
            return_date=return_date or datetime.now(),
            return_type=ReturnType.FULL if amounts.is_full_return else ReturnType.PARTIAL,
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

        self._apply_sale_accounting(
            sale,
            returned_subtotal=amounts.returned_subtotal,
            returned_tax=amounts.returned_tax,
            returned_value=amounts.returned_value,
            refund_amount=refund_amount,
            store_credit=store_credit,
            prior_credits=prior_credits,
            ret=ret,
        )
        self._update_sale_status(sale, ret)

        if store_credit > ZERO and sale.customer_id is not None:
            customer = self.session.get(Customer, sale.customer_id)
            if customer is None:
                raise ValidationError("Customer no longer exists.")
            customer.store_credit = _money(customer.store_credit) + store_credit

        AuditService(self.session, self.current_user).log(
            AUDIT_RETURN_CREATED,
            "Return",
            ret.id,
            f"Return {ret.return_number} created "
            f"({amounts.returned_value:.2f} on {sale.invoice_number})",
        )
        return ret

    def _restore_stock(
        self,
        sale: Sale,
        sale_item: SaleItem,
        unit: ProductUnit | None,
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
        returned_subtotal: Decimal,
        returned_tax: Decimal,
        returned_value: Decimal,
        refund_amount: Decimal,
        store_credit: Decimal,
        prior_credits: Decimal,
        ret: Return,
    ) -> None:
        new_subtotal = max(_money(sale.subtotal) - returned_subtotal, ZERO)
        new_tax = max(_money(sale.tax) - returned_tax, ZERO)
        new_total = max(_money(sale.total) - returned_value, ZERO)
        sale.subtotal = new_subtotal
        sale.tax = new_tax
        sale.total = new_total

        new_paid = _money(sale.paid)
        if refund_amount > ZERO:
            new_paid = max(new_paid - refund_amount, ZERO)
            sale.paid = new_paid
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
                amount=float(refund_amount),
                reference=ret.return_number,
                description=f"Cash refund on return {ret.return_number}",
            )

        total_credits = prior_credits + store_credit
        effective_paid = max(new_paid - total_credits, ZERO)
        sale.balance = max(new_total - effective_paid, ZERO)

    def _update_sale_status(
        self,
        sale: Sale,
        ret: Return,
    ) -> None:
        # Return items are flushed by _restore_stock, so the repository's
        # returned_quantities already reflects the current return.
        self.session.flush()
        quantities = self.repo.returned_quantities(sale.id)
        all_full = True
        for sale_item in sale.items:
            if quantities.get(sale_item.id, 0) < sale_item.quantity:
                all_full = False
                break
        sale.status = SaleStatus.RETURNED_FULL if all_full else SaleStatus.RETURNED_PARTIAL
        ret.return_type = ReturnType.FULL if all_full else ReturnType.PARTIAL
