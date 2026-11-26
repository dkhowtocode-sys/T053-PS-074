# PS-074 — Water and Sewerage Billing Engine
**Project ID**: T053-PS-074  
**Domain**: Government / Utilities — Municipal Water and Sewerage  
**Language**: Python 3.10+  
**Application Type**: Command-Line / Batch Backend Accounting Engine  

---

## 1. Project Overview

The **Water and Sewerage Billing Engine** simulates and executes backend billing operations for municipal water utilities. Operating strictly via structured CSV input files, administrative commands, and embedded SQLite persistence, the engine automates:
- Multi-tier progressive volumetric billing across 4 consumer categories (`DOMESTIC`, `NON_DOMESTIC`, `INDUSTRIAL`, `BULK`).
- Apartment equi-slab scaling by unit count (`flat_count`).
- Contractual demand quota limits and excess surcharges for bulk institutions.
- Multi-stage meter anomaly detection, historical baseline estimation, and historical reconciliation (`DOOR_LOCKED`, `STUCK`, `REVERSED`, `TAMPER_SEAL_BROKEN`, `BURST`, `METER_REPLACED`).
- Statutory FIFO payment allocation hierarchy (Penalties -> Interest -> Arrears -> Current -> Advance).
- Arrears aging buckets (`Current`, `30-Day`, `60-Day`, `90+-Day`) and monthly delayed payment interest (1.5% / month).
- Progressive 3-state supply enforcement (`ACTIVE` -> `RESTRICTED` -> `DISCONNECTED` -> `RECONNECTED`).
- Six auditable regulatory reports (`bills.csv`, `anomaly_register.csv`, `collections.csv`, `arrears.csv`, `enforcement.csv`, `audit_log.csv`).

---

## 2. System Architecture

```
   +----------------------------------------------------------------+
   |                          INPUT FILES                           |
   | connections.csv | readings.csv | payments.csv | commands.csv  |
   +-------------------------------+--------------------------------+
                                   |
                                   v
   +----------------------------------------------------------------+
   |                       INPUT VALIDATION                         |
   +-------------------------------+--------------------------------+
                                   |
                                   v
   +----------------------------------------------------------------+
   |              ADMINISTRATIVE COMMAND PROCESSOR                  |
   |   Inspect, Replace Meter, Waive Penalty, Adjust Account        |
   +-------------------------------+--------------------------------+
                                   |
                                   v
   +----------------------------------------------------------------+
   |            CONSUMPTION & METER ANOMALY ENGINE                  |
   | Door-Locked, Stuck, Reversed, Tamper Seal, Burst Concession    |
   +-------------------------------+--------------------------------+
                                   |
                                   v
   +----------------------------------------------------------------+
   |                         TARIFF ENGINE                          |
   | Domestic / Commercial / Industrial / Bulk Slabs, Flat Scaling, |
   | Pipe-size Minimum Floors, 25% Sewerage, Borewell, RWH, Cess    |
   +-------------------------------+--------------------------------+
                                   |
                                   v
   +----------------------------------------------------------------+
   |                     BILL GENERATION ENGINE                     |
   | Decimal Precision, Itemized Lines, Due Date, Advance Offsets   |
   +-------------------------------+--------------------------------+
                                   |
                                   v
   +----------------------------------------------------------------+
   |              PAYMENT ENGINE & ACCOUNT LEDGER                   |
   | Strict FIFO Allocation, Aging Buckets, 1.5% Overdue Interest   |
   +-------------------------------+--------------------------------+
                                   |
                                   v
   +----------------------------------------------------------------+
   |                   SUPPLY ENFORCEMENT ENGINE                    |
   | Restriction Notices, Disconnection Orders, Reconnection Fees  |
   +-------------------------------+--------------------------------+
                                   |
                                   v
   +----------------------------------------------------------------+
   |                      REPORTING ENGINE                          |
   | bills.csv, anomaly_register.csv, collections.csv,              |
   | arrears.csv, enforcement.csv, audit_log.csv                    |
   +----------------------------------------------------------------+
```

---

## 3. Directory Structure

```
.
├── README.md                   # System documentation and operational manual
├── main.py                     # Complete self-contained engine & test suite
├── .gitignore                  # Git ignore rules
└── data/
    ├── input/                  # Batch input CSVs
    │   ├── connections.csv     # Registered water connections
    │   ├── readings.csv        # Monthly meter readings
    │   ├── payments.csv        # Consumer payments
    │   └── commands.csv        # Administrative actions
    └── output/                 # Generated statutory reports
        ├── bills.csv           # Itemised consumer bills
        ├── anomaly_register.csv# Meter anomaly records
        ├── collections.csv     # Collection reconciliation
        ├── arrears.csv         # Arrears & aging register
        ├── enforcement.csv     # Restriction/disconnection actions
        └── audit_log.csv       # Immutable administrative audit log
```

---

## 4. Key Business Rules (Traceability Summary)

| Rule ID | Module | Description |
| :--- | :--- | :--- |
| **BR-01..BR-05** | `connections` | Unique `connection_id`, 4 categories, pipe-size validations, apartment flat multiplier, bulk quotas |
| **BR-06..BR-12** | `consumption` | Chronological ingestion, normal $R_t - R_{t-1}$, dial rollover, meter replacement, exact 2-decimal fractional carry-forward, 3-month baseline |
| **BR-13..BR-18** | `anomalies` | `DOOR_LOCKED` baseline, `STUCK` inspection order, `REVERSED` dial alert, `TAMPER_SEAL_BROKEN` (1.5x + ₹2,500 - ₹50,000 fine), `BURST` 50% concession, Historical Reconciliation on actual reading |
| **BR-19..BR-25** | `tariffs` | Progressive slabs, pipe-size minimum floor, 25% sewer charge, borewell sewer fee, 5% RWH rebate / 25% penalty, 4% conservation cess |
| **BR-26..BR-28** | `billing` | `decimal.Decimal` with `ROUND_HALF_UP`, 15-day due date, itemized consolidated bill formulation |
| **BR-29..BR-32** | `payments`, `accounts` | Strict FIFO hierarchy (Penalties -> Interest -> Arrears -> Current -> Advance), aging buckets (Current, 30, 60, 90+ days), 1.5%/month overdue interest |
| **BR-33..BR-36** | `enforcement` | 3 states (`ACTIVE`, `RESTRICTED`, `DISCONNECTED`), restriction notice at ₹2,000 arrears / 2 unpaid cycles, disconnection at ₹5,000 / tampering, reconnection condition |
| **BR-37..BR-38** | `commands` | `INSPECT_METER`, `REPLACE_METER`, `WAIVE_PENALTY`, `ADJUST_BILL`, `FORCE_DISCONNECT`, `FORCE_RECONNECT`, immutable `audit_log.csv` |
| **BR-39..BR-40** | `application` | Idempotent deterministic execution, strict CSV schema validation |

*See [`docs/BUSINESS_RULES.md`](docs/BUSINESS_RULES.md) for complete specifications.*

---

## 5. Quickstart & Usage

### 5.1 Run the Full Pipeline
Execute the engine using standard Python 3.10+:
```bash
python main.py
```
Or specify explicit directory arguments:
```bash
python main.py run-pipeline --input-dir data/input --output-dir data/output --db-path billing.db
```

### 5.2 Command Output Summary
```text
=================================================================
PS-074 Municipal Water and Sewerage Billing Engine (T053-PS-074)
=================================================================
Input Directory  : data/input
Output Directory : data/output
Database         : billing.db
Executing pipeline...

Processing completed successfully!
-----------------------------------------------------------------
  Connections Registered  : 11
  Readings Ingested       : 33
  Bills Generated         : 33
  Anomalies Flagged       : 6
  Payment Collections     : 12
  Arrears Records         : 33
  Enforcement Actions     : 13
  Audit Log Entries       : 4
-----------------------------------------------------------------
Reports written to: data/output
```

---

## 6. Running the Automated Test Suite

The test suite is built directly into `main.py` and runs with **zero external dependencies** using Python's standard library:
```bash
python main.py test
```

### Test Suite Execution Output
```text
=================================================================
Running PS-074 Automated Test Suite (Unit, Integration, Acceptance)
=================================================================

Ran 41 tests in 0.271s

OK
-----------------------------------------------------------------
Total Tests Run : 41
Failures        : 0
Errors          : 0
Skipped         : 0
-----------------------------------------------------------------
ALL TESTS PASSED SUCCESSFULLY! (100% BUSINESS RULE COMPLIANCE)
```

