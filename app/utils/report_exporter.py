"""Export report tables to PDF (ReportLab) and Excel (openpyxl), plus a
print/preview helper. Fully offline — no network calls.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from ..core.config import get_paths
from ..services.settings_service import SettingsService

try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    REPORTLAB_AVAILABLE = True
except ImportError:  # pragma: no cover
    REPORTLAB_AVAILABLE = False

try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    OPENPYXL_AVAILABLE = True
except ImportError:  # pragma: no cover
    OPENPYXL_AVAILABLE = False


def _money(value) -> str:
    try:
        return f"{float(value or 0):,.2f}"
    except (TypeError, ValueError):
        return "-"


def _safe(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%d %b %Y %H:%M")
    if hasattr(value, "strftime"):
        return value.strftime("%d %b %Y")
    return str(value)


def default_filename(title: str) -> str:
    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in title)
    return f"{safe.replace(' ', '_')}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"


def export_report_pdf(
    title: str,
    columns: list[str],
    rows: list[list],
    out_dir: Path | None = None,
    filename: str | None = None,
    shop_name: str = "Mobix",
) -> Path:
    """Write ``rows`` (matching ``columns``) to a PDF and return its path."""
    if not REPORTLAB_AVAILABLE:
        raise RuntimeError(
            "ReportLab is not installed. Run 'pip install reportlab' to "
            "enable PDF report export."
        )
    out_dir = Path(out_dir or get_paths().reports_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = filename or f"{default_filename(title)}.pdf"
    if not filename.lower().endswith(".pdf"):
        filename += ".pdf"
    out_path = out_dir / filename

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("Title", parent=styles["Title"], fontSize=15, spaceAfter=2)
    header = ParagraphStyle("Header", parent=styles["Normal"], fontSize=9, textColor=colors.grey)
    th = ParagraphStyle("TH", parent=styles["Normal"], fontSize=8, textColor=colors.white)
    td = ParagraphStyle("TD", parent=styles["Normal"], fontSize=8)
    td_r = ParagraphStyle("TDR", parent=styles["Normal"], fontSize=8, alignment=2)

    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
    )
    elements = [
        Paragraph(shop_name, title_style),
        Paragraph(title, header),
        Paragraph(f"Generated {datetime.now().strftime('%d %b %Y %H:%M')}", header),
        Spacer(1, 6 * mm),
    ]

    # Right-align numeric-ish columns heuristically: money amounts end in a
    # digit pair after a dot or are pure numbers.
    def numeric_column(index: int) -> bool:
        for row in rows[:20]:
            value = _safe(row[index]) if index < len(row) else ""
            stripped = value.replace(",", "").replace("-", "").strip()
            if not stripped:
                continue
            return stripped.replace(".", "", 1).isdigit()
        return False

    table_rows = [[Paragraph(str(col), th) for col in columns]]
    for row in rows:
        table_rows.append(
            [
                Paragraph(_safe(row[i]) if i < len(row) else "", td_r if numeric_column(i) else td)
                for i in range(len(columns))
            ]
        )
    if len(rows) == 0:
        table_rows.append([Paragraph("No data in this period.", td)] + [""] * (len(columns) - 1))

    width = 186 * mm
    col_width = width / max(len(columns), 1)
    table = Table(table_rows, colWidths=[col_width] * len(columns), repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2c3e50")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f4f6")]),
            ]
        )
    )
    elements.append(table)
    doc.build(elements)
    return out_path


def export_report_excel(
    title: str,
    columns: list[str],
    rows: list[list],
    out_dir: Path | None = None,
    filename: str | None = None,
    sheet_name: str = "Report",
) -> Path:
    """Write ``rows`` to an .xlsx workbook and return its path."""
    if not OPENPYXL_AVAILABLE:
        raise RuntimeError(
            "openpyxl is not installed. Run 'pip install openpyxl' to "
            "enable Excel report export."
        )
    out_dir = Path(out_dir or get_paths().exports_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = filename or f"{default_filename(title)}.xlsx"
    if not filename.lower().endswith(".xlsx"):
        filename += ".xlsx"
    out_path = out_dir / filename

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_name[:31]
    header_fill = PatternFill("solid", fgColor="2C3E50")
    header_font = Font(color="FFFFFF", bold=True)
    for col, name in enumerate(columns, start=1):
        cell = sheet.cell(row=1, column=col, value=name)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")
    for row_index, row in enumerate(rows, start=2):
        for col_index in range(len(columns)):
            value = row[col_index] if col_index < len(row) else ""
            if isinstance(value, datetime):
                value = value.replace(tzinfo=None)
            sheet.cell(row=row_index, column=col_index + 1, value=value)
    for column in sheet.columns:
        max_len = 12
        for cell in column:
            length = len(_safe(cell.value))
            if length > max_len:
                max_len = length
        sheet.column_dimensions[column[0].column_letter].width = min(max_len + 4, 48)
    workbook.save(str(out_path))
    return out_path


def build_report_html(title: str, columns: list[str], rows: list[list]) -> str:
    """Build a simple HTML table (used for the print preview dialog)."""
    head = "".join(f"<th>{col}</th>" for col in columns)
    body = ""
    for row in rows:
        cells = "".join(
            f"<td>{_safe(row[i]) if i < len(row) else ''}</td>"
            for i in range(len(columns))
        )
        body += f"<tr>{cells}</tr>"
    if not rows:
        body = f"<tr><td colspan='{len(columns)}'>No data in this period.</td></tr>"
    return (
        "<html><head><style>"
        "body{font-family:sans-serif;font-size:11px}"
        "table{border-collapse:collapse;width:100%}"
        "th{background:#2c3e50;color:#fff;padding:4px;font-size:10px}"
        "td{border:1px solid #ccc;padding:3px}"
        "</style></head><body>"
        f"<h2>{title}</h2>"
        f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
        "</body></html>"
    )


def print_report(title: str, columns: list[str], rows: list[list], parent=None) -> None:
    """Show the Qt print-preview dialog for a report table."""
    from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter

    html = build_report_html(title, columns, rows)

    def _paint(printer: QPrinter) -> None:
        from PySide6.QtGui import QTextDocument

        document = QTextDocument()
        document.setHtml(html)
        document.print_(printer)

    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    dialog = QPrintPreviewDialog(printer, parent)
    dialog.paintRequested.connect(_paint)
    dialog.exec()


def report_shop_name(session) -> str:
    """Read the configured shop name for report headers."""
    return SettingsService(session).get("shop_name") or "Mobix"
