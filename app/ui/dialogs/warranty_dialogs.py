"""Warranty dialogs: manual registration, claims and detail view."""

from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QFormLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QHBoxLayout,
)

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...models.enums import WarrantyClaimStatus, WarrantyStatus
from ...services.product_service import ProductService
from ...services.warranty_service import WarrantyData, WarrantyService
from ...utils.formatters import format_date, format_money
from .base import BaseDialog, show_error, show_info


def _make_table(columns: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    return table


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item


class WarrantyDialog(BaseDialog):
    """Register a warranty manually."""

    def __init__(self, parent=None, warranty_id: int | None = None, current_user=None):
        super().__init__(
            "Edit Warranty" if warranty_id else "New Warranty",
            parent,
            ok_text="Save",
            minimum_width=520,
        )
        self.session = create_session()
        self.current_user = current_user
        self.warranty_id = warranty_id
        self.warranty_data: WarrantyData | None = None

        form = QFormLayout()
        form.setSpacing(10)
        self.product_combo = QComboBox()
        self._load_products()
        self.customer_combo = QComboBox()
        self.customer_combo.addItem("Walk-in (no customer)", None)
        from ...services.customer_service import CustomerService

        for customer in CustomerService(self.session, self.current_user).list():
            self.customer_combo.addItem(customer.name, customer.id)
        self.start_date = QDateEdit()
        self.start_date.setCalendarPopup(True)
        self.start_date.setDate(QDate.currentDate())
        self.duration_spin = QSpinBox()
        self.duration_spin.setRange(0, 100_000)
        self.duration_spin.setValue(365)
        self.terms_edit = QLineEdit()
        self.terms_edit.setPlaceholderText("e.g. 365 days screen & battery")

        form.addRow("Product *", self.product_combo)
        form.addRow("Customer", self.customer_combo)
        form.addRow("Start date", self.start_date)
        form.addRow("Duration (days)", self.duration_spin)
        form.addRow("Terms", self.terms_edit)
        self.content_layout.addLayout(form)

        if warranty_id is not None:
            self._load(warranty_id)

    def _load_products(self) -> None:
        products = ProductService(self.session, self.current_user).list_filtered(limit=1000)
        self.product_combo.clear()
        for product in products:
            self.product_combo.addItem(f"{product.name} ({product.sku})", product.id)

    def _load(self, warranty_id: int) -> None:
        warranty = WarrantyService(self.session, self.current_user).get(warranty_id)
        idx = self.product_combo.findData(warranty.product_id)
        self.product_combo.setCurrentIndex(idx if idx >= 0 else 0)
        customer_idx = self.customer_combo.findData(warranty.customer_id)
        self.customer_combo.setCurrentIndex(customer_idx if customer_idx >= 0 else 0)
        self.start_date.setDate(QDate(warranty.warranty_start.year,
                                      warranty.warranty_start.month,
                                      warranty.warranty_start.day))
        duration = (warranty.warranty_end - warranty.warranty_start).days
        self.duration_spin.setValue(max(duration, 0))
        self.terms_edit.setText(warranty.terms or "")

    def ok(self) -> bool:
        product_id = self.product_combo.currentData()
        if product_id is None:
            show_error(self, "Missing product", "Select a product.")
            return False
        self.warranty_data = WarrantyData(
            product_id=product_id,
            customer_id=self.customer_combo.currentData(),
            warranty_start=self.start_date.date().toPython(),
            duration_days=self.duration_spin.value(),
            terms=self.terms_edit.text().strip() or None,
        )
        return True

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)


class WarrantyViewDialog(BaseDialog):
    """Warranty detail with claims and resolution actions."""

    def __init__(self, parent=None, warranty_id: int = 0, current_user=None):
        super().__init__("Warranty Details", parent, ok_text="Close", minimum_width=760)
        self.warranty_id = warranty_id
        self.session = create_session()
        self.service = WarrantyService(self.session, current_user)

        self.detail = QLabel("-")
        self.detail.setWordWrap(True)
        self.content_layout.addWidget(self.detail)

        self.claims_table = _make_table(["Date", "Status", "Notes", "Resolution"])
        self.content_layout.addWidget(self.claims_table)

        actions = QHBoxLayout()
        self.claim_btn = QPushButton("File claim")
        self.claim_btn.setProperty("class", "primary")
        self.claim_btn.clicked.connect(self._file_claim)
        self.approve_btn = QPushButton("Approve claim")
        self.approve_btn.clicked.connect(lambda: self._resolve(True))
        self.reject_btn = QPushButton("Reject claim")
        self.reject_btn.clicked.connect(lambda: self._resolve(False))
        self.close_btn = QPushButton("Close claim")
        self.close_btn.clicked.connect(self._close_claim)
        actions.addWidget(self.claim_btn)
        actions.addWidget(self.approve_btn)
        actions.addWidget(self.reject_btn)
        actions.addWidget(self.close_btn)
        actions.addStretch(1)
        self.content_layout.addLayout(actions)

        self._reload()

    def _warranty(self):
        return self.service.get(self.warranty_id)

    def _reload(self) -> None:
        warranty = self._warranty()
        status = WarrantyStatus(warranty.status).value.title()
        unit = warranty.product_unit
        self.detail.setText(
            f"Product: {warranty.product.name if warranty.product else '-'}  |  "
            f"IMEI: {unit.imei1 if unit else '-'}  |  "
            f"Customer: {warranty.customer.name if warranty.customer else '-'}  |  "
            f"Sale: {warranty.sale.invoice_number if warranty.sale else '-'}\n"
            f"Start: {format_date(warranty.warranty_start)}  |  "
            f"End: {format_date(warranty.warranty_end)}  |  "
            f"Status: {status}  |  "
            f"Terms: {warranty.terms or '-'}"
        )

        claims = self.service.list_claims(self.warranty_id)
        self.claims_table.setRowCount(len(claims))
        for row, claim in enumerate(claims):
            self.claims_table.setItem(row, 0, _cell(format_date(claim.claim_date)))
            self.claims_table.setItem(
                row, 1, _cell(WarrantyClaimStatus(claim.status).value.title())
            )
            self.claims_table.setItem(row, 2, _cell(claim.notes or "-"))
            self.claims_table.setItem(row, 3, _cell(claim.resolution or "-"))
            self.claims_table.item(row, 0).setData(Qt.ItemDataRole.UserRole, claim.id)

        has_open = any(
            WarrantyClaimStatus(c.status) != WarrantyClaimStatus.CLOSED for c in claims
        )
        self.claim_btn.setEnabled(status != "Claimed" and status != "Void")
        self.approve_btn.setEnabled(has_open)
        self.reject_btn.setEnabled(has_open)
        self.close_btn.setEnabled(has_open)

    def _selected_claim_id(self) -> int | None:
        row = self.claims_table.currentRow()
        if row < 0:
            return None
        item = self.claims_table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _file_claim(self) -> None:
        try:
            self.service.file_claim(self.warranty_id, notes="Filed from warranty view")
            self.session.commit()
            self._reload()
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Claim failed", str(exc))

    def _resolve(self, approved: bool) -> None:
        claim_id = self._selected_claim_id()
        if claim_id is None:
            show_info(self, "No claim", "Select a claim first.")
            return
        try:
            self.service.resolve_claim(
                claim_id, approved=approved, resolution="Processed"
            )
            self.session.commit()
            self._reload()
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Update failed", str(exc))

    def _close_claim(self) -> None:
        claim_id = self._selected_claim_id()
        if claim_id is None:
            show_info(self, "No claim", "Select a claim first.")
            return
        try:
            self.service.close_claim(claim_id)
            self.session.commit()
            self._reload()
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Update failed", str(exc))

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)
