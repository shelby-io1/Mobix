# Mobix

**Offline Retail Intelligence & POS System**

A production-quality, fully offline desktop retail management application for mobile phone and accessory shops.

Built with **Python + PySide6 + SQLite + SQLAlchemy**. No internet connection required.

## Features

- **Point of Sale (POS)** — product/SKU/barcode/IMEI search, cart, discounts, tax, split payments, credit (udhar), invoice generation, receipt printing
- **Sales history** with full audit trail
- **Serialized inventory** — IMEI 1, IMEI 2, serial numbers, per-unit status tracking (IN_STOCK / RESERVED / SOLD / RETURNED / DAMAGED / LOST / REPAIRED)
- **Non-serialized inventory** — quantity tracking, cost/sell price, minimum stock, movement history
- **Purchases** — purchase orders, IMEI entry, supplier balances, atomic inventory updates
- **Customers & Suppliers** — profiles, balances, credit limits, payment history, receivables/payables
- **Returns, Refunds & Exchanges** — full/partial returns, store credit, exchanges without deleting original transactions
- **Warranty & Repairs** — warranty tracking/claims, repair tickets, parts consumption, repair revenue & profit
- **Expenses & Cash Register** — expense tracking, opening/closing cash, cash variance
- **Dashboard** — real KPIs and charts (PyQtGraph) from live database queries with date filtering
- **Reports** — sales, inventory, financial, customer, supplier, repair reports with PDF/Excel export and printing
- **Users, Roles & Permissions** — Owner / Manager / Cashier / Technician, password hashing (bcrypt), service-layer permission enforcement
- **Backup & Restore** — manual + scheduled automatic backups with validation
- **Import/Export** — CSV/Excel product, customer, and supplier imports with validation
- **Dark & Light themes** — dynamic switching via reusable QSS styles
- **Barcode scanner** workflow for fast POS entry

## Technology Stack

| Layer       | Technology                             |
|-------------|----------------------------------------|
| Language    | Python 3.13+                           |
| GUI         | PySide6 (Qt Widgets)                   |
| Database    | SQLite (embedded)                      |
| ORM         | SQLAlchemy 2.x                         |
| Validation  | Pydantic                               |
| Charts      | PyQtGraph                              |
| PDF         | ReportLab                              |
| Excel/CSV   | openpyxl                               |
| Images      | Pillow                                 |
| Barcode     | python-barcode / scanner input         |
| Security    | bcrypt                                 |
| Testing     | pytest                                 |
| Packaging   | PyInstaller                            |

## Project Structure

```
app/
├── core/          # config, constants, database, exceptions, application bootstrap
├── models/        # SQLAlchemy ORM models
├── repositories/  # data access layer
├── services/      # business logic layer (transactions, permissions)
├── ui/            # PySide6 widgets, windows, styles (light/dark QSS)
└── utils/         # helpers (formatting, validation, logging)
tests/             # unit & integration tests
scripts/           # dev tools (seed, build)
assets/            # icons, fonts, logo (bundled locally)
data/              # SQLite database and backups (runtime)
```

## Installation

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Running

```powershell
python -m app.main
```

## Status

Development is phase-based:

- [ ] Phase 0 — Environment & scaffolding
- [ ] Phase 1 — Architecture & database
- [ ] Phase 2 — Application shell & UI foundation
- [ ] Phase 3 — Products & catalog
- [ ] Phase 4 — Inventory & IMEI
- [ ] Phase 5 — Suppliers & purchases
- [ ] Phase 6 — POS & sales
- [ ] Phase 7 — Customers & credit
- [ ] Phase 8 — Returns, refunds & exchanges
- [ ] Phase 9 — Warranty & repairs
- [ ] Phase 10 — Expenses & cash register
- [ ] Phase 11 — Dashboard & reporting
- [ ] Phase 12 — Employees & permissions
- [ ] Phase 13 — Backup, restore & data management
- [ ] Phase 14 — Hardware & printing
- [ ] Phase 15 — Offline intelligence
- [ ] Phase 16 — QA & hardening
- [ ] Phase 17 — Production packaging (.exe)

## Documentation

See `ARCHITECTURE.md`, `DATABASE.md`, `INSTALLATION.md`, `USER_GUIDE.md`, `DEVELOPMENT.md`, `TESTING.md`.
