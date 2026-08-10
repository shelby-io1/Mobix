"""Category and brand dialogs."""

from __future__ import annotations

from PySide6.QtWidgets import QFormLayout, QLineEdit, QTextEdit

from ...core.database import create_session
from ...core.exceptions import MobixError
from ...services.brand_service import BrandService
from ...services.category_service import CategoryService
from .base import BaseDialog, show_error


class CategoryDialog(BaseDialog):
    def __init__(self, parent=None, category_id: int | None = None, current_user=None):
        title = "Edit Category" if category_id else "New Category"
        super().__init__(title, parent, ok_text="Save", minimum_width=460)
        self.category_id = category_id
        self.session = create_session()
        self.current_user = current_user

        form = QFormLayout()
        form.setSpacing(10)
        self.name_edit = QLineEdit()
        self.description_edit = QTextEdit()
        self.description_edit.setFixedHeight(70)
        form.addRow("Name *", self.name_edit)
        form.addRow("Description", self.description_edit)
        self.content_layout.addLayout(form)

        if category_id is not None:
            category = CategoryService(self.session, self.current_user).get(category_id)
            self.name_edit.setText(category.name)
            self.description_edit.setPlainText(category.description or "")

    def ok(self) -> bool:
        service = CategoryService(self.session, self.current_user)
        try:
            if self.category_id is None:
                service.create(
                    self.name_edit.text(),
                    self.description_edit.toPlainText(),
                )
            else:
                service.update(
                    self.category_id,
                    self.name_edit.text(),
                    self.description_edit.toPlainText(),
                )
            self.session.commit()
            return True
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Unable to save category", str(exc))
            return False


class BrandDialog(BaseDialog):
    def __init__(self, parent=None, brand_id: int | None = None, current_user=None):
        title = "Edit Brand" if brand_id else "New Brand"
        super().__init__(title, parent, ok_text="Save", minimum_width=460)
        self.brand_id = brand_id
        self.session = create_session()
        self.current_user = current_user

        form = QFormLayout()
        form.setSpacing(10)
        self.name_edit = QLineEdit()
        self.description_edit = QTextEdit()
        self.description_edit.setFixedHeight(70)
        form.addRow("Name *", self.name_edit)
        form.addRow("Description", self.description_edit)
        self.content_layout.addLayout(form)

        if brand_id is not None:
            brand = BrandService(self.session, self.current_user).get(brand_id)
            self.name_edit.setText(brand.name)
            self.description_edit.setPlainText(brand.description or "")

    def ok(self) -> bool:
        service = BrandService(self.session, self.current_user)
        try:
            if self.brand_id is None:
                service.create(
                    self.name_edit.text(),
                    self.description_edit.toPlainText(),
                )
            else:
                service.update(
                    self.brand_id,
                    self.name_edit.text(),
                    self.description_edit.toPlainText(),
                )
            self.session.commit()
            return True
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Unable to save brand", str(exc))
            return False
