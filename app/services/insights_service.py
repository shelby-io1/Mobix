"""Insights service: offline retail intelligence.

Computed entirely from local data — reorder suggestions driven by demand,
slow movers, product trends and customer insights. No external services.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select

from ..core.exceptions import PermissionDeniedError
from ..models.customer import Customer
from ..models.inventory import Inventory
from ..models.notification import Notification
from ..models.product import Product
from ..models.sale import Sale
from ..models.sale_item import SaleItem
from .base import ServiceBase
from .settings_service import SettingsService


def _round(value: float) -> float:
    return round(float(value or 0), 2)


def _ceil_int(value: float) -> int:
    return int(math.ceil(value)) if value > 0 else 0


class InsightsService(ServiceBase):
    """Analytics that turn raw transactions into actionable suggestions."""

    def _require_view(self) -> None:
        if self.current_user is None:
            return
        if not self.has_permission("REPORTS_VIEW"):
            raise PermissionDeniedError(
                "You do not have permission to view insights (REPORTS_VIEW)."
            )

    # ---- Raw data ----------------------------------------------------------
    def _on_hand(self) -> dict[int, int]:
        rows = self.session.execute(
            select(Inventory.product_id, Inventory.quantity)
        ).all()
        return {product_id: int(quantity or 0) for product_id, quantity in rows}

    def _sold_quantities(self, start: datetime, end: datetime) -> dict[int, int]:
        rows = self.session.execute(
            select(SaleItem.product_id, func.sum(SaleItem.quantity))
            .join(Sale, SaleItem.sale_id == Sale.id)
            .where(Sale.status != "VOIDED", Sale.sale_date >= start, Sale.sale_date <= end)
            .group_by(SaleItem.product_id)
        ).all()
        return {product_id: int(quantity or 0) for product_id, quantity in rows}

    def _active_products(self) -> list[Product]:
        return list(
            self.session.scalars(
                select(Product)
                .join(Inventory, Inventory.product_id == Product.id)
                .where(Product.active.is_(True))
                .order_by(Product.name.asc())
            ).all()
        )

    def _product_category(self, product: Product) -> str:
        return product.category.name if product.category else "-"

    # ---- Reorder suggestions ------------------------------------------------
    def reorder_suggestions(
        self, lookback_days: int = 30, stock_days_threshold: int = 14
    ) -> list[dict]:
        """Products that need restocking, ranked by urgency.

        Demand is the average daily units sold over ``lookback_days``. A
        product needs restocking when its stock on hand is at or below the
        higher of its minimum stock or seven days of demand, or when its
        stock would run out within ``stock_days_threshold`` days.
        """
        self._require_view()
        on_hand = self._on_hand()
        start = datetime.combine(date.today() - timedelta(days=max(lookback_days, 1)), time.min)
        sold = self._sold_quantities(start, datetime.combine(date.today(), time.max))
        suggestions: list[dict] = []

        for product in self._active_products():
            stock = on_hand.get(product.id, 0)
            daily_demand = sold.get(product.id, 0) / max(lookback_days, 1)
            minimum = int(product.minimum_stock or 0)
            days_of_stock = None
            if daily_demand > 0:
                days_of_stock = stock / daily_demand

            reorder_point = max(minimum, _ceil_int(daily_demand * 7))
            if stock <= reorder_point:
                reason = "below minimum stock" if stock <= minimum else "low stock vs demand"
            elif days_of_stock is not None and days_of_stock <= stock_days_threshold:
                reason = "stock will run out within days"
            else:
                continue

            target = _ceil_int(daily_demand * 14)
            suggested_qty = max(int(product.reorder_quantity or 0), target - stock)
            suggested_qty = max(suggested_qty, 1)
            suggestions.append(
                {
                    "product_id": product.id,
                    "sku": product.sku,
                    "name": product.name,
                    "category": self._product_category(product),
                    "on_hand": stock,
                    "minimum": minimum,
                    "daily_demand": _round(daily_demand),
                    "days_of_stock": None if days_of_stock is None else _round(days_of_stock),
                    "suggested_qty": suggested_qty,
                    "reason": reason,
                }
            )

        def _urgency(row: dict) -> float:
            if row["days_of_stock"] is None:
                return -row["minimum"]
            return row["days_of_stock"]

        return sorted(suggestions, key=_urgency)

    # ---- Slow movers ---------------------------------------------------------
    def slow_movers(self, days: int = 90) -> list[dict]:
        """In-stock products with no sales in the last ``days``, by stock value."""
        self._require_view()
        on_hand = self._on_hand()
        cutoff = datetime.combine(date.today() - timedelta(days=max(days, 1)), time.min)

        last_sale = dict(
            self.session.execute(
                select(SaleItem.product_id, func.max(Sale.sale_date))
                .join(Sale, SaleItem.sale_id == Sale.id)
                .where(Sale.status != "VOIDED")
                .group_by(SaleItem.product_id)
            ).all()
        )
        recent = set(
            self.session.scalars(
                select(SaleItem.product_id)
                .join(Sale, SaleItem.sale_id == Sale.id)
                .where(Sale.status != "VOIDED", Sale.sale_date >= cutoff)
            ).all()
        )

        rows: list[dict] = []
        for product in self._active_products():
            stock = on_hand.get(product.id, 0)
            if stock <= 0 or product.id in recent:
                continue
            rows.append(
                {
                    "product_id": product.id,
                    "sku": product.sku,
                    "name": product.name,
                    "category": self._product_category(product),
                    "on_hand": stock,
                    "stock_value": _round(stock * float(product.cost_price or 0)),
                    "last_sold": last_sale.get(product.id),
                }
            )
        return sorted(rows, key=lambda row: row["stock_value"], reverse=True)

    # ---- Product trends -------------------------------------------------------
    def top_products(self, days: int = 30, limit: int = 10) -> list[dict]:
        """Best sellers in the period with a trend versus the previous period."""
        self._require_view()
        today = date.today()
        current_start = datetime.combine(today - timedelta(days=days - 1), time.min)
        current_end = datetime.combine(today, time.max)
        previous_end = current_start - timedelta(microseconds=1)
        previous_start = datetime.combine(
            previous_end.date() - timedelta(days=days - 1), time.min
        )

        current = self._sold_quantities(current_start, current_end)
        previous = self._sold_quantities(previous_start, previous_end)

        rows: list[dict] = []
        for product in self._active_products():
            qty = current.get(product.id, 0)
            if qty <= 0:
                continue
            old = previous.get(product.id, 0)
            change = ((qty - old) / old) * 100 if old else None
            rows.append(
                {
                    "product_id": product.id,
                    "sku": product.sku,
                    "name": product.name,
                    "category": self._product_category(product),
                    "qty": qty,
                    "prev_qty": old,
                    "change_pct": None if change is None else _round(change),
                    "revenue": _round(
                        qty * float(product.selling_price or 0)
                    ),
                }
            )
        return sorted(rows, key=lambda row: row["revenue"], reverse=True)[:limit]

    # ---- Customer insights -----------------------------------------------------
    def customer_insights(self, at_risk_days: int = 60) -> dict:
        """Repeat rate, average order value and customers who stopped buying."""
        self._require_view()
        total_customers = int(
            self.session.scalar(select(func.count()).select_from(Customer)) or 0
        )
        rows = self.session.execute(
            select(Customer.id, Customer.name, Customer.phone, func.count(Sale.id))
            .join(Sale, Sale.customer_id == Customer.id)
            .where(Sale.status != "VOIDED")
            .group_by(Customer.id)
        ).all()
        buyers = [row for row in rows if row[3] and row[3] > 0]
        repeat = [row for row in buyers if row[3] >= 2]
        repeat_rate = (len(repeat) / len(buyers) * 100) if buyers else 0.0

        avg_order = self.session.scalar(
            select(func.coalesce(func.avg(Sale.total), 0)).where(Sale.status != "VOIDED")
        )
        sales_count = self.session.scalar(
            select(func.count()).select_from(Sale).where(Sale.status != "VOIDED")
        )

        at_risk_cutoff = datetime.combine(
            date.today() - timedelta(days=max(at_risk_days, 1)), time.min
        )
        at_risk: list[dict] = []
        for customer_id, name, phone, count in buyers:
            last = self.session.scalar(
                select(func.max(Sale.sale_date)).where(
                    Sale.customer_id == customer_id,
                    Sale.status != "VOIDED",
                )
            )
            if last is None or last < at_risk_cutoff:
                at_risk.append(
                    {
                        "customer_id": customer_id,
                        "name": name,
                        "phone": phone or "-",
                        "purchases": int(count),
                        "last_purchase": last,
                    }
                )
        at_risk.sort(key=lambda row: (row["last_purchase"] or datetime.min))

        all_customers: list[dict] = []
        all_rows = self.session.execute(
            select(Customer.id, Customer.name, Customer.phone)
            .order_by(Customer.name.asc())
        ).all()
        for cid, name, phone in all_rows:
            purchase_count = self.session.scalar(
                select(func.count(Sale.id)).where(
                    Sale.customer_id == cid, Sale.status != "VOIDED"
                )
            ) or 0
            last = self.session.scalar(
                select(func.max(Sale.sale_date)).where(
                    Sale.customer_id == cid, Sale.status != "VOIDED"
                )
            )
            all_customers.append(
                {
                    "customer_id": cid,
                    "name": name,
                    "phone": phone or "-",
                    "purchases": int(purchase_count),
                    "last_purchase": last,
                }
            )
        all_customers.sort(key=lambda row: row["name"].lower())

        return {
            "total_customers": total_customers,
            "buyers": len(buyers),
            "repeat_customers": len(repeat),
            "repeat_rate": _round(repeat_rate),
            "average_order_value": _round(float(avg_order or 0)),
            "sales_count": int(sales_count or 0),
            "all_customers": all_customers,
            "at_risk_customers": at_risk,
        }

    # ---- Smart alerts -----------------------------------------------------------
    def generate_smart_alerts(self) -> list[Notification]:
        """Create notifications for restock needs and slow movers.

        Respects the ``low_stock_alert`` preference and skips alerts that
        already exist as unread, so running this repeatedly is safe.
        """
        self._require_view()
        settings = SettingsService(self.session, self.current_user)
        created: list[Notification] = []

        def _dedupe(notification_type: str, title: str) -> bool:
            stmt = select(Notification.id).where(
                Notification.notification_type == notification_type,
                Notification.title == title,
                Notification.is_read.is_(False),
            )
            return self.session.scalar(stmt) is not None

        if settings.get_bool("low_stock_alert", True):
            for row in self.reorder_suggestions():
                title = f"Restock: {row['name']}"
                if _dedupe("REORDER", title):
                    continue
                details = (
                    f"Only {row['on_hand']} left; "
                    f"suggested order quantity {row['suggested_qty']}. "
                    f"{row['reason'].capitalize()}."
                )
                created.append(
                    Notification(
                        user_id=self.current_user.id if self.current_user else None,
                        notification_type="REORDER",
                        title=title,
                        message=details,
                    )
                )

        for row in self.slow_movers():
            title = f"Slow mover: {row['name']}"
            if _dedupe("SLOW_MOVER", title):
                continue
            created.append(
                Notification(
                    user_id=self.current_user.id if self.current_user else None,
                    notification_type="SLOW_MOVER",
                    title=title,
                    message=(
                        f"No sales in the last 90 days; {row['on_hand']} units "
                        f"on hand (value {row['stock_value']:.2f})."
                    ),
                )
            )

        if created:
            self.session.add_all(created)
            self.session.flush()
        return created
