"""Formatting helpers for money, numbers and dates."""

from __future__ import annotations

from datetime import date, datetime

from PySide6.QtCore import QDate


def format_money(amount, symbol: str = "Rs.") -> str:
    """Format a Decimal/float as money with thousands separators."""
    try:
        value = float(amount or 0)
    except (TypeError, ValueError):
        value = 0.0
    return f"{symbol}{value:,.2f}"


def format_int(value) -> str:
    try:
        return f"{int(value or 0):,}"
    except (TypeError, ValueError):
        return "0"


def format_qdate(value: QDate) -> date | None:
    if value is None or not value.isValid():
        return None
    return date(value.year(), value.month(), value.day())


def format_date(value: date | datetime | None) -> str:
    if value is None:
        return "-"
    return value.strftime("%d %b %Y")


def format_datetime(value: datetime | None) -> str:
    if value is None:
        return "-"
    return value.strftime("%d %b %Y  %I:%M:%S %p")
