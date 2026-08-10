"""Phase 13 tests: backup/restore, retention, auto-backup and import/export."""

from __future__ import annotations

import csv
import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.constants import (
    AUDIT_BACKUP_CREATED,
    AUDIT_DATA_EXPORTED,
    AUDIT_DATA_IMPORTED,
)
from app.core.exceptions import BackupError, PermissionDeniedError
from app.core.security import hash_password
from app.models.product import Product
from app.models.role import Role
from app.models.user import User
from app.services.audit_service import AuditService
from app.services.backup_service import BACKUP_EXTENSION, BACKUP_PREFIX, BackupService
from app.services.import_export_service import ImportExportService
from app.services.initialization_service import InitializationService
from app.services.product_service import ProductData, ProductService
from app.services.settings_service import SettingsService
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


def _create_product(session, sku: str, name: str, price: float = 100.0) -> Product:
    owner = InitializationService(session).create_owner(
        f"{sku}_boss", hash_password("boss1234"), "Boss"
    )
    product = ProductService(session, owner).create(
        ProductData(
            sku=sku,
            name=name,
            selling_price=price,
            cost_price=price * 0.6,
        )
    )
    session.flush()
    return product


# ---- Backup: create / validate / list ---------------------------------------


def test_create_backup_writes_valid_snapshot(session, tmp_path):
    info = BackupService(session).create_backup(directory=str(tmp_path))
    assert info.path.exists()
    assert info.path.suffix == BACKUP_EXTENSION
    assert info.size > 0
    BackupService(session).validate_backup(info.path)


def test_backup_audit_logged(session, tmp_path):
    owner = InitializationService(session).create_owner(
        "p13_baudit", hash_password("boss1234"), "Boss"
    )
    session.flush()
    BackupService(session, owner).create_backup(directory=str(tmp_path))
    session.flush()
    entries = AuditService(session).list(action=AUDIT_BACKUP_CREATED, limit=50)
    assert any(e.entity == "Backup" for e in entries)


def test_list_backups_sorted_newest_first(session, tmp_path):
    service = BackupService(session)
    first = service.create_backup(directory=str(tmp_path))
    second = service.create_backup(directory=str(tmp_path))
    backups = service.list_backups(directory=str(tmp_path))
    names = {b.name for b in backups}
    assert names >= {first.name, second.name}
    assert all(backups[i].created >= backups[i + 1].created for i in range(len(backups) - 1))


def test_validate_backup_rejects_non_sqlite_file(tmp_path):
    junk = tmp_path / "junk.mobixbak"
    junk.write_text("this is not a database at all", encoding="utf-8")
    with pytest.raises(BackupError):
        BackupService().validate_backup(junk)


def test_validate_backup_rejects_missing_file(tmp_path):
    with pytest.raises(BackupError):
        BackupService().validate_backup(tmp_path / "nope.mobixbak")


# ---- Backup: restore --------------------------------------------------------


def test_restore_backup_returns_database_to_snapshot(session, tmp_path):
    import sqlite3

    original = os.environ.get("MOBIX_DATABASE_FILE")
    target = tmp_path / "isolated.db"
    os.environ["MOBIX_DATABASE_FILE"] = str(target)
    try:
        connection = sqlite3.connect(str(target))
        connection.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        connection.execute("INSERT INTO items (name) VALUES ('snapshot-row')")
        connection.commit()
        connection.close()

        service = BackupService(session)
        info = service.create_backup(directory=str(tmp_path))
        session.flush()

        connection = sqlite3.connect(str(target))
        connection.execute("INSERT INTO items (name) VALUES ('post-snapshot-row')")
        connection.commit()
        connection.close()

        service.restore_backup(info.path)

        connection = sqlite3.connect(str(target))
        names = [row[0] for row in connection.execute("SELECT name FROM items")]
        connection.close()
    finally:
        os.environ["MOBIX_DATABASE_FILE"] = original or ""

    assert names == ["snapshot-row"]


def test_restore_audit_logged(session, tmp_path):
    import sqlite3

    original = os.environ.get("MOBIX_DATABASE_FILE")
    target = tmp_path / "isolated_audit.db"
    os.environ["MOBIX_DATABASE_FILE"] = str(target)
    try:
        connection = sqlite3.connect(str(target))
        connection.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        connection.execute("INSERT INTO items (name) VALUES ('a')")
        connection.commit()
        connection.close()

        service = BackupService(session)
        info = service.create_backup(directory=str(tmp_path))
        session.flush()
        service.restore_backup(info.path)
        session.flush()
    finally:
        os.environ["MOBIX_DATABASE_FILE"] = original or ""

    entries = AuditService(session).list(action="RESTORE_PERFORMED", limit=50)
    assert any(e.details and info.name in e.details for e in entries)


def test_restore_refuses_same_file(session, tmp_path):
    service = BackupService(session)
    with pytest.raises(BackupError):
        service.restore_backup(_db_file_for_test())


def _db_file_for_test():
    from app.services.backup_service import _db_path

    return _db_path()


# ---- Backup: retention ------------------------------------------------------


def test_prune_backups_keeps_newest(session, tmp_path):
    service = BackupService(session)
    for i in range(4):
        info = service.create_backup(directory=str(tmp_path))
        stamp = datetime.now() - timedelta(hours=i + 1)
        os.utime(info.path, (stamp.timestamp(), stamp.timestamp()))
    session.flush()

    removed = service.prune_backups(2, directory=str(tmp_path))
    assert removed == 2
    remaining = service.list_backups(directory=str(tmp_path))
    assert len(remaining) == 2


def test_auto_backup_skips_when_disabled(session, tmp_path):
    settings = SettingsService(session)
    settings.set("backup_auto_enabled", "0", category="backup")
    session.flush()
    result = BackupService(session).auto_backup_if_due(now=datetime.now())
    assert result is None


def test_auto_backup_runs_when_due(session, tmp_path):
    settings = SettingsService(session)
    settings.set_many(
        {
            "backup_auto_enabled": "1",
            "backup_auto_interval_hours": "24",
            "backup_directory": str(tmp_path),
            "backup_retention_count": "5",
        },
        category="backup",
    )
    session.flush()

    service = BackupService(session)
    info = service.auto_backup_if_due(now=datetime.now())
    assert info is not None and info.path.exists()

    again = service.auto_backup_if_due(now=datetime.now())
    assert again is None
    assert settings.get("backup_last_run") != ""


# ---- Backup: permissions ----------------------------------------------------


def test_cashier_cannot_create_backup(session, tmp_path):
    cashier = _make_user(session, "p13_cashbak", "Cashier")
    with pytest.raises(PermissionDeniedError):
        BackupService(session, cashier).create_backup(directory=str(tmp_path))


def test_manager_cannot_restore(session, tmp_path):
    manager = _make_user(session, "p13_mgrbak", "Manager")
    service = BackupService(session)
    info = service.create_backup(directory=str(tmp_path))
    session.flush()
    with pytest.raises(PermissionDeniedError):
        BackupService(session, manager).restore_backup(info.path)


def test_owner_can_backup(session, tmp_path):
    owner = InitializationService(session).create_owner(
        "p13_ownbak", hash_password("boss1234"), "Boss"
    )
    session.flush()
    service = BackupService(session, owner)
    info = service.create_backup(directory=str(tmp_path))
    assert info.path.exists()


# ---- Import / export --------------------------------------------------------


def _write_csv(path: Path, columns: list[str], rows: list[list]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        writer.writerows(rows)


def test_export_products_csv(session, tmp_path):
    _create_product(session, "P13-EXP-1", "Export Phone")
    path = tmp_path / "products.csv"
    result = ImportExportService(session).export("products", "csv", path)
    assert result == path
    with path.open("r", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
    assert rows and rows[0]["sku"] == "P13-EXP-1"


def test_export_customers_and_suppliers(session, tmp_path):
    for entity in ("customers", "suppliers"):
        path = ImportExportService(session).export(entity, "csv", tmp_path / f"{entity}.csv")
        assert path.exists() and path.stat().st_size > 0


def test_export_xlsx(session, tmp_path):
    _create_product(session, "P13-EXP-XLSX", "Excel Product")
    path = ImportExportService(session).export("products", "xlsx", tmp_path / "p.xlsx")
    assert path.exists() and path.stat().st_size > 0


def test_export_audit_logged(session, tmp_path):
    path = ImportExportService(session).export("customers", "csv", tmp_path / "c.csv")
    session.flush()
    entries = AuditService(session).list(action=AUDIT_DATA_EXPORTED, limit=50)
    assert any(
        e.entity == "Export"
        and e.entity_id == "customers"
        and e.details
        and path.name in e.details
        for e in entries
    )


def test_import_products_creates_and_updates(session, tmp_path):
    owner = InitializationService(session).create_owner(
        "p13_impboss", hash_password("boss1234"), "Boss"
    )
    ProductService(session, owner).create(
        ProductData(sku="P13-IMP-1", name="Old Name", selling_price=10)
    )
    session.flush()

    csv_path = tmp_path / "products.csv"
    _write_csv(
        csv_path,
        ["sku", "name", "product_type", "cost_price", "selling_price", "category", "brand"],
        [
            ["P13-IMP-1", "New Name", "NON_SERIALIZED", "5", "99.5", "P13-Cat-Phones", "P13-Brand-Sam"],
            ["P13-IMP-2", "Brand New", "NON_SERIALIZED", "8", "120", "", ""],
        ],
    )
    result = ImportExportService(session, owner).import_data("products", csv_path)
    session.flush()
    session.expire_all()

    assert result.imported == 1
    assert result.updated == 1
    assert result.errors == []

    first = session.scalar(select(Product).where(Product.sku == "P13-IMP-1"))
    assert first.name == "New Name"
    assert float(first.selling_price) == 99.5
    assert first.category is not None and first.category.name == "P13-Cat-Phones"
    assert first.brand is not None and first.brand.name == "P13-Brand-Sam"

    second = session.scalar(select(Product).where(Product.sku == "P13-IMP-2"))
    assert second is not None


def test_import_products_reports_row_errors(session, tmp_path):
    csv_path = tmp_path / "products.csv"
    _write_csv(
        csv_path,
        ["sku", "name", "selling_price"],
        [
            ["P13-ERR-1", "Good Row", "25"],
            ["", "Missing Sku", "5"],
            ["P13-ERR-2", "Bad Price", "not-a-number"],
        ],
    )
    result = ImportExportService(session).import_data("products", csv_path)
    session.flush()

    assert result.imported == 1
    assert len(result.errors) == 2
    assert any("SKU is required" in message for _, message in result.errors)
    assert any("not a valid number" in message for _, message in result.errors)


def test_import_xlsx_round_trip(session, tmp_path):
    _create_product(session, "P13-RT-1", "Round Trip")
    exported = ImportExportService(session).export("products", "xlsx", tmp_path / "rt.xlsx")
    result = ImportExportService(session).import_data("products", exported, fmt="xlsx")
    session.flush()
    assert result.updated >= 1


def test_import_audit_logged(session, tmp_path):
    csv_path = tmp_path / "customers.csv"
    _write_csv(
        csv_path,
        ["customer_code", "name", "phone"],
        [["C13-IMP-1", "Imported Customer", "03000000001"]],
    )
    ImportExportService(session).import_data("customers", csv_path)
    session.flush()
    entries = AuditService(session).list(action=AUDIT_DATA_IMPORTED, limit=50)
    assert any(e.entity == "Import" and e.entity_id == "customers" for e in entries)


def test_import_missing_file_raises(session, tmp_path):
    with pytest.raises(BackupError):
        ImportExportService(session).import_data("products", tmp_path / "missing.csv")


# ---- Import/export permissions ----------------------------------------------


def test_cashier_denied_export_and_import(session, tmp_path):
    cashier = _make_user(session, "p13_cashie", "Cashier")
    path = tmp_path / "products.csv"
    with pytest.raises(PermissionDeniedError):
        ImportExportService(session, cashier).export("products", "csv", path)
    _write_csv(
        path,
        ["sku", "name"],
        [["P13-DENY-1", "Nope"]],
    )
    with pytest.raises(PermissionDeniedError):
        ImportExportService(session, cashier).import_data("products", path)


def test_manager_allowed_import_export(session, tmp_path):
    manager = _make_user(session, "p13_mgrie", "Manager")
    path = ImportExportService(session, manager).export("customers", "csv", tmp_path / "m.csv")
    assert path.exists()
    _write_csv(
        tmp_path / "in.csv",
        ["customer_code", "name"],
        [["C13-MGR-1", "Manager Import"]],
    )
    result = ImportExportService(session, manager).import_data("customers", tmp_path / "in.csv")
    session.flush()
    assert result.imported == 1

