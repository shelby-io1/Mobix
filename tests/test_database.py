"""Phase 1 database tests: schema, foreign keys, uniqueness, migrations."""

from __future__ import annotations

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.models.inventory import Inventory
from app.models.product import Product
from app.models.product_unit import ProductUnit
from app.models.sale_item import SaleItem


EXPECTED_TABLES = {
    "roles", "permissions", "role_permissions", "users", "settings",
    "audit_logs", "categories", "brands", "products", "product_images",
    "product_units", "inventory", "inventory_movements", "customers",
    "suppliers", "purchases", "purchase_items", "purchase_payments",
    "sales", "sale_items", "payments", "returns", "return_items",
    "exchanges", "warranties", "warranty_claims", "repairs", "repair_parts",
    "expenses", "cash_register_sessions", "cash_register_transactions",
    "notifications", "schema_migrations",
}


def test_all_tables_created(session):
    tables = set(inspect(session.bind).get_table_names())
    missing = EXPECTED_TABLES - tables
    assert not missing, f"Missing tables: {missing}"


def test_foreign_keys_pragma_enabled(session):
    value = session.execute(text("PRAGMA foreign_keys")).scalar()
    assert value == 1


def test_foreign_key_enforced_on_unit(session):
    unit = ProductUnit(product_id=999999, imei1="IMEI-TEST-FK")
    session.add(unit)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_unique_sku_enforced(session):
    session.add(Product(sku="SKU-DUP", name="One", selling_price=0))
    session.flush()
    session.add(Product(sku="SKU-DUP", name="Two", selling_price=0))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_unique_imei_enforced(session):
    product = Product(sku="SKU-IMEI", name="Phone", selling_price=1)
    session.add(product)
    session.flush()
    session.add(ProductUnit(product_id=product.id, imei1="IMEI-1", serial_number="SERIAL-1"))
    session.flush()
    session.add(ProductUnit(product_id=product.id, imei1="IMEI-1", serial_number="SERIAL-2"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_sale_item_quantity_positive_check(session):
    session.add(Product(sku="SKU-CHK", name="Check", selling_price=1))
    session.flush()
    with pytest.raises(IntegrityError):
        session.add(SaleItem(sale_id=1, product_id=1, quantity=0,
                             cost_price=1, selling_price=1, line_total=1))
        session.flush()
    session.rollback()


def test_initial_migration_recorded(session):
    version = session.execute(
        text("SELECT MAX(version) FROM schema_migrations")
    ).scalar()
    assert version >= 1


def test_inventory_row_unique_per_product(session):
    product = Product(sku="SKU-INV", name="Inv", selling_price=1)
    session.add(product)
    session.flush()
    session.add(Inventory(product_id=product.id, quantity=5))
    session.flush()
    session.add(Inventory(product_id=product.id, quantity=3))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
