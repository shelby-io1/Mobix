"""Phase 1 service/repository CRUD tests."""

from __future__ import annotations

import pytest

from app.core.exceptions import DuplicateError, NotFoundError, ValidationError
from app.models.enums import ProductType
from app.models.role import Role
from app.services.product_service import ProductData, ProductService
from app.services.settings_service import SettingsService


def make_product(sku="SKU-1001", **overrides) -> ProductData:
    values = dict(
        sku=sku,
        name="Samsung Galaxy A54",
        product_type=ProductType.NON_SERIALIZED,
        selling_price=100000,
        cost_price=85000,
        minimum_stock=2,
        barcode=None,
    )
    values.update(overrides)
    return ProductData(**values)


def test_product_crud_roundtrip(session):
    service = ProductService(session)
    created = service.create(make_product())
    assert created.id is not None
    assert service.get(created.id).name == "Samsung Galaxy A54"

    updated = service.update(created.id, make_product(name="Samsung Galaxy A55"))
    assert updated.name == "Samsung Galaxy A55"
    assert service.count() == 1


def test_product_search_finds_by_sku_and_name(session):
    service = ProductService(session)
    service.create(make_product(sku="SKU-SEARCH-1", name="iPhone 15"))
    assert any(p.sku == "SKU-SEARCH-1" for p in service.search("iPhone"))
    assert any(p.sku == "SKU-SEARCH-1" for p in service.search("SKU-SEARCH-1"))


def test_duplicate_sku_rejected(session):
    service = ProductService(session)
    service.create(make_product())
    with pytest.raises(DuplicateError):
        service.create(make_product())


def test_missing_sku_rejected(session):
    service = ProductService(session)
    with pytest.raises(ValidationError):
        service.create(make_product(sku="  "))


def test_next_sku_generates_unique(session):
    service = ProductService(session)
    first = service.next_sku()
    assert first.startswith("SKU-")
    service.create(make_product(sku=first))
    second = service.next_sku()
    assert second.startswith("SKU-") and second != first
    service.create(make_product(sku=second))
    assert service.count() == 2


def test_missing_product_not_found(session):
    service = ProductService(session)
    with pytest.raises(NotFoundError):
        service.get(999999)


def test_settings_defaults_present(session):
    settings = SettingsService(session)
    assert settings.get("shop_name") == "Mobix"
    assert settings.get("currency_code") == "PKR"
    assert settings.get("invoice_prefix") == "INV"


def test_settings_set_and_read(session):
    settings = SettingsService(session)
    settings.set("shop_name", "Mobix Downtown", category="business")
    assert settings.get("shop_name") == "Mobix Downtown"
    assert settings.get_bool("tax_enabled") is False
    settings.set("tax_enabled", True, category="pos")
    assert settings.get_bool("tax_enabled") is True
    settings.set("tax_rate", 17, category="pos")
    assert settings.get_float("tax_rate") == 17.0


def test_roles_and_permissions_seeded(session):
    from app.models.user import User
    from app.repositories.user_repository import RoleRepository

    roles = RoleRepository(session).list_all()
    names = {r.name for r in roles}
    assert {"Owner", "Manager", "Cashier", "Technician"} <= names
    owner = RoleRepository(session).get_by_name("Owner")
    assert owner is not None
    assert any(p.code == "SETTINGS_MANAGE" for p in owner.permissions)
    cashier = RoleRepository(session).get_by_name("Cashier")
    assert cashier is not None
    assert not any(p.code == "SETTINGS_MANAGE" for p in cashier.permissions)


def test_owner_user_creation(session):
    from app.services.initialization_service import InitializationService

    owner = InitializationService(session).create_owner(
        "admin", "not-a-real-hash", "Shop Owner"
    )
    assert owner.role is not None
    assert owner.role.name == "Owner"
