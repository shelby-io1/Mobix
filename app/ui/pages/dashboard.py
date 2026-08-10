"""Dashboard page: live KPIs and charts, all computed from the database."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ...core.database import create_session
from ...core.theme import is_dark_theme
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


def _chart_colors() -> tuple[str, str]:
    """Return (background, foreground) colors for the active theme."""
    if is_dark_theme():
        return "#0f1620", "#d6dee8"
    return "#ffffff", "#3a4654"


class DashboardPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Dashboard",
            "Real-time business overview, computed live from the database.",
            parent=parent,
            current_user=current_user,
        )

        self.card_today_sales = StatCard("Today's sales")
        self.card_today_revenue = StatCard("Today's revenue")
        self.card_today_profit = StatCard("Today's profit")
        self.card_today_expenses = StatCard("Today's expenses")
        self.card_low_stock = StatCard("Low stock")
        self.card_receivables = StatCard("Receivables")
        self.card_register = StatCard("Cash register")
        self.card_products = StatCard("Products / units")
        for group in (
            (
                self.card_today_sales,
                self.card_today_revenue,
                self.card_today_profit,
                self.card_today_expenses,
            ),
            (
                self.card_low_stock,
                self.card_receivables,
                self.card_register,
                self.card_products,
            ),
        ):
            row = QHBoxLayout()
            row.setSpacing(16)
            for card in group:
                row.addWidget(card, 1)
            self.content_layout.addLayout(row)

        if PYQTGRAPH_AVAILABLE:
            self.trend_plot, self.trend_label = self._make_chart(
                "Sales trend — last 14 days"
            )
            self.products_plot, self.products_label = self._make_chart(
                "Top products (revenue)"
            )
            self.categories_plot, self.categories_label = self._make_chart(
                "Sales by category"
            )
            self.payments_plot, self.payments_label = self._make_chart(
                "Sales by payment method"
            )
            self.content_layout.addWidget(
                self._chart_frame(self.trend_label, self.trend_plot)
            )
            self.content_layout.addWidget(
                self._chart_frame(self.products_label, self.products_plot)
            )
            self.content_layout.addWidget(
                self._chart_frame(self.categories_label, self.categories_plot)
            )
            self.content_layout.addWidget(
                self._chart_frame(self.payments_label, self.payments_plot)
            )
        else:
            note = EmptyState(
                "Charts unavailable",
                "Install pyqtgraph (pip install pyqtgraph) to enable dashboard charts.",
            )
            self.content_layout.addWidget(note)

        self.alert_host = EmptyState("No alerts", "All good — no alerts right now.")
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
            symbol = SettingsService(session, self.current_user).get("currency_symbol", "Rs.")
            k = service.kpis()

            self.card_today_sales.set_value(format_int(k["today_sales"]))
            self.card_today_revenue.set_value(format_money(k["today_revenue"], symbol))
            self.card_today_profit.set_value(format_money(k["today_profit"], symbol))
            self.card_today_expenses.set_value(format_money(k["today_expenses"], symbol))
            self.card_low_stock.set_value(format_int(k["low_stock"]))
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

            if k["low_stock"] > 0:
                self.alert_host.show()
                self.alert_host.title_label.setText(
                    f"{k['low_stock']} product(s) below minimum stock"
                )
                self.alert_host.message_label.setText(
                    "Review the Stock page and restock soon. "
                    f"{k['out_of_stock']} product(s) are out of stock."
                )
            else:
                self.alert_host.hide()

            if PYQTGRAPH_AVAILABLE:
                self._render_charts(service, symbol)
        finally:
            session.close()

    def _render_charts(self, service: ReportService, symbol: str) -> None:
        today = date.today()
        start = datetime.combine(today - timedelta(days=13), time.min)
        end = datetime.combine(today, time.max)

        by_day = {
            row["date"]: row
            for row in service.sales_by_day(start, end)
        }
        days = [today - timedelta(days=offset) for offset in range(13, -1, -1)]
        labels = [day.strftime("%d %b") for day in days]
        revenue = []
        profit = []
        for day in days:
            row = by_day.get(day.strftime("%Y-%m-%d"))
            revenue.append(row["revenue"] if row else 0.0)
            profit.append(row["profit"] if row else 0.0)
        self._style_plot(self.trend_plot)
        self.trend_plot.clear()
        self.trend_plot.getAxis("bottom").setTicks([list(zip(range(len(days)), labels))])
        if any(revenue):
            self.trend_plot.plot(
                list(range(len(days))), revenue, pen=pg.mkPen("#4f8cff", width=2),
                symbol="o", symbolSize=5, symbolBrush="#4f8cff",
            )
            self.trend_plot.plot(
                list(range(len(days))), profit, pen=pg.mkPen("#35c48d", width=2),
                symbol="o", symbolSize=5, symbolBrush="#35c48d",
            )
        else:
            self.trend_plot.setLabel("bottom", "No sales in the last 14 days")

        top = service.sales_by_product(start, end, limit=6)
        names = [row["name"][:16] for row in top]
        values = [row["revenue"] for row in top]
        self._bar(self.products_plot, range(len(values)), values, names)
        if not values:
            self.products_plot.setLabel("bottom", "No product sales yet")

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

    def on_show(self) -> None:
        self._refresh()
