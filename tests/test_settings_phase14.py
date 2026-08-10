"""Phase 14 tests: settings service, audit, permission enforcement, UI page."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from sqlalchemy import select

from app.core.constants import (
    AUDIT_SETTINGS_CHANGED,
    CURRENCIES,
)
from app.core.exceptions import PermissionDeniedError
from app.core.security import hash_password
from app.models.role import Role
from app.models.settings import Setting
from app.models.user import User
from app.services.audit_service import AuditService
from app.services.initialization_service import InitializationService
from app.services.settings_service import DEFAULT_SETTINGS, SettingsService
from app.services.user_service import UserData, UserService


def _make_user(session, username: str, role_name: str) -> User:
    owner = InitializationService(session).create_owner(
        f"{username}_boss", hash_password("boss1234"), "Boss"
    )
    role = session.scalar(select(Role).where(Role.name == role_name))
    user = UserService(session, owner).create(
        UserData(username, role_name, role.id, password="abc123")
    )
    session.flush()
    return user


# ---- Settings service ---------------------------------------------------------


def test_theme_default_seeded(session):
    assert SettingsService(session).get("theme") == "dark"


def test_business_defaults_seeded(session):
    settings = SettingsService(session)
    assert settings.get("shop_name") == "Mobix"
    assert settings.get("currency_code") == "PKR"
    assert settings.get("currency_symbol") == "Rs."
    assert settings.get("receipt_paper_size") == "80"


def test_set_and_get_roundtrip(session):
    settings = SettingsService(session)
    settings.set("shop_name", "Mobix Downtown", category="business")
    session.flush()
    assert settings.get("shop_name") == "Mobix Downtown"


def test_set_many_updates(session):
    settings = SettingsService(session)
    settings.set_many(
        {"shop_phone": "0300-1234567", "shop_email": "shop@mobix.pk"},
        category="business",
    )
    session.flush()
    assert settings.get("shop_phone") == "0300-1234567"
    assert settings.get("shop_email") == "shop@mobix.pk"


def test_ensure_defaults_idempotent(session):
    settings = SettingsService(session)
    settings.ensure_defaults()
    session.flush()
    count = session.query(Setting).filter(Setting.key == "shop_name").count()
    assert count == 1


def test_cashier_cannot_change_settings(session):
    cashier = _make_user(session, "p14_cashset", "Cashier")
    with pytest.raises(PermissionDeniedError):
        SettingsService(session, cashier).set("shop_name", "Hacked", category="business")


def test_owner_can_change_settings(session):
    owner = InitializationService(session).create_owner(
        "p14_ownset", hash_password("boss1234"), "Boss"
    )
    SettingsService(session, owner).set("shop_name", "Mobix HQ", category="business")
    session.flush()
    assert SettingsService(session).get("shop_name") == "Mobix HQ"


def test_setting_change_audited(session):
    owner = InitializationService(session).create_owner(
        "p14_ownaudit", hash_password("boss1234"), "Boss"
    )
    SettingsService(session, owner).set("shop_name", "Mobix One", category="business")
    session.flush()
    entries = AuditService(session).list(action=AUDIT_SETTINGS_CHANGED, limit=100)
    matches = [e for e in entries if e.entity_id == "shop_name"]
    assert len(matches) == 1

    SettingsService(session, owner).set("shop_name", "Mobix Two", category="business")
    session.flush()
    entries = AuditService(session).list(action=AUDIT_SETTINGS_CHANGED, limit=100)
    matches = [e for e in entries if e.entity_id == "shop_name"]
    assert len(matches) == 2


def test_setting_same_value_not_audited(session):
    owner = InitializationService(session).create_owner(
        "p14_ownsame", hash_password("boss1234"), "Boss"
    )
    SettingsService(session, owner).set("shop_name", "Mobix", category="business")
    session.flush()
    entries = AuditService(session).list(action=AUDIT_SETTINGS_CHANGED, limit=100)
    assert not any(e.entity_id == "shop_name" for e in entries)


def test_new_setting_audited(session):
    owner = InitializationService(session).create_owner(
        "p14_ownnew", hash_password("boss1234"), "Boss"
    )
    SettingsService(session, owner).set("custom_key", "hello", category="general")
    session.flush()
    entries = AuditService(session).list(action=AUDIT_SETTINGS_CHANGED, limit=100)
    assert any(e.entity_id == "custom_key" for e in entries)


def test_currency_catalogue_is_complete():
    codes = {e["code"] for e in CURRENCIES}
    assert "PKR" in codes and "USD" in codes and "EUR" in codes


def test_default_settings_categories_are_sane():
    for key, (_, category, _) in DEFAULT_SETTINGS.items():
        assert category in {"general", "business", "pos", "inventory",
                            "warranty", "printing", "backup"}


# ---- Settings page (offscreen) --------------------------------------------------


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def _build_page(session, role_name: str):
    from PySide6.QtWidgets import QPushButton
    from app.ui.pages.settings_page import SettingsPage

    user = _make_user(session, f"p14_ui_{role_name.lower()}", role_name)
    session.commit()
    return SettingsPage(current_user=user), QPushButton


def test_settings_page_builds_with_owner(session, qapp):
    page, button_cls = _build_page(session, "Owner")
    assert page.tabs.count() == 4
    assert page.shop_name.text() == "Mobix"
    assert page.theme.currentData() == "dark"
    assert page.receipt_size.currentData() == "80"
    buttons = page.tabs.findChildren(button_cls)
    assert buttons and all(button.isEnabled() for button in buttons)


def test_settings_page_readonly_for_cashier(session, qapp):
    page, button_cls = _build_page(session, "Cashier")
    assert page.can_manage is False
    buttons = page.tabs.findChildren(button_cls)
    assert buttons and all(not button.isEnabled() for button in buttons)
