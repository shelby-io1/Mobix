"""Dashboard page: live KPIs and charts, role-adaptive content."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from sqlalchemy import func, select

from ...core.database import create_session
from ...core.theme import is_dark_theme
from ...models.enums import RepairStatus
from ...models.repair import Repair, RepairPart
from ...services.report_service import ReportService
from ...services.settings_service import SettingsService
from ...utils.formatters import format_int, format_money
from ..components.cards import EmptyState, StatCard
from .base import BasePage

try:
    import pyqtgraph as pg
    PYQTGRAPH_AVAILABLE = True
except ImportError:  # pragma: no cover
    pg = None
    PYQTGRAPH_AVAILABLE = False

_PALETTE = ["#4f8cff", "#35c48d", "#f0a93b", "#e55a6f", "#9b6cff", "#2bb3c0"]

_CARD_COLORS = {
    "card_today_sales": "#4f8cff",
    "card_today_revenue": "#35c48d",
    "card_today_profit": "#9b6cff",
    "card_today_expenses": "#e55a6f",
    "card_low_stock": "#f0a93b",
    "card_receivables": "#2bb3c0",
    "card_register": "#4f8cff",
    "card_products": "#35c48d",
    "card_pending_repairs": "#e55a6f",
    "card_expiring_warranties": "#f0a93b",
    "card_my_pending": "#e55a6f",
    "card_delivered_today": "#35c48d",
    "card_avg_turnaround": "#9b6cff",
    "card_repair_revenue_month": "#4f8cff",
}


def _chart_colors() -> tuple[str, str]:
    """Return (background, foreground) colors for the active theme."""
    if is_dark_theme():
        return "#0f1620", "#d6dee8"
    return "#ffffff", "#3a4654"


def _role_name(user) -> str:
    if user is None or not user.role:
        return ""
    return user.role.name or ""


class DashboardPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Dashboard",
            "Real-time business overview, computed live from the database.",
            parent=parent,
            current_user=current_user,
        )
        self._role = _role_name(current_user)
        self._is_managerial = self._role in ("Owner", "Manager")
        self._is_cashier = self._role == "Cashier"
        self._is_technician = self._role == "Technician"

        # --- Stat cards ---
        self.card_today_sales = StatCard("Today's sales")
        self.card_today_revenue = StatCard("Today's revenue")
        self.card_today_profit = StatCard("Today's profit")
        self.card_today_expenses = StatCard("Today's expenses")
        self.card_low_stock = StatCard("Low stock")
        self.card_receivables = StatCard("Receivables")
        self.card_register = StatCard("Cash register")
        self.card_products = StatCard("Products / units")
        self.card_pending_repairs = StatCard("Pending repairs")
        self.card_expiring_warranties = StatCard("Expiring warranties")
        # Technician-specific cards
        self.card_my_pending = StatCard("My pending repairs")
        self.card_delivered_today = StatCard("Delivered today")
        self.card_avg_turnaround = StatCard("Avg turnaround")
        self.card_repair_revenue_month = StatCard("Repair revenue (month)")

        self._build_cards()
        self._build_charts()
        self._build_alerts()

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------
    def _add_card_row(self, cards: list[StatCard]) -> None:
        row = QHBoxLayout()
        row.setSpacing(16)
        for card in cards:
            row.addWidget(card, 1)
        self.content_layout.addLayout(row)

    def _build_cards(self) -> None:
        if self._is_technician:
            self._add_card_row([
                self.card_my_pending, self.card_delivered_today,
                self.card_avg_turnaround, self.card_repair_revenue_month,
            ])
            self._add_card_row([self.card_pending_repairs, self.card_expiring_warranties])
        elif self._is_cashier:
            self._add_card_row([
                self.card_today_sales, self.card_today_revenue, self.card_register,
            ])
            self._add_card_row([self.card_low_stock, self.card_receivables])
        else:  # Owner / Manager
            self._add_card_row([
                self.card_today_sales, self.card_today_revenue,
                self.card_today_profit, self.card_today_expenses,
            ])
            self._add_card_row([
                self.card_low_stock, self.card_receivables,
                self.card_register, self.card_products,
            ])

    def _build_charts(self) -> None:
        self._chart_widgets: list[QWidget] = []
        if not PYQTGRAPH_AVAILABLE:
            note = EmptyState(
                "Charts unavailable",
                "Install pyqtgraph (pip install pyqtgraph) to enable dashboard charts.",
            )
            self.content_layout.addWidget(note)
            self._chart_widgets.append(note)
            return

        self.trend_plot, self.trend_label = self._make_chart("Sales trend — this week")
        self.products_plot, self.products_label = self._make_chart("Top products (revenue)")
        self.categories_plot, self.categories_label = self._make_chart("Sales by category")
        self.payments_plot, self.payments_label = self._make_chart("Sales by payment method")
        self.monthly_plot, self.monthly_label = self._make_chart("Sales trend — this year (monthly)")

        # Technician-specific charts
        self.tech_status_plot, self.tech_status_label = self._make_chart("My repairs by status")
        self.tech_timeline_plot, self.tech_timeline_label = self._make_chart("Repairs received vs delivered (30 days)")
        self.tech_parts_plot, self.tech_parts_label = self._make_chart("Parts used this month")
        self.tech_profit_plot, self.tech_profit_label = self._make_chart("My repair profit (30 days)")

        # Owner/Manager: all 5 charts
        # Cashier: 3 charts (weekly trend, top products, payment methods)
        # Technician: 4 charts (status breakdown, timeline, parts, profit)
        if self._is_technician:
            for label, plot in (
                (self.tech_status_label, self.tech_status_plot),
                (self.tech_timeline_label, self.tech_timeline_plot),
                (self.tech_parts_label, self.tech_parts_plot),
                (self.tech_profit_label, self.tech_profit_plot),
            ):
                frame = self._chart_frame(label, plot)
                self.content_layout.addWidget(frame)
                self._chart_widgets.append(frame)
        elif self._is_cashier:
            for label, plot in (
                (self.trend_label, self.trend_plot),
                (self.products_label, self.products_plot),
                (self.payments_label, self.payments_plot),
            ):
                frame = self._chart_frame(label, plot)
                self.content_layout.addWidget(frame)
                self._chart_widgets.append(frame)
        else:
            for label, plot in (
                (self.trend_label, self.trend_plot),
                (self.products_label, self.products_plot),
                (self.categories_label, self.categories_plot),
                (self.payments_label, self.payments_plot),
                (self.monthly_label, self.monthly_plot),
            ):
                frame = self._chart_frame(label, plot)
                self.content_layout.addWidget(frame)
                self._chart_widgets.append(frame)

    def _build_alerts(self) -> None:
        self.alert_title = QLabel()
        self.alert_title.setObjectName("emptyTitle")
        self.alert_title.setWordWrap(True)
        self.alert_msg = QLabel()
        self.alert_msg.setObjectName("emptyMessage")
        self.alert_msg.setWordWrap(True)
        self.alert_host = QWidget()
        alert_layout = QVBoxLayout(self.alert_host)
        alert_layout.setContentsMargins(16, 12, 16, 12)
        alert_layout.setSpacing(4)
        alert_layout.addWidget(self.alert_title)
        alert_layout.addWidget(self.alert_msg)
        self.alert_host.hide()
        self.content_layout.addWidget(self.alert_host)

    # ---- Chart helpers ----
    def _make_chart(self, title: str):
        label = QLabel(title)
        label.setObjectName("cardTitle")
        plot = pg.PlotWidget()
        plot.setFixedHeight(230)
        return plot, label

    def _chart_frame(self, label: QLabel, plot) -> QWidget:
        frame = QWidget()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(label)
        layout.addWidget(plot)
        return frame

    def _style_plot(self, plot):
        bg, fg = _chart_colors()
        plot.setBackground(bg)
        plot.showGrid(x=True, y=True, alpha=0.15)
        for axis_name in ("left", "bottom"):
            axis = plot.getAxis(axis_name)
            axis.setPen(fg)
            axis.setTextPen(fg)

    def _bar(self, plot, x, heights, labels=None):
        self._style_plot(plot)
        plot.clear()
        if not heights:
            plot.setLabel("bottom", "No data yet")
            return
        width = 0.6
        if labels:
            plot.getAxis("bottom").setTicks(
                [list(zip(range(len(labels)), labels))]
            )
        colors = [_PALETTE[i % len(_PALETTE)] for i in range(len(heights))]
        plot.addItem(
            pg.BarGraphItem(
                x=range(len(heights)),
                height=list(heights),
                width=width,
                brushes=colors,
                pens=None,
            )
        )

    # ---- Data ----
    def _refresh(self) -> None:
        session = create_session()
        try:
            service = ReportService(session, self.current_user)
            settings_svc = SettingsService(session, self.current_user)
            symbol = settings_svc.get("currency_symbol", "Rs.")
            colorful = settings_svc.get_bool("colorful_cards")
            k = service.kpis()

            # --- Apply card accent colors ---
            for attr_name, color in _CARD_COLORS.items():
                card = getattr(self, attr_name, None)
                if card:
                    card.set_accent_color(color if colorful else None)

            # --- Common cards (all roles) ---
            self.card_low_stock.set_value(format_int(k["low_stock"]))
            if k["low_stock"] > 0:
                self.alert_host.show()
                self.alert_title.setText(
                    f"{k['low_stock']} product(s) below minimum stock"
                )
                self.alert_msg.setText(
                    "Review the Stock page and restock soon. "
                    f"{k['out_of_stock']} product(s) are out of stock."
                )
            else:
                self.alert_host.hide()

            # --- Role-specific cards ---
            if self._is_technician:
                tech_id = self.current_user.id if self.current_user else None
                today_start = datetime.combine(date.today(), time.min)
                today_end = datetime.combine(date.today(), time.max)
                month_start = datetime.combine(date.today().replace(day=1), time.min)

                # My pending repairs
                my_pending = int(session.scalar(
                    select(func.count()).select_from(Repair).where(
                        Repair.technician_id == tech_id,
                        Repair.status.in_([
                            RepairStatus.RECEIVED.value,
                            RepairStatus.DIAGNOSING.value,
                            RepairStatus.WAITING_FOR_PART.value,
                            RepairStatus.IN_REPAIR.value,
                            RepairStatus.READY.value,
                        ]),
                    )
                ) or 0)
                self.card_my_pending.set_value(format_int(my_pending))

                # Delivered today (by this technician)
                delivered_today = int(session.scalar(
                    select(func.count()).select_from(Repair).where(
                        Repair.technician_id == tech_id,
                        Repair.delivered_date >= today_start,
                        Repair.delivered_date <= today_end,
                    )
                ) or 0)
                self.card_delivered_today.set_value(format_int(delivered_today))

                # Avg turnaround (days) for delivered repairs
                from sqlalchemy import Float
                avg_days = session.scalar(
                    select(func.avg(
                        func.julianday(Repair.delivered_date) - func.julianday(Repair.received_date)
                    )).where(
                        Repair.technician_id == tech_id,
                        Repair.delivered_date.is_not(None),
                    )
                )
                self.card_avg_turnaround.set_value(
                    f"{avg_days:.1f} days" if avg_days else "—"
                )

                # Repair revenue this month
                month_revenue = float(session.scalar(
                    select(func.coalesce(func.sum(Repair.customer_charge), 0)).where(
                        Repair.technician_id == tech_id,
                        Repair.delivered_date >= month_start,
                        Repair.delivered_date.is_not(None),
                    )
                ) or 0)
                self.card_repair_revenue_month.set_value(format_money(month_revenue, symbol))

                self.card_pending_repairs.set_value(format_int(k["pending_repairs"]))
                self.card_expiring_warranties.set_value(format_int(k["expiring_warranties"]))
            elif self._is_cashier:
                self.card_today_sales.set_value(format_int(k["today_sales"]))
                self.card_today_revenue.set_value(format_money(k["today_revenue"], symbol))
                register = k["cash"]
                if register["open"]:
                    self.card_register.set_value(
                        format_money(register["expected_closing"], symbol)
                    )
                    self.card_register.set_caption("Register open — expected closing")
                else:
                    self.card_register.set_value("Closed")
                    self.card_register.set_caption("No open register")
                self.card_low_stock.set_value(format_int(k["low_stock"]))
                self.card_receivables.set_value(format_money(k["receivables"], symbol))
            else:  # Owner / Manager
                self.card_today_sales.set_value(format_int(k["today_sales"]))
                self.card_today_revenue.set_value(format_money(k["today_revenue"], symbol))
                self.card_today_profit.set_value(format_money(k["today_profit"], symbol))
                self.card_today_expenses.set_value(format_money(k["today_expenses"], symbol))
                self.card_receivables.set_value(format_money(k["receivables"], symbol))
                register = k["cash"]
                if register["open"]:
                    self.card_register.set_value(
                        format_money(register["expected_closing"], symbol)
                    )
                    self.card_register.set_caption("Register open — expected closing")
                else:
                    self.card_register.set_value("Closed")
                    self.card_register.set_caption("No open register")
                self.card_products.set_value(
                    f"{format_int(k['products'])} / {format_int(k['total_units'])}"
                )

            if PYQTGRAPH_AVAILABLE:
                if self._is_technician:
                    self._render_technician_charts(session, symbol)
                else:
                    self._render_charts(service, symbol)
        finally:
            session.close()

    def _render_charts(self, service: ReportService, symbol: str) -> None:
        today = date.today()
        bg, fg = _chart_colors()

        # ---- Weekly trend (last 7 days) ----
        week_start = today - timedelta(days=6)
        start = datetime.combine(week_start, time.min)
        end = datetime.combine(today, time.max)
        days = [week_start + timedelta(days=i) for i in range(7)]
        labels = [day.strftime("%a") for day in days]

        by_day = {
            row["date"]: row
            for row in service.sales_by_day(start, end)
        }
        revenue = []
        profit = []
        for day in days:
            row = by_day.get(day.strftime("%Y-%m-%d"))
            revenue.append(row["revenue"] if row else 0.0)
            profit.append(row["profit"] if row else 0.0)

        self._style_plot(self.trend_plot)
        self.trend_plot.clear()
        self.trend_plot.getAxis("bottom").setTicks([list(zip(range(len(labels)), labels))])
        has_data = any(v != 0 for v in revenue) or any(v != 0 for v in profit)
        if has_data:
            legend = self.trend_plot.addLegend(offset=(10, 10))
            legend.anchor(itemPos=(0, 0), parentPos=(0, 0), offset=(10, 10))
            for text in legend.items:
                text[1].setText(fg)
            x = list(range(len(labels)))
            self.trend_plot.plot(
                x, revenue, pen=pg.mkPen("#4f8cff", width=2),
                symbol="o", symbolSize=5, symbolBrush="#4f8cff", name="Revenue",
            )
            self.trend_plot.plot(
                x, profit, pen=pg.mkPen("#35c48d", width=2),
                symbol="o", symbolSize=5, symbolBrush="#35c48d", name="Profit",
            )
            y_axis = self.trend_plot.getAxis("left")
            y_axis.setLabel("Amount", suffix=f" ({symbol})")
        else:
            self.trend_plot.setLabel("bottom", "No sales this week")

        # ---- Monthly trend (this year) ----
        if self._is_managerial:
            year_start = today.replace(month=1, day=1)
            ym_start = datetime.combine(year_start, time.min)
            ym_end = datetime.combine(today, time.max)
            monthly_days = service.sales_by_day(ym_start, ym_end)
            by_month = {}
            for row in monthly_days:
                d = datetime.strptime(row["date"], "%Y-%m-%d").date()
                key = f"{d.year}-{d.month:02d}"
                if key not in by_month:
                    by_month[key] = {"revenue": 0.0, "profit": 0.0}
                by_month[key]["revenue"] += row["revenue"]
                by_month[key]["profit"] += row["profit"]
            month_labels = [today.replace(month=m, day=1).strftime("%b") for m in range(1, today.month + 1)]
            m_revenue = [by_month.get(f"{today.year}-{m:02d}", {}).get("revenue", 0.0) for m in range(1, today.month + 1)]
            m_profit = [by_month.get(f"{today.year}-{m:02d}", {}).get("profit", 0.0) for m in range(1, today.month + 1)]

            self._style_plot(self.monthly_plot)
            self.monthly_plot.clear()
            self.monthly_plot.getAxis("bottom").setTicks([list(zip(range(len(month_labels)), month_labels))])
            m_has_data = any(v != 0 for v in m_revenue) or any(v != 0 for v in m_profit)
            if m_has_data:
                legend_m = self.monthly_plot.addLegend(offset=(10, 10))
                legend_m.anchor(itemPos=(0, 0), parentPos=(0, 0), offset=(10, 10))
                for text in legend_m.items:
                    text[1].setText(fg)
                mx = list(range(len(month_labels)))
                self.monthly_plot.plot(
                    mx, m_revenue, pen=pg.mkPen("#4f8cff", width=2),
                    symbol="o", symbolSize=5, symbolBrush="#4f8cff", name="Revenue",
                )
                self.monthly_plot.plot(
                    mx, m_profit, pen=pg.mkPen("#35c48d", width=2),
                    symbol="o", symbolSize=5, symbolBrush="#35c48d", name="Profit",
                )
                ym_axis = self.monthly_plot.getAxis("left")
                ym_axis.setLabel("Amount", suffix=f" ({symbol})")
            else:
                self.monthly_plot.setLabel("bottom", "No sales this year")

        # ---- Other charts ----
        top = service.sales_by_product(start, end, limit=6)
        names = [row["name"][:16] for row in top]
        values = [row["revenue"] for row in top]
        self._bar(self.products_plot, range(len(values)), values, names)
        if not values:
            self.products_plot.setLabel("bottom", "No product sales yet")

        if self._is_managerial:
            categories = service.sales_by_category(start, end)[:8]
            self._bar(
                self.categories_plot,
                range(len(categories)),
                [row["revenue"] for row in categories],
                [row["category"][:14] for row in categories],
            )
            if not categories:
                self.categories_plot.setLabel("bottom", "No category sales yet")

        payments = service.sales_by_payment_method(start, end)
        labels_p = [row["method"].replace("_", " ").title() for row in payments]
        self._bar(
            self.payments_plot,
            range(len(payments)),
            [row["amount"] for row in payments],
            labels_p,
        )
        if not payments:
            self.payments_plot.setLabel("bottom", "No payments yet")

    def _render_technician_charts(self, session, symbol: str) -> None:
        today = date.today()
        tech_id = self.current_user.id if self.current_user else None
        bg, fg = _chart_colors()

        # ---- 1. My repairs by status (bar chart) ----
        status_counts: dict[str, int] = {}
        for status in RepairStatus:
            if status in (RepairStatus.DELIVERED, RepairStatus.CANCELLED):
                continue
            count = int(session.scalar(
                select(func.count()).select_from(Repair).where(
                    Repair.technician_id == tech_id,
                    Repair.status == status.value,
                )
            ) or 0)
            if count > 0:
                status_counts[status.value] = count
        status_labels = [s.replace("_", " ").title()[:14] for s in status_counts]
        status_values = list(status_counts.values())
        self._bar(self.tech_status_plot, range(len(status_values)), status_values, status_labels)
        if not status_values:
            self.tech_status_plot.setLabel("bottom", "No pending repairs")

        # ---- 2. Repairs received vs delivered (30-day line chart) ----
        days_30 = [today - timedelta(days=i) for i in range(29, -1, -1)]
        day_labels = [d.strftime("%d %b") for d in days_30]
        received_by_day: dict[str, int] = {}
        delivered_by_day: dict[str, int] = {}
        for d in days_30:
            ds = d.strftime("%Y-%m-%d")
            d_start = datetime.combine(d, time.min)
            d_end = datetime.combine(d, time.max)
            received_by_day[ds] = int(session.scalar(
                select(func.count()).select_from(Repair).where(
                    Repair.technician_id == tech_id,
                    Repair.received_date >= d_start,
                    Repair.received_date <= d_end,
                )
            ) or 0)
            delivered_by_day[ds] = int(session.scalar(
                select(func.count()).select_from(Repair).where(
                    Repair.technician_id == tech_id,
                    Repair.delivered_date >= d_start,
                    Repair.delivered_date <= d_end,
                )
            ) or 0)
        r_vals = [received_by_day[d.strftime("%Y-%m-%d")] for d in days_30]
        d_vals = [delivered_by_day[d.strftime("%Y-%m-%d")] for d in days_30]
        self._style_plot(self.tech_timeline_plot)
        self.tech_timeline_plot.clear()
        thin_labels = [day_labels[i] for i in range(0, len(day_labels), 5)]
        self.tech_timeline_plot.getAxis("bottom").setTicks(
            [list(zip(range(0, len(day_labels), 5), thin_labels))]
        )
        has_tl = any(v > 0 for v in r_vals) or any(v > 0 for v in d_vals)
        if has_tl:
            legend = self.tech_timeline_plot.addLegend(offset=(10, 10))
            legend.anchor(itemPos=(0, 0), parentPos=(0, 0), offset=(10, 10))
            for text in legend.items:
                text[1].setText(fg)
            x = list(range(len(day_labels)))
            self.tech_timeline_plot.plot(
                x, r_vals, pen=pg.mkPen("#4f8cff", width=2),
                symbol="o", symbolSize=3, symbolBrush="#4f8cff", name="Received",
            )
            self.tech_timeline_plot.plot(
                x, d_vals, pen=pg.mkPen("#35c48d", width=2),
                symbol="o", symbolSize=3, symbolBrush="#35c48d", name="Delivered",
            )
            self.tech_timeline_plot.setLabel("left", "Tickets")
        else:
            self.tech_timeline_plot.setLabel("bottom", "No repairs in the last 30 days")

        # ---- 3. Parts used this month (bar chart) ----
        month_start = datetime.combine(today.replace(day=1), time.min)
        parts_rows = session.execute(
            select(
                RepairPart.product_id,
                func.sum(RepairPart.quantity).label("total_qty"),
            )
            .join(Repair, Repair.id == RepairPart.repair_id)
            .where(
                Repair.technician_id == tech_id,
                Repair.received_date >= month_start,
            )
            .group_by(RepairPart.product_id)
            .order_by(func.sum(RepairPart.quantity).desc())
            .limit(8)
        ).all()
        from ...models.product import Product
        part_names = []
        part_qtys = []
        for row in parts_rows:
            product = session.get(Product, row.product_id)
            name = product.name[:14] if product else f"#{row.product_id}"
            part_names.append(name)
            part_qtys.append(int(row.total_qty))
        self._bar(self.tech_parts_plot, range(len(part_qtys)), part_qtys, part_names)
        if not part_qtys:
            self.tech_parts_plot.setLabel("bottom", "No parts used this month")

        # ---- 4. My repair profit (30-day bar chart) ----
        profit_by_day: dict[str, float] = {}
        delivered_repairs = list(session.scalars(
            select(Repair).where(
                Repair.technician_id == tech_id,
                Repair.delivered_date >= datetime.combine(today - timedelta(days=29), time.min),
                Repair.delivered_date.is_not(None),
            )
        ).all())
        for r in delivered_repairs:
            if r.delivered_date:
                ds = r.delivered_date.strftime("%Y-%m-%d")
                profit_by_day[ds] = profit_by_day.get(ds, 0.0) + float(r.profit or 0)
        p_vals = [profit_by_day.get(d.strftime("%Y-%m-%d"), 0.0) for d in days_30]
        self._bar(self.tech_profit_plot, range(len(p_vals)), p_vals,
                  [day_labels[i] for i in range(0, len(day_labels), 5)])
        self.tech_profit_plot.getAxis("bottom").setTicks(
            [list(zip(range(0, len(day_labels), 5), [day_labels[i] for i in range(0, len(day_labels), 5)]))]
        )
        if not any(v > 0 for v in p_vals):
            self.tech_profit_plot.setLabel("bottom", "No profit data in the last 30 days")
        else:
            self.tech_profit_plot.setLabel("left", suffix=f"({symbol})", text="Profit")

    def on_show(self) -> None:
        self._refresh()
