"""Supplier create/edit dialog."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QLineEdit,
    QTextEdit,
    QWidget,
)

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...services.supplier_service import SupplierData, SupplierService
from .base import BaseDialog, show_error


class SupplierDialog(BaseDialog):
    def __init__(self, parent: QWidget | None = None, supplier_id: int | None = None, current_user=None):
        super().__init__(
            "Edit Supplier" if supplier_id else "New Supplier",
            parent,
            ok_text="Save",
            minimum_width=520,
        )
        self.supplier_id = supplier_id
        self.session = create_session()
        self.current_user = current_user

        form = QFormLayout()
        form.setSpacing(10)
        self.code_edit = QLineEdit()
        self.code_edit.setReadOnly(True)
        self.name_edit = QLineEdit()
        self.phone_edit = QLineEdit()
        self.email_edit = QLineEdit()
        self.address_edit = QLineEdit()
        self.terms_edit = QLineEdit()
        self.terms_edit.setPlaceholderText("e.g. Net 30, Cash on delivery")
        self.notes_edit = QTextEdit()
        self.notes_edit.setFixedHeight(70)
        self.active_check = QCheckBox("Active")
        self.active_check.setChecked(True)

        form.addRow("Code (auto)", self.code_edit)
        form.addRow("Name *", self.name_edit)
        form.addRow("Phone", self.phone_edit)
        form.addRow("Email", self.email_edit)
        form.addRow("Address", self.address_edit)
        form.addRow("Payment terms", self.terms_edit)
        form.addRow("Notes", self.notes_edit)
        form.addRow("", self.active_check)
        self.content_layout.addLayout(form)

        if supplier_id is not None:
            self._load(supplier_id)
        else:
            service = SupplierService(self.session, self.current_user)
            self.code_edit.setText(service.next_code())

    def _load(self, supplier_id: int) -> None:
        supplier = SupplierService(self.session, self.current_user).get(supplier_id)
        self.code_edit.setText(supplier.supplier_code)
        self.name_edit.setText(supplier.name)
        self.phone_edit.setText(supplier.phone or "")
        self.email_edit.setText(supplier.email or "")
        self.address_edit.setText(supplier.address or "")
        self.terms_edit.setText(supplier.payment_terms or "")
        self.notes_edit.setPlainText(supplier.notes or "")
        self.active_check.setChecked(supplier.active)

    def _data(self) -> SupplierData:
        return SupplierData(
            supplier_code=self.code_edit.text().strip(),
            name=self.name_edit.text().strip(),
            phone=self.phone_edit.text().strip() or None,
            email=self.email_edit.text().strip() or None,
            address=self.address_edit.text().strip() or None,
            notes=self.notes_edit.toPlainText().strip() or None,
            payment_terms=self.terms_edit.text().strip() or None,
        )

    def ok(self) -> bool:
        service = SupplierService(self.session, self.current_user)
        try:
            if self.supplier_id is None:
                supplier = service.create(self._data())
                self.supplier_id = supplier.id
            else:
                supplier = service.update(self.supplier_id, self._data())
                if self.active_check.isChecked() and not supplier.active:
                    service.activate(supplier.id)
                elif not self.active_check.isChecked() and supplier.active:
                    service.deactivate(supplier.id)
        except MobixError as exc:
            show_error(self, "Supplier save failed", str(exc))
            return False
        self.session.commit()
        return True

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)
