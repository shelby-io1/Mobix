"""Phase 12 tests: auth, users, roles/permissions, password hashing, audit."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.exceptions import (
    AuthenticationError,
    DuplicateError,
    PermissionDeniedError,
    ValidationError,
)
from app.core.security import hash_password, verify_password
from app.core.constants import AUDIT_LOGIN, AUDIT_USER_CREATED, AUDIT_ROLE_CREATED
from app.models.audit_log import AuditLog
from app.models.role import Role
from app.models.user import User
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService
from app.services.expense_service import ExpenseData, ExpenseService
from app.services.initialization_service import InitializationService
from app.services.product_service import ProductData, ProductService
from app.services.role_service import RoleData, RoleService
from app.services.user_service import UserData, UserService


# ---- Password hashing -------------------------------------------------------


def test_hash_password_round_trip():
    hashed = hash_password("secret123")
    assert hashed != "secret123"
    assert verify_password("secret123", hashed) is True
    assert verify_password("wrong", hashed) is False


def test_hash_password_is_salted():
    assert hash_password("same") != hash_password("same")


def test_hash_password_rejects_oversize():
    with pytest.raises(ValueError):
        hash_password("x" * 73)


def test_verify_password_tolerates_bad_hash():
    assert verify_password("pw", "not-a-hash") is False
    assert verify_password("pw", "") is False


# ---- Auth + first-run -------------------------------------------------------


def test_first_run_has_no_users(session):
    assert AuthService(session).has_users() is False


def test_create_owner_and_login(session):
    service = InitializationService(session)
    service.create_owner("p12_owner", hash_password("ownerpass"), "P12 Owner")
    session.commit()

    user = AuthService(session).authenticate("p12_owner", "ownerpass")
    assert user.username == "p12_owner"
    assert user.active is True
    assert user.role is not None and user.role.name == "Owner"

    with pytest.raises(AuthenticationError):
        AuthService(session).authenticate("p12_owner", "nope")
    with pytest.raises(AuthenticationError):
        AuthService(session).authenticate("p12_missing", "ownerpass")


def test_login_audit_entry(session):
    InitializationService(session).create_owner(
        "p12_audit", hash_password("pw123456"), "Audit User"
    )
    session.commit()
    AuthService(session).authenticate("p12_audit", "pw123456")
    session.commit()

    user = UserService(session).get_by_username("p12_audit")
    entries = AuditService(session).list(action=AUDIT_LOGIN, limit=50)
    assert any(
        e.entity_id == str(user.id) and e.user_id == user.id for e in entries
    )


def test_change_password_requires_old_password(session):
    InitializationService(session).create_owner(
        "p12_pass", hash_password("oldpass1"), "Pass User"
    )
    session.commit()
    auth = AuthService(session)
    user = auth.authenticate("p12_pass", "oldpass1")

    with pytest.raises(ValidationError):
        auth.change_password(user.id, "wrongold", "newpass1")

    auth.change_password(user.id, "oldpass1", "newpass1")
    session.commit()

    auth.authenticate("p12_pass", "newpass1")
    with pytest.raises(AuthenticationError):
        AuthService(session).authenticate("p12_pass", "oldpass1")


def test_inactive_user_cannot_login(session):
    owner = InitializationService(session).create_owner(
        "p12_inactive_boss", hash_password("boss1234"), "Boss"
    )
    user = InitializationService(session).create_owner(
        "p12_inactive", hash_password("pw123456"), "Inactive User"
    )
    session.commit()
    UserService(session, owner).deactivate(user.id)
    session.commit()

    with pytest.raises(AuthenticationError):
        AuthService(session).authenticate("p12_inactive", "pw123456")


# ---- User management --------------------------------------------------------


def test_create_user_requires_employees_permission(session):
    owner = InitializationService(session).create_owner(
        "p12_owner2", hash_password("ownerpass"), "Owner Two"
    )
    cashier_role = session.scalar(select(Role).where(Role.name == "Cashier"))
    cashier = UserService(session, owner).create(
        UserData("p12_cash1", "Cashier One", cashier_role.id, password="abc123")
    )
    session.commit()

    data = UserData("p12_should_fail", "No", None, password="abc123")

    with pytest.raises(PermissionDeniedError):
        UserService(session, cashier).create(data)

    assert UserService(session, cashier).get_by_username("p12_should_fail") is None


def test_owner_can_create_and_audit_user(session):
    owner = InitializationService(session).create_owner(
        "p12_owner3", hash_password("ownerpass"), "Owner Three"
    )
    cashier_role = session.scalar(select(Role).where(Role.name == "Cashier"))
    session.commit()

    created = UserService(session, owner).create(
        UserData("p12_cash2", "Cashier Two", cashier_role.id, password="abc123")
    )
    session.commit()

    assert created.role.id == cashier_role.id
    entries = AuditService(session).list(action=AUDIT_USER_CREATED, limit=50)
    assert any(e.entity_id == str(created.id) for e in entries)


def test_duplicate_username_rejected(session):
    owner = InitializationService(session).create_owner(
        "p12_owner4", hash_password("ownerpass"), "Owner Four"
    )
    session.commit()
    with pytest.raises(DuplicateError):
        UserService(session, owner).create(
            UserData("p12_owner4", "Dup", None, password="abc123")
        )


def test_user_cannot_deactivate_self(session):
    owner = InitializationService(session).create_owner(
        "p12_owner5", hash_password("ownerpass"), "Owner Five"
    )
    session.commit()
    with pytest.raises(ValidationError):
        UserService(session, owner).deactivate(owner.id)


def test_reset_password(session):
    owner = InitializationService(session).create_owner(
        "p12_owner6", hash_password("ownerpass"), "Owner Six"
    )
    user = UserService(session, owner).create(
        UserData("p12_cash3", "Cashier Three", None, password="abc123")
    )
    session.commit()
    UserService(session, owner).reset_password(user.id, "newpass9")
    session.commit()
    assert AuthService(session).authenticate("p12_cash3", "newpass9").id == user.id


# ---- Roles & permissions ----------------------------------------------------


def test_create_update_role_with_permissions(session):
    owner = InitializationService(session).create_owner(
        "p12_owner7", hash_password("ownerpass"), "Owner Seven"
    )
    session.commit()
    role_service = RoleService(session, owner)

    role = role_service.create_role(
        RoleData("Floor Staff", "Runs the counter", ["POS_ACCESS", "SALES_CREATE"])
    )
    session.commit()
    codes = {p.code for p in role.permissions}
    assert codes == {"POS_ACCESS", "SALES_CREATE"}

    role_service.update_role(
        role.id, RoleData("Floor Staff", "Counter staff", ["POS_ACCESS"])
    )
    session.commit()
    assert {p.code for p in role.permissions} == {"POS_ACCESS"}

    role_service.set_role_permissions(role.id, ["POS_ACCESS", "CUSTOMERS_VIEW"])
    session.commit()
    assert {p.code for p in role.permissions} == {"POS_ACCESS", "CUSTOMERS_VIEW"}


def test_system_role_protected(session):
    owner = InitializationService(session).create_owner(
        "p12_owner8", hash_password("ownerpass"), "Owner Eight"
    )
    session.commit()
    role_service = RoleService(session, owner)
    role = session.scalar(select(Role).where(Role.name == "Owner"))

    with pytest.raises(ValidationError):
        role_service.update_role(role.id, RoleData("Boss", "x"))
    with pytest.raises(ValidationError):
        role_service.delete_role(role.id)


def test_delete_role_blocked_while_assigned(session):
    owner = InitializationService(session).create_owner(
        "p12_owner9", hash_password("ownerpass"), "Owner Nine"
    )
    session.commit()
    role_service = RoleService(session, owner)
    role = role_service.create_role(RoleData("Temp Role", "x"))
    session.commit()

    UserService(session, owner).create(
        UserData("p12_tempuser", "Temp User", role.id, password="abc123")
    )
    session.commit()

    with pytest.raises(ValidationError):
        role_service.delete_role(role.id)


def test_role_audit_logged(session):
    owner = InitializationService(session).create_owner(
        "p12_owner10", hash_password("ownerpass"), "Owner Ten"
    )
    session.commit()
    role = RoleService(session, owner).create_role(RoleData("Audit Role", "x"))
    session.commit()
    entries = AuditService(session).list(action=AUDIT_ROLE_CREATED, limit=50)
    assert any(e.entity_id == str(role.id) for e in entries)


# ---- Service-layer enforcement ----------------------------------------------


def _make_user(session, username: str, role_name: str) -> User:
    owner = InitializationService(session).create_owner(
        f"{username}_boss", hash_password("boss1234"), "Boss"
    )
    role = session.scalar(select(Role).where(Role.name == role_name))
    user = UserService(session, owner).create(
        UserData(username, role_name, role.id, password="abc123")
    )
    session.commit()
    return user


def test_cashier_can_view_products_not_manage(session):
    cashier = _make_user(session, "p12_view_cash", "Cashier")
    ProductService(session, cashier).list()
    with pytest.raises(PermissionDeniedError):
        ProductService(session, cashier).create(
            ProductData(sku="SKU-P12-DENY", name="Denied", selling_price=10)
        )


def test_technician_denied_expenses(session):
    technician = _make_user(session, "p12_tech", "Technician")
    with pytest.raises(PermissionDeniedError):
        ExpenseService(session, technician).list()


def test_manager_denied_employees(session):
    manager = _make_user(session, "p12_mgr", "Manager")
    with pytest.raises(PermissionDeniedError):
        UserService(session, manager).create(
            UserData("p12_nope", "Nope", None, password="abc123")
        )


def test_owner_has_everything(session):
    owner = InitializationService(session).create_owner(
        "p12_owner11", hash_password("ownerpass"), "Owner Eleven"
    )
    session.commit()
    service = ProductService(session, owner)
    assert service.has_permission("PRODUCTS_MANAGE")
    assert service.has_permission("EMPLOYEES_MANAGE")
    assert service.has_permission("REPORTS_VIEW")
