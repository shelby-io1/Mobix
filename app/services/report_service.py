"""Report service: every metric computed from real database queries.

All report methods return plain dictionaries / lists of dictionaries so the
UI layer never touches SQL. Money values are returned as floats rounded to
two decimals.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select

from ..models.customer import Customer
from ..models.enums import MovementType, RepairStatus, SaleStatus
from ..models.inventory import Inventory, InventoryMovement
from ..models.payment import Payment
from ..models.product import Product
from ..models.purchase import Purchase
from ..models.repair import Repair
from ..models.returns import Return, ReturnItem
from ..models.sale import Sale
from ..models.sale_item import SaleItem
from ..models.supplier import Supplier
from ..models.warranty import Warranty
from ..core.exceptions import PermissionDeniedError
from .base import ServiceBase
from .cash_register_service import CashRegisterService
from .expense_service import ExpenseService

_ACTIVE = Sale.status != SaleStatus.VOIDED
_ACTIVE_PO = Purchase.status != "VOIDED"

_MIN_DATE = datetime(1970, 1, 1, 0, 0, 0)
_MAX_DATE = datetime(9999, 12, 31, 23, 59, 59)


def _round(value) -> float:
    return round(float(value or 0), 2)


class ReportService(ServiceBase):
    # ---- Helpers ----
    def _require_view(self) -> None:
        """Reports are shown either on the Reports page or the Dashboard."""
        user = self.current_user
        if user is None:
            return
        for code in ("REPORTS_VIEW", "DASHBOARD_VIEW"):
            if self.has_permission(code):
                return
        raise PermissionDeniedError(
            "You do not have permission to view this data (REPORTS_VIEW)."
        )

    def _range(self, start, end) -> tuple[datetime, datetime]:
        if start is None:
            start = _MIN_DATE
        elif isinstance(start, date) and not isinstance(start, datetime):
            start = datetime.combine(start, time.min)
        if end is None:
            end = _MAX_DATE
        elif isinstance(end, date) and not isinstance(end, datetime):
            end = datetime.combine(end, time.max)
        if isinstance(end, datetime) and end.time() == time.min:
            end = datetime.combine(end.date(), time.max)
        return start, end

    def _sale_scope(self, start, end):
        start_dt, end_dt = self._range(start, end)
        return (Sale.sale_date >= start_dt, Sale.sale_date <= end_dt, _ACTIVE)

    # ---- Sales report ----
    def sales_report(self, start=None, end=None) -> dict:
        self._require_view()
        """Summary of sales in a period (net of discounts and returns)."""
        scope = self._sale_scope(start, end)
        count, subtotal, discount, tax, total, paid = self.session.execute(
            select(
                func.count(Sale.id),
                func.coalesce(func.sum(Sale.subtotal), 0),
                func.coalesce(func.sum(Sale.discount), 0),
                func.coalesce(func.sum(Sale.tax), 0),
                func.coalesce(func.sum(Sale.total), 0),
                func.coalesce(func.sum(Sale.paid), 0),
            ).where(*scope)
        ).one()

        line_discounts = _round(
            self.session.scalar(
                select(func.coalesce(func.sum(SaleItem.discount), 0))
                .join(Sale, SaleItem.sale_id == Sale.id)
                .where(*scope)
            )
        )

        gross_subtotal = _round(
            self.session.scalar(
                select(func.coalesce(func.sum(SaleItem.selling_price * SaleItem.quantity), 0))
                .join(Sale, SaleItem.sale_id == Sale.id)
                .where(*scope)
            )
        )

        total_discounts = _round(float(discount) + float(line_discounts))

        cogs = _round(
            self.session.scalar(
                select(func.coalesce(func.sum(SaleItem.cost_price * SaleItem.quantity), 0))
                .join(Sale, SaleItem.sale_id == Sale.id)
                .where(*scope)
            )
        )
        returned_cogs = _round(
            self.session.scalar(
                select(func.coalesce(func.sum(ReturnItem.quantity * SaleItem.cost_price), 0))
                .join(SaleItem, ReturnItem.sale_item_id == SaleItem.id)
                .join(Sale, SaleItem.sale_id == Sale.id)
                .where(*scope)
            )
        )

        refunds = self.refunds_total(start, end)
        net_revenue = _round(gross_subtotal - total_discounts - refunds)
        cogs_net = _round(cogs - returned_cogs)
        credits = _round(float(total) - float(paid))
        return {
            "sales_count": int(count),
            "subtotal": gross_subtotal,
            "discounts": total_discounts,
            "tax": _round(tax),
            "total": _round(total),
            "paid": _round(paid),
            "credits": credits,
            "net_revenue": net_revenue,
            "cogs": cogs_net,
            "gross_profit": _round(net_revenue - cogs_net),
            "avg_sale": _round(net_revenue / count) if count else 0.0,
        }

    def refunds_total(self, start=None, end=None) -> float:
        self._require_view()
        self._require_view()
        """Cash/store-credit refunds issued in a period."""
        start_dt, end_dt = self._range(start, end)
        value = self.session.scalar(
            select(func.coalesce(func.sum(Return.refund_amount), 0)).where(
                Return.return_date >= start_dt, Return.return_date <= end_dt
            )
        )
        return _round(value)

    def sales_by_day(self, start=None, end=None, limit: int = 60) -> list[dict]:
        self._require_view()
        scope = self._sale_scope(start, end)
        gross_subtotal = dict(
            self.session.execute(
                select(
                    func.date(Sale.sale_date),
                    func.coalesce(func.sum(SaleItem.selling_price * SaleItem.quantity), 0),
                )
                .join(Sale, SaleItem.sale_id == Sale.id)
                .where(*scope)
                .group_by(func.date(Sale.sale_date))
            ).all()
        )
        sale_discounts = dict(
            self.session.execute(
                select(func.date(Sale.sale_date), func.coalesce(func.sum(Sale.discount), 0))
                .where(*scope)
                .group_by(func.date(Sale.sale_date))
            ).all()
        )
        line_discounts = dict(
            self.session.execute(
                select(
                    func.date(Sale.sale_date),
                    func.coalesce(func.sum(SaleItem.discount), 0),
                )
                .join(Sale, SaleItem.sale_id == Sale.id)
                .where(*scope)
                .group_by(func.date(Sale.sale_date))
            ).all()
        )
        cogs = dict(
            self.session.execute(
                select(
                    func.date(Sale.sale_date),
                    func.coalesce(func.sum(SaleItem.cost_price * SaleItem.quantity), 0),
                )
                .join(Sale, SaleItem.sale_id == Sale.id)
                .where(*scope)
                .group_by(func.date(Sale.sale_date))
            ).all()
        )
        returned_cogs = dict(
            self.session.execute(
                select(
                    func.date(Sale.sale_date),
                    func.coalesce(func.sum(ReturnItem.quantity * SaleItem.cost_price), 0),
                )
                .join(SaleItem, ReturnItem.sale_item_id == SaleItem.id)
                .join(Sale, SaleItem.sale_id == Sale.id)
                .where(*scope)
                .group_by(func.date(Sale.sale_date))
            ).all()
        )
        counts = dict(
            self.session.execute(
                select(func.date(Sale.sale_date), func.count(Sale.id))
                .where(*scope)
                .group_by(func.date(Sale.sale_date))
            ).all()
        )
        keys = sorted(
            set(gross_subtotal) | set(sale_discounts) | set(line_discounts)
            | set(cogs) | set(returned_cogs) | set(counts)
        )[-limit:]
        result = []
        for key in keys:
            gross = _round(gross_subtotal.get(key, 0))
            total_disc = _round(
                float(sale_discounts.get(key, 0)) + float(line_discounts.get(key, 0))
            )
            revenue = _round(gross - total_disc)
            cogs_val = _round(cogs.get(key, 0))
            ret_cogs = _round(returned_cogs.get(key, 0))
            profit = _round(revenue - cogs_val + ret_cogs)
            result.append({
                "date": key,
                "sales": int(counts.get(key, 0)),
                "revenue": revenue,
                "profit": profit,
            })
        return result

    def sales_by_product(self, start=None, end=None, limit: int = 50) -> list[dict]:
        self._require_view()
        self._require_view()
        scope = self._sale_scope(start, end)
        rows = self.session.execute(
            select(
                SaleItem.product_id,
                func.sum(SaleItem.quantity),
                func.coalesce(func.sum(SaleItem.line_total - SaleItem.tax), 0),
                func.coalesce(func.sum(SaleItem.cost_price * SaleItem.quantity), 0),
            )
            .join(Sale, SaleItem.sale_id == Sale.id)
            .where(*scope)
            .group_by(SaleItem.product_id)
            .order_by(func.sum(SaleItem.line_total - SaleItem.tax).desc())
            .limit(limit)
        ).all()
        result = []
        for product_id, qty, revenue, cost in rows:
            product = self.session.get(Product, product_id)
            result.append(
                {
                    "product_id": product_id,
                    "sku": product.sku if product else "-",
                    "name": product.name if product else "-",
                    "qty": int(qty),
                    "revenue": _round(revenue),
                    "cogs": _round(cost),
                    "profit": _round(revenue - cost),
                }
            )
        return result

    def sales_by_category(self, start=None, end=None) -> list[dict]:
        self._require_view()
        self._require_view()
        scope = self._sale_scope(start, end)
        rows = self.session.execute(
            select(
                func.coalesce(Product.category_id, 0),
                func.coalesce(func.sum(SaleItem.quantity), 0),
                func.coalesce(func.sum(SaleItem.line_total - SaleItem.tax), 0),
            )
            .join(Sale, SaleItem.sale_id == Sale.id)
            .join(Product, SaleItem.product_id == Product.id)
            .where(*scope)
            .group_by(Product.category_id)
            .order_by(func.sum(SaleItem.line_total - SaleItem.tax).desc())
        ).all()
        result = []
        for category_id, qty, revenue in rows:
            name = "Uncategorized"
            if category_id:
                from ..models.category import Category

                category = self.session.get(Category, category_id)
                if category is not None:
                    name = category.name
            result.append(
                {
                    "category": name,
                    "qty": int(qty),
                    "revenue": _round(revenue),
                }
            )
        return result

    def sales_by_payment_method(self, start=None, end=None) -> list[dict]:
        self._require_view()
        self._require_view()
        scope = self._sale_scope(start, end)
        rows = self.session.execute(
            select(Payment.method, func.coalesce(func.sum(Payment.amount), 0))
            .join(Sale, Payment.sale_id == Sale.id)
            .where(*scope)
            .group_by(Payment.method)
            .order_by(func.sum(Payment.amount).desc())
        ).all()
        return [{"method": method, "amount": _round(amount)} for method, amount in rows]

    def top_customers(self, start=None, end=None, limit: int = 10) -> list[dict]:
        self._require_view()
        self._require_view()
        scope = self._sale_scope(start, end)
        rows = self.session.execute(
            select(
                Customer.id,
                Customer.name,
                func.count(Sale.id),
                func.coalesce(func.sum(Sale.total), 0),
                func.coalesce(func.sum(Sale.balance), 0),
            )
            .join(Sale, Sale.customer_id == Customer.id)
            .where(Sale.customer_id.is_not(None), *scope)
            .group_by(Customer.id)
            .order_by(func.sum(Sale.total).desc())
            .limit(limit)
        ).all()
        return [
            {
                "customer_id": row[0],
                "name": row[1],
                "sales": int(row[2]),
                "total": _round(row[3]),
                "outstanding": _round(row[4]),
            }
            for row in rows
        ]

    # ---- Inventory report ----
    def inventory_report(self) -> dict:
        self._require_view()
        self._require_view()
        products = int(
            self.session.scalar(
                select(func.count())
                .select_from(Product)
                .where(Product.active.is_(True))
            )
            or 0
        )
        row = self.session.execute(
            select(
                func.coalesce(func.sum(Inventory.quantity), 0),
                func.coalesce(func.sum(Inventory.quantity * Product.cost_price), 0),
                func.coalesce(func.sum(Inventory.quantity * Product.selling_price), 0),
                func.count(Inventory.id),
            )
            .join(Product, Inventory.product_id == Product.id)
            .where(Product.active.is_(True))
        ).one()
        low_stock = int(
            self.session.scalar(
                select(func.count())
                .select_from(Inventory)
                .join(Product, Product.id == Inventory.product_id)
                .where(
                    Product.active.is_(True),
                    Inventory.quantity <= Product.minimum_stock,
                )
            )
            or 0
        )
        out_of_stock = int(
            self.session.scalar(
                select(func.count())
                .select_from(Inventory)
                .join(Product, Product.id == Inventory.product_id)
                .where(
                    Product.active.is_(True),
                    Inventory.quantity <= 0,
                )
            )
            or 0
        )
        return {
            "products": products,
            "lines": int(row[3]),
            "total_units": int(row[0]),
            "stock_value_cost": _round(row[1]),
            "stock_value_retail": _round(row[2]),
            "low_stock": low_stock,
            "out_of_stock": out_of_stock,
        }

    def stock_levels(self, low_only: bool = False, limit: int = 1000) -> list[dict]:
        self._require_view()
        self._require_view()
        rows = self.session.execute(
            select(Product, Inventory.quantity)
            .join(Inventory, Inventory.product_id == Product.id)
            .where(Product.active.is_(True))
            .order_by(Product.name.asc())
            .limit(limit)
        ).all()
        result = []
        for product, quantity in rows:
            quantity = int(quantity or 0)
            if low_only and quantity > int(product.minimum_stock or 0):
                continue
            result.append(
                {
                    "product_id": product.id,
                    "sku": product.sku,
                    "name": product.name,
                    "category": product.category.name if product.category else "-",
                    "quantity": quantity,
                    "minimum": int(product.minimum_stock or 0),
                    "reorder": int(product.reorder_quantity or 0),
                    "value_cost": _round(quantity * float(product.cost_price or 0)),
                    "value_retail": _round(quantity * float(product.selling_price or 0)),
                    "low": quantity <= int(product.minimum_stock or 0),
                }
            )
        return result

    def inventory_by_category(self) -> list[dict]:
        self._require_view()
        self._require_view()
        rows = self.session.execute(
            select(
                func.coalesce(Product.category_id, 0),
                func.count(func.distinct(Product.id)),
                func.coalesce(func.sum(Inventory.quantity), 0),
                func.coalesce(func.sum(Inventory.quantity * Product.cost_price), 0),
            )
            .join(Inventory, Inventory.product_id == Product.id)
            .where(Product.active.is_(True))
            .group_by(Product.category_id)
        ).all()
        result = []
        for category_id, products, units, value in rows:
            name = "Uncategorized"
            if category_id:
                from ..models.category import Category

                category = self.session.get(Category, category_id)
                if category is not None:
                    name = category.name
            result.append(
                {
                    "category": name,
                    "products": int(products),
                    "units": int(units),
                    "value": _round(value),
                }
            )
        return result

    def stock_movements(self, start=None, end=None, limit: int = 1000) -> list[dict]:
        self._require_view()
        self._require_view()
        start_dt, end_dt = self._range(start, end)
        rows = self.session.execute(
            select(InventoryMovement, Product.sku, Product.name)
            .join(Product, InventoryMovement.product_id == Product.id)
            .where(
                InventoryMovement.timestamp >= start_dt,
                InventoryMovement.timestamp <= end_dt,
            )
            .order_by(InventoryMovement.timestamp.desc())
            .limit(limit)
        ).all()
        return [
            {
                "timestamp": move.timestamp,
                "sku": sku,
                "name": name,
                "movement_type": MovementType(move.movement_type).value,
                "quantity": int(move.quantity),
                "reference": move.reference or "-",
                "reason": move.reason or "-",
            }
            for move, sku, name in rows
        ]

    # ---- Financial report ----
    def profit_loss(self, start=None, end=None) -> dict:
        self._require_view()
        self._require_view()
        sales = self.sales_report(start, end)
        refunds = self.refunds_total(start, end)
        expense_summary = ExpenseService(self.session).summary(*self._range(start, end))
        repairs = self.repair_report(start, end)
        net_profit = _round(
            sales["gross_profit"] - refunds - expense_summary["total"] + repairs["profit"]
        )
        return {
            "net_revenue": sales["net_revenue"],
            "tax": sales["tax"],
            "cogs": sales["cogs"],
            "gross_profit": sales["gross_profit"],
            "refunds": refunds,
            "expenses": _round(expense_summary["total"]),
            "expenses_by_category": expense_summary["by_category"],
            "repair_revenue": repairs["revenue"],
            "repair_profit": repairs["profit"],
            "net_profit": net_profit,
        }

    def receivables(self) -> dict:
        self._require_view()
        self._require_view()
        rows = self.session.execute(
            select(
                Customer.id,
                Customer.name,
                func.coalesce(func.sum(Sale.balance), 0),
                func.count(Sale.id),
            )
            .join(Sale, Sale.customer_id == Customer.id)
            .where(
                Sale.customer_id.is_not(None),
                Sale.status != SaleStatus.VOIDED,
                Sale.balance > 0,
            )
            .group_by(Customer.id)
            .having(func.coalesce(func.sum(Sale.balance), 0) > 0)
            .order_by(func.sum(Sale.balance).desc())
        ).all()
        return {
            "total": _round(sum(row[2] for row in rows)),
            "customers": [
                {
                    "customer_id": row[0],
                    "name": row[1],
                    "outstanding": _round(row[2]),
                    "invoices": int(row[3]),
                }
                for row in rows
            ],
        }

    def payables(self) -> dict:
        self._require_view()
        self._require_view()
        rows = self.session.execute(
            select(
                Supplier.id,
                Supplier.name,
                func.coalesce(func.sum(Purchase.balance), 0),
                func.count(Purchase.id),
            )
            .join(Purchase, Purchase.supplier_id == Supplier.id)
            .where(
                Purchase.supplier_id.is_not(None),
                Purchase.status != "VOIDED",
                Purchase.balance > 0,
            )
            .group_by(Supplier.id)
            .having(func.coalesce(func.sum(Purchase.balance), 0) > 0)
            .order_by(func.sum(Purchase.balance).desc())
        ).all()
        return {
            "total": _round(sum(row[2] for row in rows)),
            "suppliers": [
                {
                    "supplier_id": row[0],
                    "name": row[1],
                    "outstanding": _round(row[2]),
                    "orders": int(row[3]),
                }
                for row in rows
            ],
        }

    # ---- Customer report ----
    def customer_report(self, start=None, end=None) -> dict:
        self._require_view()
        self._require_view()
        scope = self._sale_scope(start, end)
        total_customers = int(
            self.session.scalar(select(func.count()).select_from(Customer)) or 0
        )
        active_customers = int(
            self.session.scalar(
                select(func.count()).select_from(Customer).where(Customer.active.is_(True))
            )
            or 0
        )
        buyers = int(
            self.session.scalar(
                select(func.count(func.distinct(Sale.customer_id))).where(
                    Sale.customer_id.is_not(None), *scope
                )
            )
            or 0
        )
        revenue = _round(
            self.session.scalar(
                select(func.coalesce(func.sum(Sale.total), 0)).where(*scope)
            )
        )
        return {
            "total_customers": total_customers,
            "active_customers": active_customers,
            "buyers_in_period": buyers,
            "revenue": revenue,
            "top_customers": self.top_customers(start, end),
        }

    # ---- Supplier report ----
    def supplier_report(self, start=None, end=None) -> dict:
        self._require_view()
        self._require_view()
        start_dt, end_dt = self._range(start, end)
        total_suppliers = int(
            self.session.scalar(select(func.count()).select_from(Supplier)) or 0
        )
        active_suppliers = int(
            self.session.scalar(
                select(func.count()).select_from(Supplier).where(Supplier.active.is_(True))
            )
            or 0
        )
        row = self.session.execute(
            select(
                func.count(Purchase.id),
                func.coalesce(func.sum(Purchase.total), 0),
                func.coalesce(func.sum(Purchase.paid), 0),
                func.coalesce(func.sum(Purchase.balance), 0),
            ).where(
                Purchase.purchase_date >= start_dt,
                Purchase.purchase_date <= end_dt,
                Purchase.status != "VOIDED",
            )
        ).one()
        top = self.session.execute(
            select(
                Supplier.id,
                Supplier.name,
                func.count(Purchase.id),
                func.coalesce(func.sum(Purchase.total), 0),
                func.coalesce(func.sum(Purchase.balance), 0),
            )
            .join(Purchase, Purchase.supplier_id == Supplier.id)
            .where(
                Purchase.supplier_id.is_not(None),
                Purchase.purchase_date >= start_dt,
                Purchase.purchase_date <= end_dt,
                Purchase.status != "VOIDED",
            )
            .group_by(Supplier.id)
            .order_by(func.sum(Purchase.total).desc())
            .limit(10)
        ).all()
        return {
            "total_suppliers": total_suppliers,
            "active_suppliers": active_suppliers,
            "purchase_count": int(row[0]),
            "purchase_total": _round(row[1]),
            "purchase_paid": _round(row[2]),
            "purchase_balance": _round(row[3]),
            "top_suppliers": [
                {
                    "supplier_id": s[0],
                    "name": s[1],
                    "orders": int(s[2]),
                    "total": _round(s[3]),
                    "outstanding": _round(s[4]),
                }
                for s in top
            ],
        }

    # ---- Repair report ----
    def repair_report(self, start=None, end=None) -> dict:
        self._require_view()
        self._require_view()
        start_dt, end_dt = self._range(start, end)
        repairs = list(
            self.session.scalars(
                select(Repair).where(
                    Repair.received_date >= start_dt, Repair.received_date <= end_dt
                )
            ).all()
        )
        by_status: dict[str, int] = {}
        for repair in repairs:
            status = RepairStatus(repair.status).value
            by_status[status] = by_status.get(status, 0) + 1

        delivered = list(
            self.session.scalars(
                select(Repair).where(
                    Repair.delivered_date.is_not(None),
                    Repair.delivered_date >= start_dt,
                    Repair.delivered_date <= end_dt,
                )
            ).all()
        )
        revenue = _round(sum(float(r.customer_charge or 0) for r in delivered))
        parts = _round(sum(float(r.parts_cost or 0) for r in delivered))
        other = _round(sum(float(r.other_costs or 0) for r in delivered))
        profit = _round(sum(float(r.profit or 0) for r in delivered))
        return {
            "total": len(repairs),
            "delivered": len(delivered),
            "pending": sum(
                count for status, count in by_status.items()
                if RepairStatus(status) not in {RepairStatus.DELIVERED, RepairStatus.CANCELLED}
            ),
            "by_status": by_status,
            "revenue": revenue,
            "parts_cost": parts,
            "other_costs": other,
            "profit": profit,
        }

    def repairs_detail(self, start=None, end=None, limit: int = 500) -> list[dict]:
        self._require_view()
        self._require_view()
        """Delivered repair tickets in a period (by delivery date)."""
        start_dt, end_dt = self._range(start, end)
        rows = list(
            self.session.scalars(
                select(Repair)
                .where(
                    Repair.delivered_date.is_not(None),
                    Repair.delivered_date >= start_dt,
                    Repair.delivered_date <= end_dt,
                )
                .order_by(Repair.delivered_date.desc())
                .limit(limit)
            ).all()
        )
        return [
            {
                "ticket_number": row.ticket_number,
                "device_name": row.device_name,
                "delivered_date": row.delivered_date,
                "customer_charge": _round(row.customer_charge),
                "parts_cost": _round(row.parts_cost),
                "profit": _round(row.profit),
            }
            for row in rows
        ]

    # ---- Cash position ----
    def cash_position(self) -> dict:
        self._require_view()
        register = CashRegisterService(self.session, self.current_user)
        current = register.current_session()
        if current is not None:
            return {
                "open": True,
                "opened_at": current.opened_at,
                "opened_cash": _round(current.opened_cash),
                "expected_closing": _round(register.expected_closing(current)),
            }
        return {"open": False}

    # ---- Dashboard KPIs ----
    def kpis(self) -> dict:
        self._require_view()
        today = datetime.now()
        start = datetime.combine(today.date(), time.min)
        end = datetime.combine(today.date(), time.max)
        sales = self.sales_report(start, end)
        try:
            expenses = ExpenseService(self.session, self.current_user).summary(start, end)["total"]
        except PermissionDeniedError:
            expenses = 0.0
        refunds = self.refunds_total(start, end)
        inventory = self.inventory_report()
        receivables = self.receivables()
        pending_repairs = int(
            self.session.scalar(
                select(func.count()).select_from(Repair).where(
                    Repair.status.in_(
                        [
                            RepairStatus.RECEIVED.value,
                            RepairStatus.DIAGNOSING.value,
                            RepairStatus.WAITING_FOR_PART.value,
                            RepairStatus.IN_REPAIR.value,
                            RepairStatus.READY.value,
                        ]
                    )
                )
            )
            or 0
        )
        expiring_warranties = int(
            self.session.scalar(
                select(func.count()).select_from(Warranty).where(
                    Warranty.status == "ACTIVE",
                    Warranty.warranty_end >= today.date(),
                    Warranty.warranty_end <= (today.date() + timedelta(days=30)),
                )
            )
            or 0
        )
        suppliers = int(
            self.session.scalar(select(func.count()).select_from(Supplier)) or 0
        )
        return {
            "today_sales": sales["sales_count"],
            "today_revenue": sales["net_revenue"],
            "today_profit": sales["gross_profit"],
            "today_expenses": _round(expenses),
            "today_refunds": refunds,
            "products": inventory["products"],
            "total_units": inventory["total_units"],
            "low_stock": inventory["low_stock"],
            "out_of_stock": inventory["out_of_stock"],
            "stock_value_cost": inventory["stock_value_cost"],
            "receivables": receivables["total"],
            "customers": int(
                self.session.scalar(select(func.count()).select_from(Customer)) or 0
            ),
            "suppliers": suppliers,
            "pending_repairs": pending_repairs,
            "expiring_warranties": expiring_warranties,
            "cash": self._cash_position_graceful(),
        }

    def _cash_position_graceful(self) -> dict:
        try:
            return self.cash_position()
        except PermissionDeniedError:
            return {"open": False}