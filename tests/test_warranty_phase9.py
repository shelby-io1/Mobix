"""Phase 9 tests: warranties, claims and repairs."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.core.exceptions import BusinessRuleError, InsufficientStockError, ValidationError
from app.models.enums import (
    MovementType,
    ProductType,
    RepairStatus,
    UnitStatus,
    WarrantyClaimStatus,
    WarrantyStatus,
)
from app.services.customer_service import CustomerData, CustomerService
from app.services.inventory_service import InventoryService
from app.services.product_service import ProductData, ProductService
from app.services.purchase_service import PurchaseData, PurchaseItemData, PurchaseService
from app.services.repair_service import RepairData, RepairService
from app.services.sale_service import CartItemData, SaleData, SalePaymentData, SaleService
from app.services.unit_service import UnitData
from app.services.warranty_service import WarrantyData, WarrantyService


# ---- Helpers (mirror helpers in earlier phase test files) ----
_customer_seq = 0


def make_customer(session, name="Warranty Customer") -> object:
    global _customer_seq
    _customer_seq += 1
    return CustomerService(session).create(
        CustomerData(customer_code=f"CUS-P9-{_customer_seq}", name=name)
    )


def create_product(session, sku, product_type=ProductType.SERIALIZED, selling_price=10000,
                   warranty_days=None):
    kwargs = {}
    if warranty_days:
        kwargs["warranty_enabled"] = True
        kwargs["warranty_duration_days"] = warranty_days
    return ProductService(session).create(
        ProductData(
            sku=sku,
            name=sku,
            selling_price=selling_price,
            cost_price=6000,
            product_type=product_type,
            **kwargs,
        )
    )


def create_accessory(session, sku="PART", price=25000):
    return ProductService(session).create(
        ProductData(sku=sku, name=f"{sku} part", selling_price=price, cost_price=price,
                    product_type=ProductType.NON_SERIALIZED)
    )


def stock_up(session, product_id, quantity):
    product = ProductService(session).get(product_id)
    PurchaseService(session).create_purchase(
        PurchaseData(supplier_id=None, items=[PurchaseItemData(product_id=product_id, quantity=quantity,
                                             cost_price=6000)])
    )
    return product


def stock_up_serialized(session, product_id, imeis):
    product = ProductService(session).get(product_id)
    PurchaseService(session).create_purchase(
        PurchaseData(supplier_id=None, items=[
            PurchaseItemData(
                product_id=product_id,
                quantity=len(imeis),
                cost_price=6000,
                units=[UnitData(imei1=imei) for imei in imeis],
            )
        ])
    )
    return product


def sell_serialized(session, product_id, imei, customer_id=None, price=None):
    product = ProductService(session).get(product_id)
    units = InventoryService(session).unit_repo.available_for_product(product_id)
    unit = next(u for u in units if u.imei1 == imei)
    kwargs = {}
    if price is not None:
        kwargs["selling_price"] = price
    return SaleService(session).create_sale(
        SaleData(
            customer_id=customer_id,
            items=[CartItemData(product_id=product_id, quantity=1, unit_ids=[unit.id], **kwargs)],
            payments=[SalePaymentData(amount=price or 10000)],
        )
    )


def make_sale(session, product_id, customer_id, imei, price=10000):
    product = ProductService(session).get(product_id)
    units = InventoryService(session).unit_repo.available_for_product(product_id)
    unit = next(u for u in units if u.imei1 == imei)
    return SaleService(session).create_sale(
        SaleData(
            customer_id=customer_id,
            items=[CartItemData(product_id=product_id, quantity=1, unit_ids=[unit.id], selling_price=price)],
            payments=[SalePaymentData(amount=price)],
        )
    )


def setup_warranty_phone(session, warranty_days=365, sku="SKU-P9-W"):
    global _customer_seq
    _customer_seq += 1
    customer = make_customer(session, f"Warranty Customer {_customer_seq}")
    phone = create_product(session, sku, warranty_days=warranty_days)
    imei = f"35123456789{9000 + _customer_seq:04d}"
    stock_up_serialized(session, phone.id, [imei])
    sale = make_sale(session, phone.id, customer.id, imei)
    return customer, phone, sale


# ---- Warranty tracking ----
def test_warranty_auto_created_on_serialized_sale(session):
    customer, phone, sale = setup_warranty_phone(session)
    session.flush()
    service = WarrantyService(session)
    warranties = service.list()
    assert len(warranties) == 1
    warranty = warranties[0]
    assert warranty.product_id == phone.id
    assert warranty.customer_id == customer.id
    assert warranty.sale_id == sale.id
    assert warranty.product_unit_id is not None
    assert WarrantyStatus(warranty.status) == WarrantyStatus.ACTIVE
    assert warranty.warranty_start == sale.sale_date.date()
    assert warranty.warranty_end == sale.sale_date.date() + timedelta(days=365)
    unit = InventoryService(session).unit_repo.get(warranty.product_unit_id)
    assert unit.warranty_start == warranty.warranty_start
    assert unit.warranty_end == warranty.warranty_end


def test_no_warranty_when_duration_zero(session):
    customer = make_customer(session)
    phone = create_product(session, "SKU-P9-NOW", warranty_days=0)
    stock_up_serialized(session, phone.id, ["351234567890901"])
    make_sale(session, phone.id, customer.id, "351234567890901")
    session.flush()
    assert WarrantyService(session).list() == []


def test_no_warranty_for_non_serialized_sale(session):
    customer = make_customer(session)
    product = create_product(session, "SKU-P9-NS",
                             product_type=ProductType.NON_SERIALIZED, warranty_days=30)
    stock_up(session, product.id, 5)
    sale = SaleService(session).create_sale(
        SaleData(
            customer_id=customer.id,
            items=[CartItemData(product_id=product.id, quantity=1)],
            payments=[SalePaymentData(amount=10000)],
        )
    )
    session.flush()
    # Non-serialized products get no warranty (no unit/IMEI to track).
    assert WarrantyService(session).list() == []
    assert sale is not None


def test_expire_overdue_and_upcoming(session):
    customer, phone, sale = setup_warranty_phone(session, warranty_days=30)
    session.flush()
    service = WarrantyService(session)
    warranty = service.list()[0]
    warranty.warranty_end = date.today() - timedelta(days=1)
    session.flush()
    assert service.expire_overdue() == 1
    assert WarrantyStatus(warranty.status) == WarrantyStatus.EXPIRED

    warranty.status = WarrantyStatus.ACTIVE.value
    warranty.warranty_end = date.today() + timedelta(days=10)
    session.flush()
    upcoming = service.expiring_within(15)
    assert any(w.id == warranty.id for w in upcoming)
    not_soon = service.expiring_within(5)
    assert not any(w.id == warranty.id for w in not_soon)


def test_manual_warranty_creation(session):
    product = create_product(session, "SKU-P9-MAN")
    stock_up_serialized(session, product.id, ["351234567890902"])
    units = InventoryService(session).unit_repo.available_for_product(product.id)
    warranty = WarrantyService(session).create(
        WarrantyData(product_id=product.id, product_unit_id=units[0].id, duration_days=90)
    )
    session.flush()
    assert warranty.warranty_end == warranty.warranty_start + timedelta(days=90)
    assert WarrantyService(session).list(search="SKU-P9-MAN")


# ---- Warranty claims ----
def test_file_and_resolve_claim(session):
    customer, phone, sale = setup_warranty_phone(session)
    session.flush()
    service = WarrantyService(session)
    warranty = service.list()[0]

    claim = service.file_claim(warranty.id, notes="Screen cracked")
    session.flush()
    assert WarrantyStatus(warranty.status) == WarrantyStatus.CLAIMED
    assert WarrantyClaimStatus(claim.status) == WarrantyClaimStatus.PENDING

    service.resolve_claim(claim.id, approved=True, resolution="Replace screen")
    session.flush()
    assert WarrantyClaimStatus(claim.status) == WarrantyClaimStatus.APPROVED
    assert claim.resolution == "Replace screen"


def test_claim_rejected_when_duplicate_or_expired(session):
    service = WarrantyService(session)
    warranty = setup_warranty_phone(session, sku="SKU-P9-W2")[2].warranties[0]
    service.file_claim(warranty.id)
    session.flush()
    with pytest.raises(BusinessRuleError):
        service.file_claim(warranty.id)

    expired_warranty = setup_warranty_phone(session, sku="SKU-P9-W3")[2].warranties[0]
    expired_warranty.warranty_end = date.today() - timedelta(days=1)
    session.flush()
    service.expire_overdue()
    with pytest.raises(BusinessRuleError):
        service.file_claim(expired_warranty.id)


def test_customer_history_includes_warranty_and_repair(session):
    customer, phone, sale = setup_warranty_phone(session, sku="SKU-P9-CUST")
    session.flush()
    assert len(customer.warranties) == 1
    assert customer.warranties[0].product_id == phone.id
    assert customer.warranties[0].sale_id == sale.id

    repair = create_repair(session, customer.id)
    session.flush()
    assert any(r.id == repair.id for r in customer.repairs)
    assert customer.repairs[0].customer_id == customer.id


# ---- Repairs: tickets ----
def create_repair(session, customer_id=None, charge=0, device="iPhone 14"):
    return RepairService(session).create(
        RepairData(customer_id=customer_id, device_name=device,
                   problem_description="Broken screen", estimated_cost=30000,
                   expected_date=date.today() + timedelta(days=3))
    )


def test_repair_ticket_numbering_and_listing(session):
    customer = make_customer(session, "Repair Customer")
    r1 = create_repair(session, customer.id)
    r2 = create_repair(session, customer.id)
    session.flush()
    assert r1.ticket_number == "REP-000001"
    assert r2.ticket_number == "REP-000002"
    assert RepairStatus(r1.status) == RepairStatus.RECEIVED
    assert len(RepairService(session).list(search="iPhone")) == 2
    assert len(RepairService(session).list(search="Missing")) == 0


def test_repair_requires_device_name(session):
    with pytest.raises(ValidationError):
        RepairService(session).create(RepairData(device_name="  "))


# ---- Repairs: parts consumption ----
def test_consume_part_decreases_inventory(session):
    part = create_accessory(session, "SCREEN")
    stock_up(session, part.id, 5)
    repair = create_repair(session)
    session.flush()
    stock_before = InventoryService(session).stock_for_product(part)
    service = RepairService(session)
    service.consume_part(repair.id, part.id, 1, 25000)
    session.flush()
    assert InventoryService(session).stock_for_product(part) == stock_before - 1
    assert repair.parts_cost == pytest.approx(25000)
    assert len(repair.parts) == 1
    movements = InventoryService(session).list_movements(
        product_id=part.id, movement_type=MovementType.REPAIR_USAGE
    )
    assert len(movements) == 1
    assert movements[0].reference == repair.ticket_number
    assert movements[0].quantity == -1


def test_consume_part_insufficient_stock_rejected(session):
    part = create_accessory(session, "SCREEN2")
    stock_up(session, part.id, 2)
    repair = create_repair(session)
    session.flush()
    service = RepairService(session)
    with pytest.raises(InsufficientStockError):
        service.consume_part(repair.id, part.id, 3, 25000)
    assert len(repair.parts) == 0


def test_consume_serialized_part_rejected(session):
    phone = create_product(session, "SKU-P9-SP", warranty_days=0)
    stock_up_serialized(session, phone.id, ["351234567890903"])
    repair = create_repair(session)
    session.flush()
    with pytest.raises(ValidationError):
        RepairService(session).consume_part(repair.id, phone.id, 1, 5000)


def test_remove_part_restores_inventory(session):
    part = create_accessory(session, "SCREEN3")
    stock_up(session, part.id, 5)
    repair = create_repair(session)
    session.flush()
    service = RepairService(session)
    used = service.consume_part(repair.id, part.id, 2, 25000)
    session.flush()
    assert InventoryService(session).stock_for_product(part) == 3
    service.remove_part(repair.id, used.id)
    session.flush()
    assert InventoryService(session).stock_for_product(part) == 5
    assert repair.parts_cost == pytest.approx(0)
    assert repair.parts == []
    movements = InventoryService(session).list_movements(
        product_id=part.id, movement_type=MovementType.REPAIR_RETURN
    )
    assert len(movements) == 1
    assert movements[0].quantity == 2


# ---- Repairs: statuses and profit ----
def test_status_transitions_and_profit(session):
    part = create_accessory(session, "SCREEN4")
    stock_up(session, part.id, 5)
    repair = create_repair(session)
    session.flush()
    service = RepairService(session)
    service.update_details(repair.id, customer_charge=50000, other_costs=10000)
    service.consume_part(repair.id, part.id, 1, 25000)
    session.flush()

    service.change_status(repair.id, RepairStatus.DIAGNOSING)
    service.change_status(repair.id, RepairStatus.IN_REPAIR)
    service.change_status(repair.id, RepairStatus.READY)
    assert repair.completed_date is not None
    service.change_status(repair.id, RepairStatus.DELIVERED)
    session.flush()
    assert repair.delivered_date is not None
    assert repair.final_cost == pytest.approx(50000)
    assert repair.profit == pytest.approx(50000 - 25000 - 10000)

    # No further transitions from DELIVERED.
    with pytest.raises(BusinessRuleError):
        service.change_status(repair.id, RepairStatus.READY)


def test_invalid_transition_rejected(session):
    repair = create_repair(session)
    session.flush()
    service = RepairService(session)
    with pytest.raises(BusinessRuleError):
        service.change_status(repair.id, RepairStatus.DELIVERED)  # skip READY
    assert RepairStatus(repair.status) == RepairStatus.RECEIVED


def test_cancel_restores_parts(session):
    part = create_accessory(session, "SCREEN5")
    stock_up(session, part.id, 4)
    repair = create_repair(session)
    session.flush()
    service = RepairService(session)
    service.consume_part(repair.id, part.id, 2, 25000)
    session.flush()
    assert InventoryService(session).stock_for_product(part) == 2
    service.change_status(repair.id, RepairStatus.CANCELLED)
    session.flush()
    session.expire_all()
    repair = RepairService(session).get(repair.id)
    assert InventoryService(session).stock_for_product(part) == 4
    assert repair.parts_cost == pytest.approx(0)
    assert repair.parts == []


def test_parts_blocked_after_delivery(session):
    part = create_accessory(session, "SCREEN6")
    stock_up(session, part.id, 4)
    repair = create_repair(session)
    session.flush()
    service = RepairService(session)
    service.update_details(repair.id, customer_charge=40000)
    service.change_status(repair.id, RepairStatus.DIAGNOSING)
    service.change_status(repair.id, RepairStatus.READY)
    service.change_status(repair.id, RepairStatus.DELIVERED)
    session.flush()
    with pytest.raises(BusinessRuleError):
        service.consume_part(repair.id, part.id, 1, 25000)
    with pytest.raises(BusinessRuleError):
        service.update_details(repair.id, notes="late note")


def test_repair_summary(session):
    part = create_accessory(session, "SCREEN7")
    stock_up(session, part.id, 10)
    customer = make_customer(session, "Repair Summary")
    r1 = create_repair(session, customer.id)
    service = RepairService(session)
    service.update_details(r1.id, customer_charge=50000)
    service.consume_part(r1.id, part.id, 1, 20000)
    service.change_status(r1.id, RepairStatus.DIAGNOSING)
    service.change_status(r1.id, RepairStatus.READY)
    service.change_status(r1.id, RepairStatus.DELIVERED)
    create_repair(session, customer.id)  # pending
    session.flush()

    summary = service.summary()
    assert summary["total"] == 2
    assert summary["pending"] == 1
    assert summary["revenue"] == pytest.approx(50000)
    assert summary["parts_cost"] == pytest.approx(20000)
    assert summary["profit"] == pytest.approx(30000)


def test_technicians_listing(session):
    from app.repositories.user_repository import RoleRepository
    from app.models.role import Role
    from app.models.user import User
    from app.services.audit_service import AuditService

    role_repo = RoleRepository(session)
    tech_role = role_repo.get_by_name("Technician")
    if tech_role is None:
        tech_role = Role(name="Technician", is_system=True)
        session.add(tech_role)
        session.flush()
    tech = User(username="tech1", password_hash="x", full_name="Tech One", role=tech_role)
    session.add(tech)
    session.flush()
    service = RepairService(session)
    techs = service.technicians()
    assert any(u.id == tech.id for u in techs)


def test_scenario_10_and_11(session):
    """Scenario 10: repair consumes part -> inventory decreases.
    Scenario 11: repair completed -> repair revenue/profit calculated."""
    part = create_accessory(session, "SCREEN8")
    stock_up(session, part.id, 3)
    repair = create_repair(session)
    session.flush()
    service = RepairService(session)
    service.update_details(repair.id, customer_charge=60000, other_costs=5000)
    service.consume_part(repair.id, part.id, 1, 30000)  # Scenario 10
    session.flush()
    assert InventoryService(session).stock_for_product(part) == 2

    service.change_status(repair.id, RepairStatus.READY)
    service.change_status(repair.id, RepairStatus.DELIVERED)  # Scenario 11
    session.flush()
    assert repair.profit == pytest.approx(60000 - 30000 - 5000)
    assert repair.final_cost == pytest.approx(60000)
