"""Business enums. Stored as string values in SQLite."""

from __future__ import annotations

import enum


class ProductType(str, enum.Enum):
    SERIALIZED = "SERIALIZED"
    NON_SERIALIZED = "NON_SERIALIZED"


class UnitStatus(str, enum.Enum):
    IN_STOCK = "IN_STOCK"
    RESERVED = "RESERVED"
    SOLD = "SOLD"
    RETURNED = "RETURNED"
    DAMAGED = "DAMAGED"
    LOST = "LOST"
    REPAIRED = "REPAIRED"


class MovementType(str, enum.Enum):
    PURCHASE = "PURCHASE"
    SALE = "SALE"
    RETURN = "RETURN"
    ADJUSTMENT = "ADJUSTMENT"
    TRANSFER_IN = "TRANSFER_IN"
    TRANSFER_OUT = "TRANSFER_OUT"
    DAMAGE = "DAMAGE"
    LOSS = "LOSS"
    REPAIR_USAGE = "REPAIR_USAGE"
    REPAIR_RETURN = "REPAIR_RETURN"


class PaymentMethod(str, enum.Enum):
    CASH = "CASH"
    CARD = "CARD"
    BANK_TRANSFER = "BANK_TRANSFER"
    CREDIT = "CREDIT"
    STORE_CREDIT = "STORE_CREDIT"
    OTHER = "OTHER"


class SaleStatus(str, enum.Enum):
    COMPLETED = "COMPLETED"
    VOIDED = "VOIDED"
    RETURNED_PARTIAL = "RETURNED_PARTIAL"
    RETURNED_FULL = "RETURNED_FULL"


class PurchaseStatus(str, enum.Enum):
    COMPLETED = "COMPLETED"
    VOIDED = "VOIDED"


class ReturnType(str, enum.Enum):
    FULL = "FULL"
    PARTIAL = "PARTIAL"


class RefundType(str, enum.Enum):
    CASH = "CASH"
    STORE_CREDIT = "STORE_CREDIT"
    EXCHANGE = "EXCHANGE"


class WarrantyStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    CLAIMED = "CLAIMED"
    VOID = "VOID"


class WarrantyClaimStatus(str, enum.Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CLOSED = "CLOSED"


class RepairStatus(str, enum.Enum):
    RECEIVED = "RECEIVED"
    DIAGNOSING = "DIAGNOSING"
    WAITING_FOR_PART = "WAITING_FOR_PART"
    IN_REPAIR = "IN_REPAIR"
    READY = "READY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class CashSessionStatus(str, enum.Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class CashTransactionType(str, enum.Enum):
    OPENING = "OPENING"
    CASH_SALE = "CASH_SALE"
    CASH_EXPENSE = "CASH_EXPENSE"
    CASH_REFUND = "CASH_REFUND"
    CUSTOMER_PAYMENT = "CUSTOMER_PAYMENT"
    SUPPLIER_PAYMENT = "SUPPLIER_PAYMENT"
    ADJUSTMENT = "ADJUSTMENT"
    CLOSING = "CLOSING"


def enum_values(enum_cls) -> list[str]:
    """Return the stored string values of an enum."""
    return [member.value for member in enum_cls]
