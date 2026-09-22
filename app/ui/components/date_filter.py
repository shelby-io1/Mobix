"""Reusable date filter bar with Today / This month / This year / All presets."""

from __future__ import annotations

from datetime import datetime, timedelta

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget


class DateFilterBar(QWidget):
    """Horizontal bar of date-preset buttons. Read ``start`` and ``end`` after a click."""

    filter_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.start: datetime | None = None
        self.end: datetime | None = None

        self._today_btn = QPushButton("Today")
        self._month_btn = QPushButton("This month")
        self._year_btn = QPushButton("This year")
        self._all_btn = QPushButton("All")
        self._all_btn.setProperty("class", "primary")

        self._today_btn.clicked.connect(self._filter_today)
        self._month_btn.clicked.connect(self._filter_month)
        self._year_btn.clicked.connect(self._filter_year)
        self._all_btn.clicked.connect(self._filter_all)

        layout.addWidget(self._today_btn)
        layout.addWidget(self._month_btn)
        layout.addWidget(self._year_btn)
        layout.addWidget(self._all_btn)
        layout.addStretch(1)

    def _filter_today(self) -> None:
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        self.start = today
        self.end = today + timedelta(days=1)
        self.filter_changed.emit()

    def _filter_month(self) -> None:
        now = datetime.now()
        self.start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if now.month == 12:
            self.end = now.replace(year=now.year + 1, month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        else:
            self.end = now.replace(month=now.month + 1, day=1, hour=0, minute=0, second=0, microsecond=0)
        self.filter_changed.emit()

    def _filter_year(self) -> None:
        now = datetime.now()
        self.start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        self.end = now.replace(year=now.year + 1, month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        self.filter_changed.emit()

    def _filter_all(self) -> None:
        self.start = None
        self.end = None
        self.filter_changed.emit()
