"""Import/export service: products, customers and suppliers via CSV/Excel.

Exports are written with a UTF-8 BOM so Microsoft Excel opens them
correctly. Imports upsert by natural key (SKU for products, code for
customers/suppliers) and report per-row errors without losing valid rows.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ..core.config import get_paths
from ..core.constants import AUDIT_DATA_EXPORTED, AUDIT_DATA_IMPORTED
from ..core.exceptions import BackupError, ValidationError
from ..models.brand import Brand
from ..models.category import Category
from ..models.customer import Customer
from ..models.enums import ProductType
from ..models.product import Product
from ..models.supplier import Supplier
from ..repositories.catalog_repository import BrandRepository, CategoryRepository
from ..repositories.customer_repository import CustomerRepository
from ..repositories.product_repository import ProductRepository
from ..repositories.purchase_repository import SupplierRepository
from .audit_service import AuditService
from .base import ServiceBase

try:
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Font, PatternFill

    OPENPYXL_AVAILABLE = True
except ImportError:  # pragma: no cover
    OPENPYXL_AVAILABLE = False

ENTITIES = ("products", "customers", "suppliers")
FORMATS = ("csv", "xlsx")

COLUMNS: dict[str, list[str]] = {
    "products": [
        "sku", "name", "product_type", "barcode", "category", "brand",
        "cost_price", "selling_price", "minimum_stock", "reorder_quantity",
        "warranty_enabled", "warranty_days", "description", "active",
    ],
    "customers": [
        "customer_code", "name", "phone", "email", "address",
        "credit_limit", "notes", "active",
    ],
    "suppliers": [
        "supplier_code", "name", "phone", "email", "address",
        "payment_terms", "notes", "active",
    ],
}


@dataclass
class ImportResult:
    entity: str
    imported: int = 0
    updated: int = 0
    errors: list[tuple[int, str]] = field(default_factory=list)

    @property
    def skipped(self) -> int:
        return len(self.errors)


def _as_bool(value) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value, default: int = 0) -> int:
    if value is None or str(value).strip() == "":
        return default
    return int(float(str(value).strip()))


def _as_text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _maybe_float(value, row: int) -> float:
    if value is None or str(value).strip() == "":
        return 0.0
    try:
        return float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"'{value}' is not a valid number.") from exc


class ImportExportService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.product_repo = ProductRepository(self.session)
        self.customer_repo = CustomerRepository(self.session)
        self.supplier_repo = SupplierRepository(self.session)
        self.category_repo = CategoryRepository(self.session)
        self.brand_repo = BrandRepository(self.session)

    # ---- Validation helpers --------------------------------------------
    def _valid_entity(self, entity: str) -> str:
        if entity not in ENTITIES:
            raise BackupError(f"Unknown entity '{entity}'. Use one of {list(ENTITIES)}.")
        return entity

    def _valid_format(self, fmt: str) -> str:
        fmt = fmt.lower()
        if fmt not in FORMATS:
            raise BackupError("Unsupported format. Use 'csv' or 'xlsx'.")
        return fmt

    # ---- Export ---------------------------------------------------------
    def export(self, entity: str, fmt: str, path: str | Path | None = None) -> Path:
        """Export an entity to a CSV/XLSX file and return its path."""
        self.require_permission("IMPORT_EXPORT")
        entity = self._valid_entity(entity)
        fmt = self._valid_format(fmt)

        if path is None:
            out_dir = get_paths().exports_dir
            out_dir.mkdir(parents=True, exist_ok=True)
            out_path = out_dir / self._default_filename(entity, fmt)
        else:
            out_path = Path(path).expanduser()
            if out_path.suffix.lower() not in (".csv", ".xlsx"):
                out_path = out_path / self._default_filename(entity, fmt)
            out_path.parent.mkdir(parents=True, exist_ok=True)

        columns = COLUMNS[entity]
        rows = self._export_rows(entity)
        if fmt == "csv":
            self._write_csv(out_path, columns, rows)
        else:
            self._write_xlsx(out_path, columns, rows)

        AuditService(self.session, self.current_user).log(
            AUDIT_DATA_EXPORTED,
            "Export",
            entity,
            f"Exported {len(rows)} {entity} to {out_path.name}",
        )
        self.session.flush()
        return out_path

    def _default_filename(self, entity: str, fmt: str) -> str:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"{entity}_{stamp}.{fmt}"

    def _export_rows(self, entity: str) -> list[list]:
        if entity == "products":
            return [
                [
                    p.sku, p.name,
                    p.product_type.value if p.product_type else "NON_SERIALIZED",
                    p.barcode or "", p.category.name if p.category else "",
                    p.brand.name if p.brand else "",
                    float(p.cost_price or 0), float(p.selling_price or 0),
                    int(p.minimum_stock or 0), int(p.reorder_quantity or 0),
                    "yes" if p.warranty_enabled else "no",
                    p.warranty_duration_days or 0, p.description or "",
                    "yes" if p.active else "no",
                ]
                for p in self.session.query(Product).order_by(Product.sku).all()
            ]
        if entity == "customers":
            return [
                [
                    c.customer_code, c.name, c.phone or "", c.email or "",
                    c.address or "", float(c.credit_limit or 0), c.notes or "",
                    "yes" if c.active else "no",
                ]
                for c in self.session.query(Customer).order_by(Customer.customer_code).all()
            ]
        return [
            [
                s.supplier_code, s.name, s.phone or "", s.email or "",
                s.address or "", s.payment_terms or "", s.notes or "",
                "yes" if s.active else "no",
            ]
            for s in self.session.query(Supplier).order_by(Supplier.supplier_code).all()
        ]

    # ---- Import ---------------------------------------------------------
    def import_data(self, entity: str, path: str | Path, fmt: str | None = None) -> ImportResult:
        """Upsert records from a CSV/XLSX file; missing values keep existing data."""
        self.require_permission("IMPORT_EXPORT")
        entity = self._valid_entity(entity)
        source = Path(path).expanduser()
        if not source.exists() or not source.is_file():
            raise BackupError(f"Import file not found: {source}")
        fmt = (fmt or source.suffix.lower().lstrip(".")).lower()
        if fmt == "xls":
            fmt = "xlsx"
        if fmt not in FORMATS:
            raise BackupError("Unsupported format. Use .csv or .xlsx.")

        records = self._read_rows(source, fmt)
        columns = COLUMNS[entity]
        for record in records:
            for key in list(record):
                if key.strip().lower() not in columns:
                    record.pop(key)

        result = ImportResult(entity=entity)
        if entity == "products":
            self._import_products(records, result)
        elif entity == "customers":
            self._import_customers(records, result)
        else:
            self._import_suppliers(records, result)

        AuditService(self.session, self.current_user).log(
            AUDIT_DATA_IMPORTED,
            "Import",
            entity,
            f"Imported {result.imported} new, updated {result.updated}, "
            f"{len(result.errors)} errors",
        )
        self.session.flush()
        return result

    # ---- Products upsert -------------------------------------------------
    def _import_products(self, records: list[dict], result: ImportResult) -> None:
        for row_number, row in enumerate(records, start=2):
            sku = _as_text(row.get("sku"))
            if not sku:
                result.errors.append((row_number, "SKU is required."))
                continue
            name = _as_text(row.get("name"))
            if not name:
                result.errors.append((row_number, "Name is required."))
                continue

            existing = self.product_repo.get_by_sku(sku)
            barcode = _as_text(row.get("barcode"))
            if barcode and existing is None:
                match = self.product_repo.get_by_barcode(barcode)
                if match is not None:
                    result.errors.append(
                        (row_number, f"Barcode '{barcode}' already belongs to SKU '{match.sku}'.")
                    )
                    continue

            category = self._resolve_category(_as_text(row.get("category")))
            brand = self._resolve_brand(_as_text(row.get("brand")))

            type_value = (_as_text(row.get("product_type")) or "NON_SERIALIZED").strip().upper()
            product_type = ProductType.NON_SERIALIZED
            for candidate in ProductType:
                if candidate.value == type_value:
                    product_type = candidate
                    break

            try:
                cost = _maybe_float(row.get("cost_price"), row_number)
                sell = _maybe_float(row.get("selling_price"), row_number)
            except ValidationError as exc:
                result.errors.append((row_number, str(exc)))
                continue

            values = {
                "sku": sku,
                "name": name,
                "product_type": product_type,
                "barcode": barcode,
                "description": _as_text(row.get("description")),
                "cost_price": cost,
                "selling_price": sell,
                "minimum_stock": _as_int(row.get("minimum_stock")),
                "reorder_quantity": _as_int(row.get("reorder_quantity")),
                "warranty_enabled": _as_bool(row.get("warranty_enabled")),
                "warranty_duration_days": _as_int(row.get("warranty_days")) or None,
                "active": _as_bool(row.get("active")) or True,
            }

            if existing:
                self._apply_product(existing, values, category, brand)
                self.session.flush()
                result.updated += 1
            else:
                product = Product(
                    **values,
                    category_id=category.id if category else None,
                    brand_id=brand.id if brand else None,
                )
                self.session.add(product)
                self.session.flush()
                result.imported += 1

    def _apply_product(
        self,
        product: Product,
        values: dict,
        category: Category | None,
        brand: Brand | None,
    ) -> None:
        for key, value in values.items():
            if value is None:
                continue
            if getattr(product, key) != value:
                setattr(product, key, value)
        if category is not None and product.category_id != category.id:
            product.category_id = category.id
        if brand is not None and product.brand_id != brand.id:
            product.brand_id = brand.id

    # ---- Customers / suppliers upsert -------------------------------------
    def _import_customers(self, records: list[dict], result: ImportResult) -> None:
        for row_number, row in enumerate(records, start=2):
            code = _as_text(row.get("customer_code"))
            if not code:
                result.errors.append((row_number, "Customer code is required."))
                continue
            name = _as_text(row.get("name"))
            if not name:
                result.errors.append((row_number, "Name is required."))
                continue
            try:
                credit_limit = _maybe_float(row.get("credit_limit"), row_number)
            except ValidationError as exc:
                result.errors.append((row_number, str(exc)))
                continue

            existing = self.customer_repo.get_by_code(code)
            values = {
                "name": name,
                "phone": _as_text(row.get("phone")),
                "email": _as_text(row.get("email")),
                "address": _as_text(row.get("address")),
                "notes": _as_text(row.get("notes")),
                "credit_limit": credit_limit,
                "active": _as_bool(row.get("active")) or True,
            }
            if existing:
                self._apply_values(existing, values)
                self.session.flush()
                result.updated += 1
            else:
                self.session.add(Customer(customer_code=code, **values))
                self.session.flush()
                result.imported += 1

    def _import_suppliers(self, records: list[dict], result: ImportResult) -> None:
        for row_number, row in enumerate(records, start=2):
            code = _as_text(row.get("supplier_code"))
            if not code:
                result.errors.append((row_number, "Supplier code is required."))
                continue
            name = _as_text(row.get("name"))
            if not name:
                result.errors.append((row_number, "Name is required."))
                continue

            existing = self.supplier_repo.get_by_code(code)
            values = {
                "name": name,
                "phone": _as_text(row.get("phone")),
                "email": _as_text(row.get("email")),
                "address": _as_text(row.get("address")),
                "payment_terms": _as_text(row.get("payment_terms")),
                "notes": _as_text(row.get("notes")),
                "active": _as_bool(row.get("active")) or True,
            }
            if existing:
                self._apply_values(existing, values)
                self.session.flush()
                result.updated += 1
            else:
                self.session.add(Supplier(supplier_code=code, **values))
                self.session.flush()
                result.imported += 1

    def _apply_values(self, record, values: dict) -> None:
        for key, value in values.items():
            if value is not None:
                setattr(record, key, value)

    # ---- Category / brand resolution --------------------------------------
    def _resolve_category(self, name: str | None) -> Category | None:
        if not name:
            return None
        category = self.category_repo.get_by_name(name)
        if category is None:
            category = Category(name=name)
            self.session.add(category)
            self.session.flush()
        return category

    def _resolve_brand(self, name: str | None) -> Brand | None:
        if not name:
            return None
        brand = self.brand_repo.get_by_name(name)
        if brand is None:
            brand = Brand(name=name)
            self.session.add(brand)
            self.session.flush()
        return brand

    # ---- Readers / writers ------------------------------------------------
    def _read_rows(self, path: Path, fmt: str) -> list[dict]:
        if fmt == "csv":
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                return [dict(row) for row in csv.DictReader(handle)]
        if not OPENPYXL_AVAILABLE:
            raise BackupError("openpyxl is not installed. Run 'pip install openpyxl'.")
        workbook = load_workbook(str(path), read_only=True, data_only=True)
        sheet = workbook.active
        iterator = sheet.iter_rows(values_only=True)
        try:
            header = next(iterator)
        except StopIteration:
            return []
        rows: list[dict] = []
        for row in iterator:
            if all(value is None or str(value).strip() == "" for value in row):
                continue
            rows.append(
                {
                    (str(header[i]).strip() if header[i] is not None else ""): (
                        row[i] if i < len(row) else None
                    )
                    for i in range(len(header))
                }
            )
        workbook.close()
        return rows

    def _write_csv(self, path: Path, columns: list[str], rows: list[list]) -> None:
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(columns)
            writer.writerows(rows)

    def _write_xlsx(self, path: Path, columns: list[str], rows: list[list]) -> None:
        if not OPENPYXL_AVAILABLE:
            raise BackupError("openpyxl is not installed. Run 'pip install openpyxl'.")
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Export"
        header_fill = PatternFill("solid", fgColor="2C3E50")
        header_font = Font(color="FFFFFF", bold=True)
        for col, name in enumerate(columns, start=1):
            cell = sheet.cell(row=1, column=col, value=name)
            cell.font = header_font
            cell.fill = header_fill
        for row_index, row in enumerate(rows, start=2):
            for col_index in range(len(columns)):
                sheet.cell(row=row_index, column=col_index + 1, value=row[col_index])
        workbook.save(str(path))
