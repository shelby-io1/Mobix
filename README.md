# Mobix — Retail Intelligence & POS System

An offline-first desktop Point-of-Sale and retail management system built for mobile phone shops. Tracks IMEI-level serialized inventory (phones), manages purchases from suppliers, handles customer sales with split payments and credit, processes returns and exchanges, records repairs with warranty tracking, and provides business intelligence — all without requiring an internet connection.

---

## Table of Contents

- [Tech Stack](#tech-stack)
- [Getting Started](#getting-started)
- [Architecture Overview](#architecture-overview)
- [Application Sections](#application-sections)
  - [Dashboard](#dashboard)
  - [Point of Sale (POS)](#point-of-sale-pos)
  - [Sales History](#sales-history)
  - [Returns & Exchanges](#returns--exchanges)
  - [Products & Catalog](#products--catalog)
  - [Stock Management](#stock-management)
  - [IMEI Management](#imei-management)
  - [Stock Movements](#stock-movements)
  - [New Purchase](#new-purchase)
  - [Purchase History](#purchase-history)
  - [Suppliers](#suppliers)
  - [Customers](#customers)
  - [Credit / Receivables](#credit--receivables)
  - [Repairs](#repairs)
  - [Warranty Claims](#warranty-claims)
  - [Expenses](#expenses)
  - [Cash Register](#cash-register)
  - [Reports](#reports)
  - [Intelligence (Insights)](#intelligence-insights)
  - [Employees](#employees)
  - [Backup / Data](#backup--data)
  - [Settings](#settings)
- [Data Model](#data-model)
- [Role-Based Access Control](#role-based-access-control)
- [Testing](#testing)
- [Project Structure](#project-structure)

---

## Tech Stack

| Layer | Technology |
|---|---|
| Language | Python 3.12+ |
| GUI Framework | PySide6 (Qt 6 for Python) |
| ORM | SQLAlchemy 2.0 (mapped-column style) |
| Database | SQLite (WAL mode, foreign keys enforced) |
| Configuration | pydantic-settings (env vars + `.env` file) |
| Password Hashing | bcrypt |
| PDF Generation | ReportLab |
| Excel Export | openpyxl |
| Charts | pyqtgraph |
| Barcode | python-barcode |
| Image Processing | Pillow |
| Testing | pytest |

All dependencies are pinned in `requirements.txt` for reproducible builds.

---

## Getting Started

### Prerequisites

- Python 3.12 or later
- pip

### Installation

```bash
# Clone the repository
git clone <repository-url>
cd "Mobile Shop"

# Create a virtual environment
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS/Linux

# Install dependencies
pip install -r requirements.txt
```

### Running the Application

```bash
python -m app.main
```

On first launch, an **Owner Setup** wizard appears to create the initial administrator account. After that, the login screen is shown.

### Running Tests

```bash
pytest tests/
```

Tests use a temporary SQLite database (auto-created in a temp directory) and rollback after each test. No setup required.

---

## Architecture Overview

The application follows a layered architecture:

```
UI Layer (PySide6 Pages & Dialogs)
        |
Service Layer (Business Logic & Permissions)
        |
Repository Layer (Data Access)
        |
ORM Layer (SQLAlchemy Models)
        |
SQLite Database (data/mobix.db)
```

**Key design principles:**

- **Each page owns its own database session.** Pages create a session on load and close it when destroyed. This avoids pool exhaustion on SQLite.
- **Atomic operations via SAVEPOINTs.** Complex mutations (sales, purchases, returns) run inside nested transactions so failures roll back cleanly without corrupting stock counts.
- **Audit trail on every mutation.** The `AuditService` logs who did what and when across all business operations.
- **Permission-gated UI.** The sidebar filters navigation items based on the logged-in user's role. Sensitive buttons are disabled when the user lacks the required permission code.
- **Offline-first.** No network calls, no cloud services. All data lives in a single SQLite file. Backups are local file copies.

---

## Application Sections

### Dashboard

**Purpose:** At-a-glance business health with key performance indicators and trend charts.

**What it shows:**
- **8 KPI cards:** Today's sales count, revenue, profit, expenses, low-stock alerts, receivables balance, cash register status, and product/unit counts.
- **4 charts:** 14-day sales trend (revenue + profit line), top products by revenue (bar), sales by category (bar), sales by payment method (bar).
- **Low stock banner:** Highlights products at or below their minimum stock level.

**Why it exists:** Gives the shop owner/manager a quick daily snapshot without drilling into reports. Charts use `pyqtgraph` for fast offline rendering.

---

### Point of Sale (POS)

**Purpose:** The primary screen where cashiers process customer sales.

**How it works:**
1. **Customer selection** — Pick an existing customer or type a walk-in name/phone (auto-creates a customer record).
2. **Product search** — Search by name, SKU, or barcode. Results show product name, SKU, type (IMEI or Qty), available stock, and price.
3. **Add to cart** — Double-click a result or search result to add it. For serialized products (phones), a unit selection dialog pops up to pick specific IMEI(s).
4. **Edit cart** — Adjust quantity, override selling price, apply per-line discount. Line totals update live.
5. **Global discount & notes** — Optional discount on the entire sale and free-text notes.
6. **Checkout** — Opens a payment plan dialog supporting split tender (cash + card + bank transfer). Validates that payments cover the total. For credit sales, requires a customer and enforces their credit limit.
7. **Post-sale** — Stock is deducted, IMEI units are marked as SOLD, warranties are auto-registered (if enabled on the product), and an invoice number is generated (format: `INV-000001`).

**Loss guard:** If discounts exceed 50% of the product's profit margin, the checkout button turns red and disables — preventing accidental below-cost sales.

**Why it exists:** This is the revenue-generating core of the shop. Every feature here (split payments, IMEI selection, credit sales) maps directly to a real-world phone shop workflow.

---

### Sales History

**Purpose:** Browse, search, and review all past sales transactions.

**What it shows:**
- Table of all sales with invoice number, date, customer, item count, total, paid amount, balance, and status.
- Filters by customer and sale status (Completed, Voided, Returned Partial/Full).

**Actions:**
- **View sale** — Opens a detail dialog showing line items (with IMEI numbers for serialized products), payment breakdown, totals, and a "Print invoice" button that generates a PDF.
- **Void sale** — Reverses the entire transaction: restores stock, unmarks IMEI units back to IN_STOCK, and records an ADJUSTMENT movement. Blocked if the sale has existing returns.

---

### Returns & Exchanges

**Purpose:** Process customer returns for full or partial refunds, store credit, or product exchanges.

**How it works:**
1. **Select original sale** — Only sales with returnable items appear.
2. **Choose items** — Pick which items to return and how many. For serialized products, the specific IMEI unit must be returned one at a time.
3. **Warranty deduction** — If the product's warranty has expired, a configurable deduction percentage (default 35%) is applied to the return value.
4. **Refund type:**
   - **Cash refund** — Capped at the amount actually paid on the sale. Recorded as a negative payment on the cash register.
   - **Store credit** — Added to the customer's store credit balance, usable on future sales.
   - **Exchange** — Creates a brand-new sale for the replacement product. The net value (returned items minus deduction) is applied as store credit, and any price difference is paid in cash.
5. **Stock restoration** — Returned items go back to IN_STOCK. Serialized IMEI units are unlinked from the sale and made available again.

**Why it exists:** Returns are a fact of retail. This system ensures stock accuracy, tracks refund amounts against actual payments, and supports the exchange workflow common in phone shops (customer trades in an old phone for a new one).

---

### Products & Catalog

**Purpose:** Manage the product catalog, categories, and brands across three tabs.

**Products tab:**
- Full product list with SKU, name, brand, category, type (Serialized/Non-serialized), cost price, selling price, stock count, warranty status, and active/inactive status.
- Search by name, SKU, or barcode. Filter by category, brand, product type, or active/inactive status.
- Add/edit products via a dialog with fields for: name, auto-generated SKU (`SKU-####`), barcode, brand, category, product type, unit type, cost/selling price, minimum stock, reorder quantity, warranty settings, description, and product images.
- Deactivate products to hide them from the POS and sales (they no longer appear in the product dropdown for new sales). Activate them again when needed.

**Categories tab:**
- Create, edit, and deactivate product categories. Shows product count per category.

**Brands tab:**
- Create, edit, and deactivate product brands. Shows product count per brand.

**Why it exists:** A well-organized catalog is the foundation of inventory management. The serialized vs non-serialized distinction is critical — phones need individual IMEI tracking while accessories (cases, chargers) are tracked by quantity.

---

### Stock Management

**Purpose:** View current stock levels across all products and perform manual adjustments.

**What it shows:**
- Table with SKU, product name, category, type, available quantity, minimum stock, and status (In stock / Low / Out of stock).
- Filter by category and stock status.

**Actions:**
- **Adjust stock** (non-serialized products) — Set an absolute quantity with a mandatory reason. Creates an ADJUSTMENT movement in the ledger.
- **Add units (IMEI)** — Register new serialized units with IMEI 1, IMEI 2 (dual-SIM), serial number, purchase price, and selling price. Validates 15-digit IMEI format and uniqueness.

**Why it exists:** Stock levels must be visible and correct. Manual adjustments handle edge cases like damaged goods, found inventory, or data entry corrections — always with an audit trail.

---

### IMEI Management

**Purpose:** Track individual serialized units (phones) throughout their lifecycle.

**What it shows:**
- Table of all registered units with IMEI 1, IMEI 2, serial number, linked product, purchase price, selling price, status, warranty end date, and registration date.
- Filter by product and unit status (In Stock, Reserved, Sold, Returned, Damaged, Lost, Repaired).

**Actions:**
- Register new units (same as Stock page IMEI registration).
- Change unit status — Move a unit through its lifecycle: mark as Reserved, Damaged, Lost, Returned, or Repaired. Status transitions are validated (e.g., a SOLD unit can only go to RETURNED or REPAIRED).

**Why it exists:** Phone shops need to track every individual device by IMEI for warranty claims, insurance, theft recovery, and customer service. This page provides the complete lifecycle view.

---

### Stock Movements

**Purpose:** Full audit trail of every stock change in the system.

**What it shows:**
- Table with timestamp, movement type, product, quantity change (+/-), reference number, reason, and the user who made the change.
- Filter by product and movement type.

**Movement types tracked:**
- `PURCHASE` — Stock added from supplier purchase
- `SALE` — Stock deducted on customer sale
- `RETURN` — Stock restored from customer return
- `ADJUSTMENT` — Manual stock correction
- `TRANSFER_IN` / `TRANSFER_OUT` — Between locations
- `DAMAGE` — Unit marked as damaged
- `LOSS` — Unit marked as lost
- `REPAIR_USAGE` / `REPAIR_RETURN` — Parts consumed/restored during repairs

**Why it exists:** Every stock change must be traceable. This ledger makes it possible to reconcile physical counts with system data and investigate discrepancies.

---

### New Purchase

**Purpose:** Record incoming stock from suppliers with full payment tracking.

**How it works:**
1. **Select supplier** — Required for every purchase (tracks which vendor supplied what).
2. **Add line items** — Select products, set quantity and cost price. For serialized products, an IMEI entry dialog collects individual unit details (IMEI 1, IMEI 2, serial number).
3. **Payment** — Record how much was paid and by which method (cash, card, bank transfer). Supports partial payments — the remaining balance is tracked against the supplier.
4. **Stock effect** — Non-serialized products get their stock incremented immediately. Serialized products get their IMEI units registered and linked to the purchase.

**Why it exists:** Purchasing is the input side of inventory. Recording cost prices at purchase time ensures accurate profit calculations even when supplier prices change later.

---

### Purchase History

**Purpose:** Browse and manage past purchase orders.

**What it shows:**
- Table with purchase number, date, supplier, item count, total, paid, balance, and status.
- Filter by supplier and purchase status.

**Actions:**
- **View purchase** — Shows line items, totals, and payment history.
- **Record payment** — Make additional payments against the outstanding balance.
- **Void purchase** — Reverses the entire purchase: removes stock, deactivates linked IMEI units, and reverses any payments.

---

### Suppliers

**Purpose:** Manage supplier directory and track outstanding payables.

**What it shows:**
- Table with supplier code, name, phone, email, payment terms, total purchases, outstanding balance, and status.
- Suppliers can be deactivated (hidden from new purchases) or reactivated.

**Actions:**
- Add/edit suppliers with auto-generated codes (`SUP-####`).
- Deactivate/activate suppliers.

**Why it exists:** Knowing who you owe money to and how much is essential for managing supplier relationships and cash flow.

---

### Customers

**Purpose:** Manage customer profiles and view their complete history.

**What it shows:**
- Table with customer code, name, phone, credit limit, store credit balance, total purchases, outstanding balance, and status.
- Summary showing total customers and total receivables.

**Actions:**
- Add/edit customers with auto-generated codes (`CUS-####`).
- View full customer profile: purchase history, payment history, warranties, and repairs.
- Receive payments against outstanding balances (FIFO allocation across oldest invoices first).
- Redeem store credit against open invoices.
- Deactivate/activate customers.

**Why it exists:** Customer relationship management is key for repeat business. The credit/store credit system supports the common practice of selling on credit and accepting part payments.

---

### Credit / Receivables

**Purpose:** Accounts-receivable overview — who owes money and how much.

**What it shows:**
- Total receivables figure at the top.
- Table of all customers with outstanding balances, sorted by amount owed. Shows credit limit, store credit, and whether they're over their limit.
- Recent payments table showing the last payments received.

**Actions:**
- Receive payment from any debtor (opens the payment dialog with the outstanding amount pre-filled).
- Redeem store credit against outstanding balances.

**Why it exists:** Provides a focused view of money owed to the shop, separate from the general customer list. Essential for daily cash flow management.

---

### Repairs

**Purpose:** Track device repair jobs from intake to delivery.

**How it works:**
1. **Create ticket** — Record customer (or walk-in), device name, IMEI/serial, problem description, assigned technician, estimated cost, and expected completion date.
2. **Consume parts** — Add non-serialized products as parts used in the repair (tracked as REPAIR_USAGE movements).
3. **Status workflow:**
   - `RECEIVED` → `DIAGNOSING` → `WAITING_FOR_PART` → `IN_REPAIR` → `READY` → `DELIVERED`
   - `CANCELLED` at any stage before delivery
   - Parts consumed are reversed on cancellation (REPAIR_RETURN movements).
4. **Delivery** — Set customer charge and other costs. The system computes profit (charge - parts cost - other costs).
5. **Post-delivery lock** — Once delivered or cancelled, the ticket is read-only.

**What it shows:**
- Ticket list with device, customer, IMEI, technician, status, charge, parts cost, and profit.
- Summary strip: total tickets, pending count, revenue, profit.

**Why it exists:** Repairs are a significant revenue stream for phone shops. This system tracks the full workflow, parts consumption, and profitability per job.

---

### Warranty Claims

**Purpose:** Track product warranties and process warranty claims.

**How it works:**
- **Auto-registration:** When a serialized product is sold and has warranty enabled, a warranty record is automatically created with start/end dates.
- **Manual registration:** Warranties can also be created manually from this page.
- **Claims workflow:** File a claim (PENDING) → Approve or Reject it → Close it. Claims on expired warranties are rejected.

**What it shows:**
- Table with product, IMEI, customer, sale reference, start/end dates, status, and days remaining.
- Filter by warranty status and "expiring soon" (within 30 days).

**Why it exists:** Warranty management builds customer trust and provides data on product reliability. Tracking expiry helps proactively contact customers before their warranty lapses.

---

### Expenses

**Purpose:** Record and categorize business operating expenses.

**What it shows:**
- Table with date, category, description, reference, payment method, and amount.
- Summary showing count and total.
- Filter by category.

**Predefined categories:** Rent, Electricity, Salary, Internet, Transportation, Maintenance, Repair Expense, Miscellaneous.

**Actions:**
- Record new expenses with category, amount, date, payment method, description, and reference.
- Cash expenses are automatically recorded on the cash register.

**Why it exists:** Tracking expenses alongside revenue gives a true picture of profitability. Expenses paid in cash reduce the expected cash in the register.

---

### Cash Register

**Purpose:** Manage physical cash drawer sessions and track all cash movements.

**How it works:**
1. **Open session** — Enter the opening cash amount (what's physically in the drawer at start of day).
2. **During the session** — All cash sales, refunds, expenses, customer payments, and supplier payments are automatically recorded against the open session.
3. **Close session** — Count the cash physically, enter the actual amount. The system computes the expected amount and shows any variance (difference between expected and actual).
4. **Adjustments** — Manual cash-in or cash-out with a mandatory reason (e.g., someone took cash for an emergency).

**What it shows:**
- Current session status (OPEN/CLOSED, opening amount, expected closing).
- Session history with opening, expected, actual, and variance.
- Transaction list for the selected session showing every cash movement.

**Why it exists:** Cash register reconciliation is critical for detecting theft, errors, and ensuring accounting accuracy. Every cash movement is tracked and attributable.

---

### Reports

**Purpose:** Six detailed report tabs with date-range filtering and export capabilities.

**All tabs share:**
- From/To date pickers with quick presets (Today, This month, This year, All time).
- Summary stat cards.
- Data table.
- Export to PDF, Excel, or Print buttons.

**Sales Report:**
- Cards: Total sales, net revenue, discounts, tax, COGS, gross profit, average sale value.
- Table: Daily breakdown with sales count, revenue, and profit.

**Inventory Report:**
- Cards: Total products, units on hand, stock value (cost and retail), low-stock count, out-of-stock count.
- Table: Per-product stock levels with minimum, reorder quantity, and valuation.
- Optional "Low stock only" filter.

**Financial Report:**
- Profit & Loss statement combining sales revenue, COGS, expenses, and repair income.
- Receivables (what customers owe) and Payables (what's owed to suppliers).
- Cash register position.

**Customer Report:**
- Top customers by revenue.
- Outstanding balances per customer.

**Supplier Report:**
- Top suppliers by purchase volume.
- Payables per supplier.

**Repair Report:**
- Detailed repair job listing with charges and profit.
- Tickets grouped by status.

**Why it exists:** Data-driven decision making. Which products sell best? Are we profitable? Who are our biggest customers? Which suppliers do we buy from most? These reports answer those questions.

---

### Intelligence (Insights)

**Purpose:** Offline business intelligence — actionable recommendations derived from historical data.

**Restock tab:**
- Analyzes stock levels against sales velocity to suggest reorder quantities.
- Flags depleted products, below-minimum products, and estimates days of stock remaining.
- "Generate restock alerts" creates notification records for each suggestion.

**Product Insights tab:**
- **Top sellers:** Compares last 30 days vs previous 30 days with percentage change and revenue.
- **Slow movers:** Products with zero sales in 90 days, showing their stock value (money tied up in dead inventory).

**Customer Insights tab:**
- KPI cards: total customers, active buyers, repeat purchase rate, average order value.
- **At-risk customers:** Those who haven't purchased in 60+ days — potential churn.

**Why it exists:** Goes beyond raw numbers to provide actionable intelligence. The restock suggestions help avoid stockouts, slow-mover analysis frees up cash, and at-risk customer identification supports retention efforts.

---

### Employees

**Purpose:** User account management, role/permission configuration, and audit log — across three tabs.

**Users tab:**
- Table with username, full name, role, status, and permission count.
- Create/edit users, deactivate/activate accounts, reset passwords.
- Self-deactivation is blocked (you can't disable your own account).

**Roles tab:**
- Table with role name, description, user count, permission count, and system flag.
- Create custom roles with a checklist of permissions.
- System roles (Owner, Manager, Cashier, Technician) cannot be renamed or deleted.

**Audit tab:**
- Complete audit log of all system actions: logins, sales, purchases, returns, stock adjustments, settings changes, etc.
- Shows timestamp, user, action, entity type, entity ID, and details.

**Why it exists:** Multi-user shops need different access levels. The cashier shouldn't be able to see financial reports or modify settings. The technician shouldn't be able to process sales. RBAC ensures each employee can only access what their role permits.

---

### Backup / Data

**Purpose:** Database backup/restore, data import/export, and system data management — across three tabs.

**Backup & Restore tab:**
- Create manual backups (copies of the SQLite database file).
- Configure automatic backups: enable/disable, interval (hours), retention count, backup folder location.
- List existing backups with file size and creation date.
- Restore from any backup (creates a snapshot first, then replaces the database).
- Delete old backups.

**Import / Export tab:**
- Export Products, Customers, or Suppliers to CSV or Excel (.xlsx).
- Import from CSV or Excel with upsert semantics: existing records (matched by SKU/customer code/supplier code) are updated, new records are inserted. Reports imported/updated/skipped row counts.

**Danger Zone tab:**
- **Clear database** — Deletes all business data (sales, purchases, products, customers, etc.) while preserving users, roles, permissions, and settings. Requires password re-authentication as a safety measure.

**Why it exists:** Data safety is paramount. Regular backups protect against hardware failure. Import/export enables data migration or sharing with accountants. The danger zone provides a clean slate when needed without losing user accounts.

---

### Settings

**Purpose:** Application configuration across four tabs.

**Business tab:**
- Shop name, address, phone, email.
- Currency selection (PKR, USD, EUR, GBP, AED, SAR, INR).
- Document number prefixes (invoice, purchase, return, repair).

**POS & Inventory tab:**
- Tax enabled/disabled and tax rate.
- Default payment method.
- Allow negative stock toggle.
- Low-stock alert threshold.
- Default warranty duration (days).
- Return deduction percentage (applied to expired-warranty returns).

**Printing tab:**
- Receipt paper size (58mm or 80mm thermal).

**Appearance tab:**
- Theme selection: Dark or Light. Applied immediately via the theme engine.

**Why it exists:** Every shop is different — different currency, different tax rules, different receipt size. These settings let the shop owner configure the system to match their specific needs.

---

## Data Model

The database contains 32 tables organized into these domains:

### Identity & Access
- **roles** / **permissions** / **role_permissions** — RBAC configuration
- **users** — Login accounts with role assignment

### Catalog
- **categories** / **brands** — Product taxonomy
- **products** — Product definitions (SKU, prices, type, warranty settings)
- **product_images** — Attached product photos

### Inventory
- **inventory** — Current stock quantities (1:1 with products)
- **inventory_movements** — Append-only stock ledger
- **product_units** — Individual serialized units (IMEI tracking)

### Parties
- **customers** — Customer profiles with credit/store credit balances
- **suppliers** — Supplier directory

### Transactions
- **purchases** / **purchase_items** / **purchase_payments** — Supplier purchase orders
- **sales** / **sale_items** / **payments** — POS invoices and payments
- **returns** / **return_items** / **exchanges** — Return/refund/exchange records

### After-Sales
- **warranties** / **warranty_claims** — Warranty tracking
- **repairs** / **repair_parts** — Repair job tracking

### Finance
- **expenses** — Operating expense records
- **cash_register_sessions** / **cash_register_transactions** — Cash drawer management

### System
- **settings** — Key-value application settings
- **audit_log** — System-wide action audit trail
- **notifications** — System alert/notification records
- **schema_migrations** — Database version tracking

---

## Role-Based Access Control

The system ships with four default roles:

| Permission | Owner | Manager | Cashier | Technician |
|---|:---:|:---:|:---:|:---:|
| Dashboard View | Yes | Yes | Yes | Yes |
| POS Access | Yes | Yes | Yes | No |
| Sales View/Create | Yes | Yes | Yes | No |
| Sales Void | Yes | No | No | No |
| Returns Create | Yes | Yes | Yes | No |
| Products View | Yes | Yes | Yes | Yes |
| Products Manage | Yes | Yes | No | No |
| Inventory View | Yes | Yes | Yes | Yes |
| Inventory Adjust | Yes | Yes | No | No |
| Purchases View/Create | Yes | Yes | No | No |
| Customers View/Manage | Yes | Yes | Yes | Yes |
| Suppliers View/Manage | Yes | Yes | No | No |
| Repairs View/Manage | Yes | Yes | No | Yes |
| Warranty View/Manage | Yes | Yes | No | Yes |
| Expenses View/Manage | Yes | Yes | No | No |
| Cash Register Manage | Yes | No | No | No |
| Reports View | Yes | Yes | No | No |
| Employees Manage | Yes | No | No | No |
| Settings Manage | Yes | No | No | No |
| Backup Manage | Yes | No | No | No |
| Audit View | Yes | No | No | No |
| Import/Export | Yes | Yes | No | No |

Custom roles can be created with any combination of the 30 permission codes.

---

## Testing

The test suite contains **~262 tests** across 15 files, organized by development phase:

| Phase | File | Coverage |
|---|---|---|
| 1 | `test_database.py` | Schema integrity, constraints, FK enforcement |
| 1 | `test_services.py` | Core CRUD, settings defaults, role seeding |
| 3 | `test_products_phase3.py` | Categories, brands, products, images |
| 4 | `test_inventory_phase4.py` | Stock adjustments, IMEI units, lifecycle |
| 5 | `test_purchases_phase5.py` | Suppliers, purchases, stock-in, voiding |
| 6 | `test_sales_phase6.py` | POS engine, split payments, credit, voiding |
| 7 | `test_customers_phase7.py` | Customer ledger, payments, receivables |
| 8 | `test_returns_phase8.py` | Returns, refunds, store credit, exchanges |
| 9 | `test_warranty_phase9.py` | Warranties, claims, repairs, status machine |
| 10 | `test_expenses_phase10.py` | Expenses, cash register, profit integrity |
| 11 | `test_reports_phase11.py` | Reports, exports, dashboard KPIs |
| 12 | `test_employees_phase12.py` | Auth, RBAC, audit, role management |
| 13 | `test_backup_phase13.py` | Backup/restore, import/export |
| 14 | `test_settings_phase14.py` | Settings UI, default seeding |
| 15 | `test_insights_phase15.py` | Intelligence, trends, alerts, UI |

**Testing approach:**
- Integration-style tests using real SQLite databases (no mocking).
- Each test gets a fresh session that rolls back on completion for isolation.
- Tests exercise public service APIs (same code paths as production).
- Custom exception hierarchy is thoroughly validated.
- Atomicity is tested: failed operations leave stock and data untouched.

---

## Project Structure

```
Mobile Shop/
├── app/
│   ├── main.py                    # Entry point
│   ├── core/
│   │   ├── application.py         # App bootstrap (logging, DB, theme)
│   │   ├── config.py              # pydantic-settings configuration
│   │   ├── constants.py           # Permissions, roles, audit codes
│   │   ├── database.py            # SQLite engine, session management
│   │   ├── exceptions.py          # Custom exception hierarchy
│   │   ├── logging_config.py      # File + console logging setup
│   │   ├── migrations.py          # Schema migration runner (5 versions)
│   │   ├── security.py            # bcrypt password hashing
│   │   └── theme.py               # Dark/Light QSS theme loader
│   ├── models/
│   │   ├── base.py                # DeclarativeBase, ActiveMixin, TimestampMixin
│   │   ├── enums.py               # All enumerations (14 enums)
│   │   ├── product.py             # Product, ProductImage
│   │   ├── product_unit.py        # ProductUnit (IMEI tracking)
│   │   ├── sale.py                # Sale, SaleItem
│   │   ├── purchase.py            # Purchase, PurchaseItem, PurchasePayment
│   │   ├── returns.py             # Return, ReturnItem, Exchange
│   │   ├── inventory.py           # Inventory, InventoryMovement
│   │   ├── customer.py            # Customer
│   │   ├── supplier.py            # Supplier
│   │   ├── user.py                # User
│   │   ├── role.py                # Role, Permission
│   │   ├── repair.py              # Repair, RepairPart
│   │   ├── warranty.py            # Warranty, WarrantyClaim
│   │   ├── expense.py             # Expense
│   │   ├── payment.py             # Payment
│   │   ├── cash_register.py       # CashRegisterSession, CashRegisterTransaction
│   │   ├── settings.py            # Setting
│   │   ├── notification.py        # Notification
│   │   ├── audit_log.py           # AuditLog
│   │   ├── category.py            # Category
│   │   └── brand.py               # Brand
│   ├── repositories/
│   │   ├── base.py                # Generic BaseRepository
│   │   ├── product_repository.py  # Product lookups
│   │   ├── sale_repository.py     # Sale queries, filtering
│   │   ├── purchase_repository.py # Purchase queries, SupplierRepository
│   │   ├── customer_repository.py # Customer/Supplier lookups
│   │   ├── inventory_repository.py# Inventory, Movement, Unit queries
│   │   ├── return_repository.py   # Return queries, returned quantities
│   │   ├── repair_repository.py   # Repair queries, technician listing
│   │   ├── warranty_repository.py # Warranty/Claim queries, expiry
│   │   ├── expense_repository.py  # Expense queries, category summaries
│   │   ├── cash_register_repository.py # Session/Transaction queries
│   │   ├── payment_repository.py  # Payment lookups
│   │   ├── catalog_repository.py  # Category/Brand lookups + counts
│   │   └── user_repository.py     # User/Role/Permission/Settings queries
│   ├── services/
│   │   ├── base.py                # ServiceBase (session, permissions, audit)
│   │   ├── auth_service.py        # Login, password change
│   │   ├── user_service.py        # Employee CRUD, password reset
│   │   ├── role_service.py        # Role/permission management
│   │   ├── audit_service.py       # Audit trail logging
│   │   ├── product_service.py     # Product catalog CRUD
│   │   ├── category_service.py    # Category CRUD
│   │   ├── brand_service.py       # Brand CRUD
│   │   ├── inventory_service.py   # Stock levels, adjustments, movements
│   │   ├── unit_service.py        # IMEI/unit lifecycle management
│   │   ├── sale_service.py        # POS engine, atomic sales
│   │   ├── purchase_service.py    # Purchase orders, stock-in
│   │   ├── customer_service.py    # Customer CRUD, credit/receivables
│   │   ├── supplier_service.py    # Supplier CRUD, payables
│   │   ├── return_service.py      # Returns, refunds, exchanges
│   │   ├── warranty_service.py    # Warranty tracking, claims
│   │   ├── repair_service.py      # Repair tickets, parts, status machine
│   │   ├── expense_service.py     # Expense recording
│   │   ├── cash_register_service.py # Register sessions, cash tracking
│   │   ├── report_service.py      # Report generation, KPIs
│   │   ├── insights_service.py    # Intelligence, trends, alerts
│   │   ├── settings_service.py    # App settings (key-value)
│   │   ├── notification_service.py# System notifications
│   │   ├── backup_service.py      # Backup/restore
│   │   ├── import_export_service.py # CSV/Excel import/export
│   │   ├── initialization_service.py # First-run seeding
│   │   └── backup_service.py      # Database backup/restore
│   ├── ui/
│   │   ├── main_window.py         # Main window with sidebar + content
│   │   ├── components/
│   │   │   ├── sidebar.py         # Navigation sidebar (animated sections)
│   │   │   ├── topbar.py          # Header bar (user, logout, refresh)
│   │   │   ├── cards.py           # StatCard, EmptyState, Toast
│   │   │   ├── busy_overlay.py    # Loading overlay
│   │   │   └── splash.py          # Startup splash animation
│   │   ├── pages/
│   │   │   ├── base.py            # BasePage (header + scrollable content)
│   │   │   ├── dashboard.py       # KPI dashboard with charts
│   │   │   ├── pos.py             # Point of Sale
│   │   │   ├── sales.py           # Sales history
│   │   │   ├── returns.py         # Returns list
│   │   │   ├── products.py        # Products/Categories/Brands tabs
│   │   │   ├── stock.py           # Stock levels, IMEI, Movements tabs
│   │   │   ├── purchases.py       # New purchase + purchase history tabs
│   │   │   ├── suppliers.py       # Supplier directory
│   │   │   ├── customers.py       # Customer directory
│   │   │   ├── credit.py          # Accounts receivable
│   │   │   ├── repairs.py         # Repair tickets
│   │   │   ├── warranties.py      # Warranty tracking
│   │   │   ├── expenses.py        # Expense recording
│   │   │   ├── cash_register.py   # Cash register management
│   │   │   ├── reports.py         # 6-tab report center
│   │   │   ├── insights.py        # Business intelligence
│   │   │   ├── employees.py       # Users/Roles/Audit tabs
│   │   │   ├── data.py            # Backup/Import/Export/Danger Zone
│   │   │   ├── settings_page.py   # App settings (4 tabs)
│   │   │   ├── login_page.py      # Full-screen login
│   │   │   └── placeholder.py     # Stub for unimplemented modules
│   │   ├── dialogs/
│   │   │   ├── base.py            # BaseDialog, show_error/info/confirm
│   │   │   ├── product_dialog.py  # Product create/edit
│   │   │   ├── catalog_dialogs.py # Category/Brand dialogs
│   │   │   ├── customer_dialog.py # Customer create/edit
│   │   │   ├── customer_dialogs.py# Customer detail view
│   │   │   ├── supplier_dialog.py # Supplier create/edit
│   │   │   ├── sale_dialogs.py    # Payment, unit selection, sale view
│   │   │   ├── purchase_dialogs.py# IMEI entry, payment, purchase view
│   │   │   ├── return_dialogs.py  # Return/exchange builder
│   │   │   ├── repair_dialogs.py  # Repair ticket, parts, workspace
│   │   │   ├── warranty_dialogs.py# Warranty form, claims workspace
│   │   │   ├── stock_dialogs.py   # Adjust stock, register units, status
│   │   │   ├── employee_dialogs.py# User/Role dialogs
│   │   │   ├── expense_dialogs.py # Expense form
│   │   │   ├── cash_register_dialogs.py # Open/Close/Adjust dialogs
│   │   │   ├── settings_dialogs.py# (settings inline in page)
│   │   │   ├── login_dialog.py    # Modal login dialog
│   │   │   └── owner_setup_dialog.py # First-run owner setup
│   │   └── styles/
│   │       ├── dark.qss           # Dark theme stylesheet
│   │       └── light.qss          # Light theme stylesheet
│   └── utils/
│       ├── formatters.py          # Money, date, number formatting
│       ├── storage.py             # Product image file management
│       ├── branding.py            # Login background assets
│       ├── invoice_pdf.py         # PDF invoice generation
│       └── report_exporter.py     # PDF/Excel/HTML report export
├── tests/                         # 262 tests across 15 phase files
├── data/                          # Runtime data (DB, backups, images)
├── assets/                        # Branding assets (logos, backgrounds)
├── logs/                          # Application logs
├── reports/                       # Generated PDF reports
├── exports/                       # Generated Excel exports
└── requirements.txt               # Pinned dependencies
```

---

## License

All rights reserved.
