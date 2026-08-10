"""Domain-level exceptions.

The UI catches these and shows friendly messages while technical detail
is logged separately.
"""


class MobixError(Exception):
    """Base class for all application-level errors."""


class ValidationError(MobixError):
    """Raised when input data fails validation."""


class NotFoundError(MobixError):
    """Raised when a requested record does not exist."""


class DuplicateError(MobixError):
    """Raised when a unique value already exists (SKU, IMEI, barcode...)."""


class PermissionDeniedError(MobixError):
    """Raised when a user attempts an action their role forbids."""


class AuthenticationError(MobixError):
    """Raised when login credentials are invalid or the account is inactive."""


class BusinessRuleError(MobixError):
    """Raised when a transaction violates a business rule."""


class InsufficientStockError(BusinessRuleError):
    """Raised when a sale/issue exceeds available stock."""


class IMEINotAvailableError(BusinessRuleError):
    """Raised when an IMEI cannot be sold (already sold, lost, damaged...)."""


class BalanceExceededError(BusinessRuleError):
    """Raised when a payment exceeds the outstanding balance."""


class CashRegisterClosedError(BusinessRuleError):
    """Raised when an operation requires an open cash session."""


class BackupError(MobixError):
    """Raised when a backup or restore operation fails."""
