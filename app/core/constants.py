"""Domain constants, supported currencies and default permission set."""

# Application identity -------------------------------------------------------
APP_NAME = "Mobix"
APP_VERSION = "1.0.0"
APP_SUBTITLE = "Offline Retail Intelligence & POS System"

# Document number prefixes (configurable per-shop later via Settings) --------
DEFAULT_INVOICE_PREFIX = "INV"
DEFAULT_PURCHASE_PREFIX = "PO"
DEFAULT_RETURN_PREFIX = "RET"
DEFAULT_REPAIR_PREFIX = "REP"

# Currency --------------------------------------------------------------------
# User may pick any pair from here in Settings. Default is PKR (Rs.).
CURRENCIES: list[dict[str, str]] = [
    {"code": "PKR", "symbol": "Rs.", "name": "Pakistani Rupee"},
    {"code": "USD", "symbol": "$", "name": "US Dollar"},
    {"code": "EUR", "symbol": "\u20ac", "name": "Euro"},
    {"code": "GBP", "symbol": "\u00a3", "name": "British Pound"},
    {"code": "AED", "symbol": "AED", "name": "UAE Dirham"},
    {"code": "SAR", "symbol": "SAR", "name": "Saudi Riyal"},
    {"code": "INR", "symbol": "\u20b9", "name": "Indian Rupee"},
]
DEFAULT_CURRENCY_CODE = "PKR"

# Settings keys ---------------------------------------------------------------
SETTINGS_BUSINESS = "business"
SETTINGS_POS = "pos"
SETTINGS_INVENTORY = "inventory"
SETTINGS_WARRANTY = "warranty"
SETTINGS_PRINTING = "printing"
SETTINGS_BACKUP = "backup"

# Expense categories ----------------------------------------------------------
EXPENSE_CATEGORIES = [
    "Rent",
    "Electricity",
    "Salary",
    "Internet",
    "Transportation",
    "Maintenance",
    "Repair Expense",
    "Miscellaneous",
]

# Default roles ---------------------------------------------------------------
DEFAULT_ROLES = {
    "Owner": "Full access to every module.",
    "Manager": "Sales, inventory, purchases, customers, suppliers, reports, expenses.",
    "Cashier": "POS, sales, customers and permitted returns.",
    "Technician": "Repairs, warranty/service functions as permitted.",
}

# Permission catalogue --------------------------------------------------------
PERMISSIONS: list[dict[str, str]] = [
    {"code": "DASHBOARD_VIEW", "label": "View dashboard"},
    {"code": "POS_ACCESS", "label": "Use the POS"},
    {"code": "SALES_VIEW", "label": "View sales history"},
    {"code": "SALES_CREATE", "label": "Create sales"},
    {"code": "SALES_VOID", "label": "Void sales"},
    {"code": "RETURNS_CREATE", "label": "Process returns"},
    {"code": "PRODUCTS_VIEW", "label": "View products"},
    {"code": "PRODUCTS_MANAGE", "label": "Create/edit products"},
    {"code": "INVENTORY_VIEW", "label": "View inventory"},
    {"code": "INVENTORY_ADJUST", "label": "Adjust stock"},
    {"code": "PURCHASES_VIEW", "label": "View purchases"},
    {"code": "PURCHASES_CREATE", "label": "Create purchases"},
    {"code": "CUSTOMERS_VIEW", "label": "View customers"},
    {"code": "CUSTOMERS_MANAGE", "label": "Manage customers"},
    {"code": "SUPPLIERS_VIEW", "label": "View suppliers"},
    {"code": "SUPPLIERS_MANAGE", "label": "Manage suppliers"},
    {"code": "REPAIRS_VIEW", "label": "View repairs"},
    {"code": "REPAIRS_MANAGE", "label": "Manage repairs"},
    {"code": "WARRANTY_VIEW", "label": "View warranties"},
    {"code": "WARRANTY_MANAGE", "label": "Manage warranties"},
    {"code": "EXPENSES_VIEW", "label": "View expenses"},
    {"code": "EXPENSES_MANAGE", "label": "Manage expenses"},
    {"code": "CASH_REGISTER_VIEW", "label": "View cash register"},
    {"code": "CASH_REGISTER_MANAGE", "label": "Open/close cash register"},
    {"code": "REPORTS_VIEW", "label": "View reports"},
    {"code": "EMPLOYEES_MANAGE", "label": "Manage employees"},
    {"code": "SETTINGS_MANAGE", "label": "Manage settings"},
    {"code": "BACKUP_MANAGE", "label": "Backup and restore"},
    {"code": "AUDIT_VIEW", "label": "View audit log"},
    {"code": "IMPORT_EXPORT", "label": "Import/export data"},
]

ROLE_PERMISSIONS: dict[str, list[str]] = {
    "Owner": [p["code"] for p in PERMISSIONS],
    "Manager": [
        "DASHBOARD_VIEW", "POS_ACCESS", "SALES_VIEW", "SALES_CREATE",
        "RETURNS_CREATE", "PRODUCTS_VIEW", "PRODUCTS_MANAGE",
        "INVENTORY_VIEW", "INVENTORY_ADJUST", "PURCHASES_VIEW",
        "PURCHASES_CREATE", "CUSTOMERS_VIEW", "CUSTOMERS_MANAGE",
        "SUPPLIERS_VIEW", "SUPPLIERS_MANAGE", "REPAIRS_VIEW",
        "WARRANTY_VIEW", "EXPENSES_VIEW", "EXPENSES_MANAGE",
        "CASH_REGISTER_VIEW", "REPORTS_VIEW", "IMPORT_EXPORT",
    ],
    "Cashier": [
        "DASHBOARD_VIEW", "POS_ACCESS", "SALES_VIEW", "SALES_CREATE",
        "RETURNS_CREATE", "PRODUCTS_VIEW", "INVENTORY_VIEW",
        "CUSTOMERS_VIEW", "CUSTOMERS_MANAGE",
    ],
    "Technician": [
        "DASHBOARD_VIEW", "REPAIRS_VIEW", "REPAIRS_MANAGE",
        "WARRANTY_VIEW", "WARRANTY_MANAGE", "PRODUCTS_VIEW",
        "INVENTORY_VIEW", "CUSTOMERS_VIEW",
    ],
}

# Navigation module -> required permission code (sidebar filtering) ------------
NAV_PERMISSIONS: dict[str, str] = {
    "dashboard": "DASHBOARD_VIEW",
    "pos": "POS_ACCESS",
    "sales_history": "SALES_VIEW",
    "returns": "RETURNS_CREATE",
    "products": "PRODUCTS_VIEW",
    "stock": "INVENTORY_VIEW",
    "imei": "INVENTORY_VIEW",
    "movements": "INVENTORY_VIEW",
    "purchases_new": "PURCHASES_CREATE",
    "purchases_history": "PURCHASES_VIEW",
    "suppliers": "SUPPLIERS_VIEW",
    "payables": "SUPPLIERS_VIEW",
    "customers": "CUSTOMERS_VIEW",
    "credit": "CUSTOMERS_VIEW",
    "repairs": "REPAIRS_VIEW",
    "warranty": "WARRANTY_VIEW",
    "expenses": "EXPENSES_VIEW",
    "cash_register": "CASH_REGISTER_VIEW",
    "reports": "REPORTS_VIEW",
    "insights": "REPORTS_VIEW",
    "employees": "EMPLOYEES_MANAGE",
    "data": "IMPORT_EXPORT",
    "settings": "SETTINGS_MANAGE",
}

# Audit action codes ----------------------------------------------------------
AUDIT_SALE_CREATED = "SALE_CREATED"
AUDIT_SALE_VOIDED = "SALE_VOIDED"
AUDIT_PURCHASE_CREATED = "PURCHASE_CREATED"
AUDIT_RETURN_CREATED = "RETURN_CREATED"
AUDIT_PRODUCT_CREATED = "PRODUCT_CREATED"
AUDIT_PRODUCT_UPDATED = "PRODUCT_UPDATED"
AUDIT_STOCK_ADJUSTED = "STOCK_ADJUSTED"
AUDIT_PAYMENT_RECEIVED = "PAYMENT_RECEIVED"
AUDIT_EXPENSE_CREATED = "EXPENSE_CREATED"
AUDIT_USER_CREATED = "USER_CREATED"
AUDIT_SETTINGS_CHANGED = "SETTINGS_CHANGED"
AUDIT_BACKUP_CREATED = "BACKUP_CREATED"
AUDIT_RESTORE_PERFORMED = "RESTORE_PERFORMED"
AUDIT_WARRANTY_CREATED = "WARRANTY_CREATED"
AUDIT_WARRANTY_CLAIMED = "WARRANTY_CLAIMED"
AUDIT_REPAIR_CREATED = "REPAIR_CREATED"
AUDIT_REPAIR_STATUS_CHANGED = "REPAIR_STATUS_CHANGED"
AUDIT_REPAIR_COMPLETED = "REPAIR_COMPLETED"
AUDIT_CASH_REGISTER_OPENED = "CASH_REGISTER_OPENED"
AUDIT_CASH_REGISTER_CLOSED = "CASH_REGISTER_CLOSED"
AUDIT_LOGIN = "LOGIN"
AUDIT_LOGOUT = "LOGOUT"
AUDIT_USER_UPDATED = "USER_UPDATED"
AUDIT_USER_ACTIVATED = "USER_ACTIVATED"
AUDIT_USER_DEACTIVATED = "USER_DEACTIVATED"
AUDIT_PASSWORD_CHANGED = "PASSWORD_CHANGED"
AUDIT_ROLE_CREATED = "ROLE_CREATED"
AUDIT_ROLE_UPDATED = "ROLE_UPDATED"
AUDIT_ROLE_DELETED = "ROLE_DELETED"
AUDIT_PERMISSIONS_CHANGED = "PERMISSIONS_CHANGED"
AUDIT_DATA_EXPORTED = "DATA_EXPORTED"
AUDIT_DATA_IMPORTED = "DATA_IMPORTED"
