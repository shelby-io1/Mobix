"""Settings service: read/update key-value application settings."""

from __future__ import annotations

from typing import Any

from ..core.constants import (
    AUDIT_SETTINGS_CHANGED,
    DEFAULT_CURRENCY_CODE,
    DEFAULT_INVOICE_PREFIX,
    DEFAULT_PURCHASE_PREFIX,
    DEFAULT_RETURN_PREFIX,
    DEFAULT_REPAIR_PREFIX,
)
from ..models.settings import Setting
from ..repositories.user_repository import SettingsRepository
from .audit_service import AuditService
from .base import ServiceBase

DEFAULT_SETTINGS: dict[str, tuple[str, str, str]] = {
    # key: (value, category, description)
    "theme": ("dark", "general", "Active theme (dark/light)"),
    "colorful_cards": ("0", "general", "Colorful dashboard stat cards (1/0)"),
    "shop_name": ("Mobix", "business", "Shop name shown on invoices and reports"),
    "shop_address": ("", "business", "Shop address"),
    "shop_phone": ("", "business", "Shop phone number"),
    "shop_email": ("", "business", "Shop email"),
    "shop_logo": ("", "business", "Path to shop logo image"),
    "currency_code": (DEFAULT_CURRENCY_CODE, "business", "Currency code"),
    "currency_symbol": ("Rs.", "business", "Currency symbol"),
    "invoice_prefix": (DEFAULT_INVOICE_PREFIX, "pos", "Invoice number prefix"),
    "purchase_prefix": (DEFAULT_PURCHASE_PREFIX, "pos", "Purchase number prefix"),
    "return_prefix": (DEFAULT_RETURN_PREFIX, "pos", "Return number prefix"),
    "repair_prefix": (DEFAULT_REPAIR_PREFIX, "pos", "Repair ticket prefix"),
    "tax_enabled": ("0", "pos", "Enable sales tax (1/0)"),
    "tax_rate": ("0", "pos", "Default sales tax rate (%)"),
    "default_payment_method": ("CASH", "pos", "Default POS payment method"),
    "default_customer": ("", "pos", "Default walk-in customer code"),
    "allow_negative_stock": ("0", "inventory", "Allow negative stock (1/0)"),
    "low_stock_alert": ("1", "inventory", "Show low-stock alerts (1/0)"),
    "default_warranty_days": ("0", "warranty", "Default warranty duration in days"),
    "return_deduction_pct": ("35", "warranty", "Default refund deduction fee (%)"),
    "receipt_paper_size": ("80", "printing", "Receipt paper width (mm)"),
    "backup_directory": ("", "backup", "Backup output directory"),
    "backup_auto_enabled": ("0", "backup", "Enable automatic backups (1/0)"),
    "backup_auto_interval_hours": ("24", "backup", "Automatic backup interval (hours)"),
    "backup_retention_count": ("10", "backup", "Backups to keep"),
    "backup_last_run": ("", "backup", "Timestamp of the last automatic backup"),
}


class SettingsService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = SettingsRepository(self.session)

    def get(self, key: str, default: str = "") -> str:
        record = self.repo.get_by_key(key)
        return record.value if record and record.value is not None else default

    def get_all(self) -> dict[str, str]:
        return self.repo.all_as_dict()

    def get_bool(self, key: str, default: bool = False) -> bool:
        value = self.get(key)
        return value.strip().lower() in {"1", "true", "yes", "on"} if value else default

    def get_float(self, key: str, default: float = 0.0) -> float:
        try:
            return float(self.get(key))
        except (TypeError, ValueError):
            return default

    def get_int(self, key: str, default: int = 0) -> int:
        try:
            return int(float(self.get(key)))
        except (TypeError, ValueError):
            return default

    def set(self, key: str, value: Any, category: str = "general") -> None:
        self.require_permission("SETTINGS_MANAGE")
        record = self.repo.get_by_key(key)
        if record is None:
            record = Setting(key=key, value=str(value), category=category)
            self.session.add(record)
            AuditService(self.session, self.current_user).log(
                AUDIT_SETTINGS_CHANGED,
                entity="Setting",
                entity_id=key,
                details=str(value),
            )
        else:
            old = record.value
            if str(value) != old:
                record.value = str(value)
                if category != "general":
                    record.category = category
                AuditService(self.session, self.current_user).log(
                    AUDIT_SETTINGS_CHANGED,
                    entity="Setting",
                    entity_id=key,
                    details=f"{old} -> {value}",
                )

    def set_many(self, values: dict[str, Any], category: str = "general") -> None:
        for key, value in values.items():
            self.set(key, value, category)

    def ensure_defaults(self) -> None:
        """Insert default settings on first run without overwriting existing."""
        for key, (value, category, description) in DEFAULT_SETTINGS.items():
            if self.repo.get_by_key(key) is None:
                self.session.add(
                    Setting(key=key, value=value, category=category, description=description)
                )
