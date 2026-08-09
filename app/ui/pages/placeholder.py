"""Honest placeholder for modules scheduled in later phases."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QWidget

from ..components.cards import EmptyState
from .base import BasePage

PHASE_MAP: dict[str, str] = {
    "pos": "Phase 6",
    "sales_history": "Phase 6",
    "returns": "Phase 8",
    "products": "Phase 3",
    "stock": "Phase 4",
    "imei": "Phase 4",
    "movements": "Phase 4",
    "purchases_new": "Phase 5",
    "purchases_history": "Phase 5",
    "suppliers": "Phase 5",
    "customers": "Phase 7",
    "credit": "Phase 7",
    "repairs": "Phase 9",
    "warranty": "Phase 9",
    "expenses": "Phase 10",
    "cash_register": "Phase 10",
    "reports": "Phase 11",
    "employees": "Phase 12",
    "settings": "Phase 13",
}


class PlaceholderPage(BasePage):
    """Shown for modules not yet implemented. No fake controls are added."""

    def __init__(self, key: str, title: str, parent=None):
        super().__init__(title, parent=parent)
        phase = PHASE_MAP.get(key, "a later phase")
        self.setObjectName("pageContainer")

        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(
            EmptyState(
                f"{title} module",
                f"This module is scheduled for {phase}. "
                "It will appear here automatically once implemented.",
            )
        )
        row.addStretch(1)
        self.content_layout.addLayout(row)
