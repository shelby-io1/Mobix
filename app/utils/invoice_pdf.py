"""Invoice PDF generation using ReportLab (offline, no network)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from ..core.config import get_paths
from ..models.enums import SaleStatus
from ..models.sale import Sale

try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    REPORTLAB_AVAILABLE = True
except ImportError:  # pragma: no cover
    REPORTLAB_AVAILABLE = False


def _money(value: float) -> str:
    return f"{float(value or 0):,.2f}"


def generate_invoice_pdf(sale: Sale, settings: dict[str, str] | None = None) -> Path:
    """Write an invoice for a sale and return the PDF path."""
    paths = get_paths()
    if not REPORTLAB_AVAILABLE:
        raise RuntimeError(
            "ReportLab is not installed. Run 'pip install reportlab' to enable "
            "invoice PDF generation."
        )
    settings = settings or {}

    shop_name = settings.get("shop_name") or "Mobix"
    shop_address = settings.get("shop_address") or ""
    shop_phone = settings.get("shop_phone") or ""
    currency = settings.get("currency_symbol") or "Rs."

    filename = f"{sale.invoice_number.replace('/', '_')}_{sale.id}.pdf"
    out_path = paths.invoices_dir / filename

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "Title", parent=styles["Title"], fontSize=16, spaceAfter=2
    )
    small = ParagraphStyle("Small", parent=styles["Normal"], fontSize=9)
    info = ParagraphStyle("Info", parent=styles["Normal"], fontSize=10)
    th = ParagraphStyle("TH", parent=styles["Normal"], fontSize=9, textColor=colors.white)
    td = ParagraphStyle("TD", parent=styles["Normal"], fontSize=9)

    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
    )

    elements: list = []
    elements.append(Paragraph(shop_name, title_style))
    if shop_address:
        elements.append(Paragraph(shop_address, small))
    if shop_phone:
        elements.append(Paragraph(f"Phone: {shop_phone}", small))
    elements.append(Paragraph(f"Invoice: {sale.invoice_number}", info))
    elements.append(
        Paragraph(
            f"Date: {sale.sale_date.strftime('%d %b %Y %H:%M')}",
            info,
        )
    )
    cashier = sale.cashier.username if sale.cashier else "-"
    elements.append(Paragraph(f"Cashier: {cashier}", small))
    if sale.customer:
        elements.append(
            Paragraph(
                f"Customer: {sale.customer.name} ({sale.customer.phone or '-'})",
                info,
            )
        )
    if sale.notes:
        elements.append(Paragraph(f"Notes: {sale.notes}", small))
    elements.append(Spacer(1, 8 * mm))

    rows = [
        [
            Paragraph("#", th),
            Paragraph("Product", th),
            Paragraph("Qty", th),
            Paragraph("Price", th),
            Paragraph("Disc", th),
            Paragraph("Total", th),
        ]
    ]
    for index, item in enumerate(sale.items, start=1):
        product_name = item.product.name if item.product else f"Product #{item.product_id}"
        if item.unit and item.unit.imei1:
            product_name += f"  ({item.unit.imei1})"
        rows.append(
            [
                Paragraph(str(index), td),
                Paragraph(product_name, td),
                Paragraph(str(item.quantity), td),
                Paragraph(_money(item.selling_price), td),
                Paragraph(_money(item.discount), td),
                Paragraph(_money(item.line_total), td),
            ]
        )

    totals = [
        ["Subtotal", "", "", "", "", _money(sale.subtotal)],
        ["Discount", "", "", "", "", f"-{_money(sale.discount)}"],
        ["Tax", "", "", "", "", _money(sale.tax)],
        ["Total", "", "", "", "", _money(sale.total)],
        ["Paid", "", "", "", "", _money(sale.paid)],
    ]
    if sale.change and sale.change > 0:
        totals.append(["Cash received", "", "", "", "", _money(sale.paid + sale.change)])
        totals.append(["Change", "", "", "", "", f"-{_money(sale.change)}"])
    if sale.status == SaleStatus.VOIDED:
        totals.append(["Status", "", "", "", "", "VOIDED"])
    elif sale.balance and sale.balance > 0:
        totals.append(["Balance due", "", "", "", "", _money(sale.balance)])
    rows.extend(totals)

    table = Table(rows, colWidths=[10 * mm, 75 * mm, 18 * mm, 28 * mm, 22 * mm, 28 * mm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#34495e")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, len(rows) - len(totals) - 1),
                    [colors.white, colors.HexColor("#f4f6f8")],
                ),
                (
                    "BACKGROUND",
                    (0, len(rows) - len(totals)),
                    (-1, -1),
                    colors.HexColor("#ecf0f1"),
                ),
            ]
        )
    )
    elements.append(table)

    doc.build(elements)
    return out_path
