"""Customer create/edit dialog."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QLineEdit,
    QTextEdit,
    QWidget,
)

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...services.customer_service import CustomerData, CustomerService
from .base import BaseDialog, show_error


class CustomerDialog(BaseDialog):
    def __init__(
        self,
        parent: QWidget | None = None,
        customer_id: int | None = None,
        current_user=None,
    ):
        super().__init__(
            "Edit Customer" if customer_id else "New Customer",
            parent,
            ok_text="Save",
            minimum_width=520,
        )
        self.customer_id = customer_id
        self.current_user = current_user
        self.session = create_session()

        form = QFormLayout()
        form.setSpacing(10)
        self.code_edit = QLineEdit()
        self.code_edit.setReadOnly(True)
        self.name_edit = QLineEdit()
        self.phone_edit = QLineEdit()
        self.email_edit = QLineEdit()
        self.address_edit = QLineEdit()
        self.credit_spin = QDoubleSpinBox()
        self.credit_spin.setRange(0, 1_000_000_000)
        self.credit_spin.setDecimals(2)
        self.notes_edit = QTextEdit()
        self.notes_edit.setFixedHeight(70)
        self.active_check = QCheckBox("Active")
        self.active_check.setChecked(True)

        form.addRow("Code (auto)", self.code_edit)
        form.addRow("Name *", self.name_edit)
        form.addRow("Phone", self.phone_edit)
        form.addRow("Email", self.email_edit)
        form.addRow("Address", self.address_edit)
        form.addRow("Credit limit", self.credit_spin)
        form.addRow("Notes", self.notes_edit)
        form.addRow("", self.active_check)
        self.content_layout.addLayout(form)

        if customer_id is not None:
            self._load(customer_id)
        else:
            service = CustomerService(self.session, self.current_user)
            self.code_edit.setText(service.next_code())

    def _load(self, customer_id: int) -> None:
        customer = CustomerService(self.session, self.current_user).get(customer_id)
        self.code_edit.setText(customer.customer_code)
        self.name_edit.setText(customer.name)
        self.phone_edit.setText(customer.phone or "")
        self.email_edit.setText(customer.email or "")
        self.address_edit.setText(customer.address or "")
        self.credit_spin.setValue(float(customer.credit_limit or 0))
        self.notes_edit.setPlainText(customer.notes or "")
        self.active_check.setChecked(customer.active)

    def _data(self) -> CustomerData:
        return CustomerData(
            customer_code=self.code_edit.text().strip(),
            name=self.name_edit.text().strip(),
            phone=self.phone_edit.text().strip() or None,
            email=self.email_edit.text().strip() or None,
            address=self.address_edit.text().strip() or None,
            notes=self.notes_edit.toPlainText().strip() or None,
            credit_limit=self.credit_spin.value(),
        )

    def ok(self) -> bool:
        service = CustomerService(self.session, self.current_user)
        try:
            if self.customer_id is None:
                customer = service.create(self._data())
                self.customer_id = customer.id
            else:
                customer = service.update(self.customer_id, self._data())
                if not self.active_check.isChecked():
                    service.deactivate(customer.id)
        except MobixError as exc:
            show_error(self, "Customer save failed", str(exc))
            return False
        self.session.commit()
        return True

    def closeEvent(self, event):  # noqa: N802
        self.session.close()
        super().closeEvent(event)
