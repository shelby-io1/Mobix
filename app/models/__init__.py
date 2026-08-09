"""SQLAlchemy ORM models. Importing this package registers every table."""

from .base import Base
from .role import Role, Permission, role_permissions
from .user import User
from .settings import Setting
from .audit_log import AuditLog
from .category import Category
from .brand import Brand
from .product import Product, ProductImage
from .product_unit import ProductUnit
from .inventory import Inventory, InventoryMovement
from .customer import Customer
from .supplier import Supplier
from .purchase import Purchase
from .purchase_item import PurchaseItem, PurchasePayment
from .sale import Sale
from .sale_item import SaleItem
from .payment import Payment
from .returns import Return, ReturnItem, Exchange
from .warranty import Warranty, WarrantyClaim
from .repair import Repair, RepairPart
from .expense import Expense
from .cash_register import CashRegisterSession, CashRegisterTransaction
from .notification import Notification

__all__ = [
    "Base",
    "Role",
    "Permission",
    "role_permissions",
    "User",
    "Setting",
    "AuditLog",
    "Category",
    "Brand",
    "Product",
    "ProductImage",
    "ProductUnit",
    "Inventory",
    "InventoryMovement",
    "Customer",
    "Supplier",
    "Purchase",
    "PurchaseItem",
    "PurchasePayment",
    "Sale",
    "SaleItem",
    "Payment",
    "Return",
    "ReturnItem",
    "Exchange",
    "Warranty",
    "WarrantyClaim",
    "Repair",
    "RepairPart",
    "Expense",
    "CashRegisterSession",
    "CashRegisterTransaction",
    "Notification",
]
