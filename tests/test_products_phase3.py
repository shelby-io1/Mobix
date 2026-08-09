"""Phase 3 tests: categories, brands, products, filters, images."""

from __future__ import annotations

import pytest

from app.core.exceptions import DuplicateError, NotFoundError, ValidationError
from app.models.enums import ProductType
from app.services.brand_service import BrandService
from app.services.category_service import CategoryService
from app.services.inventory_service import InventoryService
from app.services.product_service import ProductData, ProductService


@pytest.fixture()
def catalog(session):
    cat = CategoryService(session)
    brand = BrandService(session)
    apple = brand.create("Apple", "Premium smartphones")
    samsung = brand.create("Samsung")
    phones = cat.create("Smartphones", "Mobile phones")
    acc = cat.create("Accessories", "Cables, chargers, covers")
    return {"apple": apple, "samsung": samsung, "phones": phones, "acc": acc}


def make_product(sku="SKU-3001", **overrides) -> ProductData:
    values = dict(
        sku=sku,
        name="Product",
        product_type=ProductType.NON_SERIALIZED,
        selling_price=1000,
        cost_price=600,
        minimum_stock=3,
    )
    values.update(overrides)
    return ProductData(**values)


def test_category_crud(session):
    service = CategoryService(session)
    created = service.create("Tablets", "Slates")
    assert created.id is not None
    updated = service.update(created.id, "Tablets & Pads", "Slates and iPads")
    assert updated.name == "Tablets & Pads"
    service.deactivate(created.id)
    assert service.get(created.id).active is False
    service.activate(created.id)
    assert service.get(created.id).active is True


def test_duplicate_category_rejected(session):
    service = CategoryService(session)
    service.create("Speakers")
    with pytest.raises(DuplicateError):
        service.create("Speakers")


def test_brand_crud(session):
    service = BrandService(session)
    created = service.create("Anker", "Chargers & cables")
    assert service.get(created.id).name == "Anker"
    service.deactivate(created.id)
    assert service.get(created.id).active is False


def test_product_with_brand_and_category(session, catalog):
    service = ProductService(session)
    product = service.create(
        make_product(
            sku="SKU-P3-1",
            name="iPhone 15",
            brand_id=catalog["apple"].id,
            category_id=catalog["phones"].id,
            product_type=ProductType.SERIALIZED,
        )
    )
    details = service.get_details(product.id)
    assert details.product.brand.name == "Apple"
    assert details.product.category.name == "Smartphones"
    assert details.product.product_type == ProductType.SERIALIZED
    assert details.stock == 0


def test_list_filtered_by_category_brand_type(session, catalog):
    service = ProductService(session)
    service.create(make_product(
        sku="SKU-P3-2", name="iPhone", brand_id=catalog["apple"].id,
        category_id=catalog["phones"].id, product_type=ProductType.SERIALIZED,
    ))
    service.create(make_product(
        sku="SKU-P3-3", name="Type-C Cable", brand_id=catalog["samsung"].id,
        category_id=catalog["acc"].id,
    ))

    phones = service.list_filtered(category_id=catalog["phones"].id)
    assert [p.name for p in phones] == ["iPhone"]

    apple = service.list_filtered(brand_id=catalog["apple"].id)
    assert [p.name for p in apple] == ["iPhone"]

    serialized = service.list_filtered(product_type=ProductType.SERIALIZED)
    assert [p.name for p in serialized] == ["iPhone"]


def test_list_filtered_search(session, catalog):
    service = ProductService(session)
    service.create(make_product(sku="SKU-P3-4", name="Samsung A54"))
    service.create(make_product(sku="SKU-P3-5", name="Oppo F9"))
    found = service.list_filtered(search="samsung")
    assert [p.name for p in found] == ["Samsung A54"]


def test_deactivate_hides_product_from_default_list(session, catalog):
    service = ProductService(session)
    product = service.create(make_product(sku="SKU-P3-6", name="Temp"))
    assert any(p.id == product.id for p in service.list_filtered())
    service.deactivate(product.id)
    assert not any(p.id == product.id for p in service.list_filtered())
    assert any(p.id == product.id for p in service.list_filtered(include_inactive=True))


def test_warranty_requires_duration(session):
    service = ProductService(session)
    with pytest.raises(ValidationError):
        service.create(make_product(sku="SKU-P3-7", warranty_enabled=True, warranty_duration_days=None))


def test_stock_helpers_for_serialized_and_plain(session, catalog):
    service = ProductService(session)
    plain = service.create(make_product(sku="SKU-P3-8", name="Cable"))
    serialized = service.create(make_product(
        sku="SKU-P3-9", name="Phone", product_type=ProductType.SERIALIZED,
    ))
    inventory = InventoryService(session)
    assert inventory.stock_for_product(plain) == 0
    assert inventory.stock_for_product(serialized) == 0
    stock_map = inventory.stock_for_products([plain, serialized])
    assert stock_map[plain.id] == 0 and stock_map[serialized.id] == 0


def test_image_add_and_remove(tmp_path, session, catalog):
    image_file = tmp_path / "photo.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8)

    service = ProductService(session)
    product = service.create(make_product(sku="SKU-P3-IMG", name="With image"))
    images = service.add_images(product.id, [str(image_file)])
    assert len(images) == 1
    assert service.list_images(product.id)[0].path.endswith(".png")

    image_id = service.list_images(product.id)[0].id
    service.remove_image(image_id)
    assert service.list_images(product.id) == []


def test_image_unknown_file_rejected(session, catalog):
    service = ProductService(session)
    product = service.create(make_product(sku="SKU-P3-IMG2", name="No image"))
    with pytest.raises(ValidationError):
        service.add_images(product.id, ["C:/does/not/exist.png"])


def test_update_barcode_conflict(session, catalog):
    service = ProductService(session)
    first = service.create(make_product(sku="SKU-P3-10", barcode="BC-111"))
    service.create(make_product(sku="SKU-P3-11", barcode="BC-222"))
    with pytest.raises(DuplicateError):
        service.update(first.id, make_product(sku="SKU-P3-10", barcode="BC-222"))
