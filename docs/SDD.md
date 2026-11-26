# PS-074 Water and Sewerage Billing Engine — System Design Document (SDD)

**Project ID**: T053-PS-074  
**Domain**: Government / Utilities — Municipal Water & Sewerage  
**Language**: Python 3.10+  
**Architecture Pattern**: Modular Monolith with Clean Domain Layer  

---

## 1. System Overview

The **Water and Sewerage Billing Engine** is a backend utility accounting and management system engineered for municipal water supply boards. The engine automates monthly meter reading ingestion, anomaly detection and estimation, progressive slab calculation, multi-month arrears accounting, FIFO payment allocation, statutory supply enforcement, administrative override commands, and comprehensive regulatory reporting.

The system is command-file-driven and operates in batch/cli mode without requiring a GUI, generating verified CSV billing registers and audit records while maintaining persistent transactional state in SQLite.

---

## 2. Architectural Principles & Pipeline

The system adopts a **modular monolithic architecture** designed around clean separation of concerns, explicit domain invariants, and idempotent execution.

```
                           +--------------------+
                           |    Input CSVs      |
                           | connections,       |
                           | readings, payments,|
                           | commands           |
                           +---------+----------+
                                     |
                                     v
                           +--------------------+
                           |  Input Validation  |
                           +---------+----------+
                                     |
                                     v
                           +--------------------+
                           | Command Processor  |
                           |  (Pre-billing)     |
                           +---------+----------+
                                     |
                                     v
                           +--------------------+
                           | Consumption Engine |
                           |  & Anomaly Engine  |
                           +---------+----------+
                                     |
                                     v
                           +--------------------+
                           |   Tariff Engine    |
                           +---------+----------+
                                     |
                                     v
                           +--------------------+
                           |   Billing Engine   |
                           +---------+----------+
                                     |
                                     v
                           +--------------------+
                           | Payment & Accounts |
                           |  (FIFO Allocation, |
                           |   Aging & Interest)|
                           +---------+----------+
                                     |
                                     v
                           +--------------------+
                           | Enforcement Engine |
                           | (Restrict / Discon)|
                           +---------+----------+
                                     |
                                     v
                           +--------------------+
                           | Command Processor  |
                           |  (Post-billing)    |
                           +---------+----------+
                                     |
                                     v
                           +--------------------+
                           |  Reporting Engine  |
                           |   & Output CSVs    |
                           +--------------------+
```

---

## 3. Subsystem Breakdown

### 3.1 Connection Management (`src/water_billing/connections`)
- Responsible for parsing, validating, and persisting consumer connection profiles.
- Validates categories (`DOMESTIC`, `NON_DOMESTIC`, `INDUSTRIAL`, `BULK`), pipe sizes, apartment flat scaling factors, and optional infrastructural flags (`sewerage_available`, `borewell_present`, `rainwater_harvesting`).
- Coordinates state transitions (`ACTIVE` <-> `RESTRICTED` <-> `DISCONNECTED`).

### 3.2 Reading Management (`src/water_billing/readings`)
- Ingests monthly meter readings per connection and billing period (`YYYY-MM`).
- Ensures chronological consistency, validates non-negative reading values, and links to prior recorded readings.

### 3.3 Consumption & Anomaly Engine (`src/water_billing/consumption`, `src/water_billing/anomalies`)
- Computes baseline consumption: $\Delta = R_t - R_{t-1}$.
- Detects meter anomalies:
  - `DOOR_LOCKED`: Premises inaccessible; applies 3-month moving average of normal readings.
  - `STUCK`: No dial movement or reported jammed; estimates average and triggers inspection order.
  - `REVERSED`: Dial backwards without replacement; flags investigation and applies baseline estimate.
  - `TAMPER_SEAL_BROKEN`: Broken utility seal; assesses $1.5\times$ benchmark consumption and statutory penalty.
  - `BURST`: Unprecedented consumption spike with verified pipe rupture; normal consumption billed at tiered rate, 50% excess waived, 50% billed at tier 1.
  - `METER_REPLACED`: Calculates consumption across old final and new initial meter registers.
- **Historical Reconciliation**: When an actual reading follows estimated periods, the total true consumption across the span is reconciled against the sum of estimated bills, issuing a balancing debit or credit.

### 3.4 Tariff Engine (`src/water_billing/tariffs`)
- Pure calculation engine operating strictly on `decimal.Decimal`.
- Evaluates category tiers, apartment flat multipliers, pipe-size minimum floors, sewerage disposal fees (25%), groundwater borewell surcharges, RWH green rebates (5%) / non-compliance penalties (25%), meter rent, and conservation cess (4%).

### 3.5 Billing Engine (`src/water_billing/billing`)
- Synthesizes consumption outputs, tariff calculations, previous arrears, delayed interest, and advance credits into an itemized monthly bill.
- Sets payment due date (15 days) and calculates early-bird prompt payment incentives.

### 3.6 Payment & Accounts Engine (`src/water_billing/payments`, `src/water_billing/accounts`)
- Processes payment transactions according to statutory FIFO hierarchy:
  1. Penalties & Fines
  2. Overdue Interest
  3. Oldest Principal Arrears
  4. Current Billing Period Dues
  5. Advance Credit Surplus
- Maintains ledger balances and categorizes outstanding dues into aging buckets (`Current`, `30 Days`, `60 Days`, `90+ Days`).
- Accrues simple interest at 1.5% per month on overdue balances.

### 3.7 Enforcement Engine (`src/water_billing/enforcement`)
- Tracks delinquent consumers across billing cycles.
- Issues `RESTRICTION_NOTICE` when arrears exceed ₹2,000 or 2 consecutive cycles.
- Generates `DISCONNECTION` orders when arrears exceed ₹5,000, 30 days elapse on restriction, or tampering is identified.
- Processes `RECONNECTION` upon full clearance of dues plus reconnection fee.

### 3.8 Command Processor (`src/water_billing/commands`)
- Evaluates administrative and inspection records from `commands.csv`:
  - `INSPECT_METER`: Dispatches field inspection tasks.
  - `REPLACE_METER`: Installs new meter and links reading history.
  - `WAIVE_PENALTY`: Authorizes executive waiver of penalties/interest.
  - `ADJUST_BILL`: Discretionary ledger credit or debit adjustment.
  - `FORCE_DISCONNECT`: Manual enforcement action.
  - `FORCE_RECONNECT`: Manual reconnection action.

### 3.9 Reporting Engine (`src/water_billing/reporting`)
- Generates the six official CSV output registers:
  1. `bills.csv`
  2. `anomaly_register.csv`
  3. `collections.csv`
  4. `arrears.csv`
  5. `enforcement.csv`
  6. `audit_log.csv`

---

## 4. Persistent Database Design (SQLite)

The database schema ensures referential integrity, indexes for fast query resolution, and historical record preservation:

```sql
-- Connections Table
CREATE TABLE IF NOT EXISTS connections (
    connection_id TEXT PRIMARY KEY,
    consumer_name TEXT NOT NULL,
    category TEXT NOT NULL,
    pipe_size_mm INTEGER NOT NULL,
    sewerage_available INTEGER NOT NULL,
    borewell_present INTEGER NOT NULL,
    rainwater_harvesting INTEGER NOT NULL,
    flat_count INTEGER NOT NULL DEFAULT 1,
    contract_demand_kl REAL NOT NULL DEFAULT 0.0,
    registration_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE'
);

-- Meter Readings Table
CREATE TABLE IF NOT EXISTS meter_readings (
    reading_id INTEGER PRIMARY KEY AUTOINCREMENT,
    connection_id TEXT NOT NULL,
    billing_period TEXT NOT NULL,
    reading_date TEXT NOT NULL,
    current_reading REAL NOT NULL,
    anomaly_type TEXT DEFAULT 'NORMAL',
    remarks TEXT,
    FOREIGN KEY(connection_id) REFERENCES connections(connection_id),
    UNIQUE(connection_id, billing_period)
);

-- Bills Table
CREATE TABLE IF NOT EXISTS bills (
    bill_id TEXT PRIMARY KEY,
    connection_id TEXT NOT NULL,
    billing_period TEXT NOT NULL,
    bill_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    previous_reading REAL NOT NULL,
    current_reading REAL NOT NULL,
    billed_consumption_kl REAL NOT NULL,
    consumption_type TEXT NOT NULL,
    water_charge TEXT NOT NULL,
    sewerage_charge TEXT NOT NULL,
    meter_rent TEXT NOT NULL,
    cess TEXT NOT NULL,
    penalties_surcharges TEXT NOT NULL,
    adjustments_rebates TEXT NOT NULL,
    current_charges TEXT NOT NULL,
    arrears TEXT NOT NULL,
    interest TEXT NOT NULL,
    advance_payment TEXT NOT NULL,
    total_payable TEXT NOT NULL,
    payment_status TEXT NOT NULL DEFAULT 'UNPAID',
    FOREIGN KEY(connection_id) REFERENCES connections(connection_id),
    UNIQUE(connection_id, billing_period)
);

-- Anomaly Register Table
CREATE TABLE IF NOT EXISTS anomaly_register (
    anomaly_id TEXT PRIMARY KEY,
    connection_id TEXT NOT NULL,
    billing_period TEXT NOT NULL,
    detected_date TEXT NOT NULL,
    anomaly_type TEXT NOT NULL,
    raw_reading REAL,
    estimated_consumption_kl REAL,
    resolution_action TEXT,
    status TEXT NOT NULL DEFAULT 'OPEN',
    FOREIGN KEY(connection_id) REFERENCES connections(connection_id)
);

-- Payments Table
CREATE TABLE IF NOT EXISTS payments (
    payment_id TEXT PRIMARY KEY,
    connection_id TEXT NOT NULL,
    payment_date TEXT NOT NULL,
    amount TEXT NOT NULL,
    payment_mode TEXT NOT NULL,
    FOREIGN KEY(connection_id) REFERENCES connections(connection_id)
);

-- Payment Collections Log Table
CREATE TABLE IF NOT EXISTS collections (
    collection_id TEXT PRIMARY KEY,
    payment_id TEXT NOT NULL,
    connection_id TEXT NOT NULL,
    payment_date TEXT NOT NULL,
    amount TEXT NOT NULL,
    allocated_penalties TEXT NOT NULL,
    allocated_interest TEXT NOT NULL,
    allocated_arrears TEXT NOT NULL,
    allocated_current TEXT NOT NULL,
    advance_credit TEXT NOT NULL,
    FOREIGN KEY(payment_id) REFERENCES payments(payment_id),
    FOREIGN KEY(connection_id) REFERENCES connections(connection_id)
);

-- Arrears Aging Table
CREATE TABLE IF NOT EXISTS arrears_aging (
    connection_id TEXT NOT NULL,
    as_of_date TEXT NOT NULL,
    current_month_due TEXT NOT NULL,
    arrears_30_days TEXT NOT NULL,
    arrears_60_days TEXT NOT NULL,
    arrears_90_plus_days TEXT NOT NULL,
    total_arrears TEXT NOT NULL,
    interest_accrued TEXT NOT NULL,
    net_balance TEXT NOT NULL,
    PRIMARY KEY(connection_id, as_of_date),
    FOREIGN KEY(connection_id) REFERENCES connections(connection_id)
);

-- Enforcement Log Table
CREATE TABLE IF NOT EXISTS enforcement_log (
    enforcement_id TEXT PRIMARY KEY,
    connection_id TEXT NOT NULL,
    action_date TEXT NOT NULL,
    action_type TEXT NOT NULL,
    trigger_reason TEXT NOT NULL,
    arrears_amount TEXT NOT NULL,
    enforcement_status TEXT NOT NULL,
    remarks TEXT,
    FOREIGN KEY(connection_id) REFERENCES connections(connection_id)
);

-- Audit Log Table
CREATE TABLE IF NOT EXISTS audit_log (
    log_id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    connection_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    authorized_by TEXT NOT NULL,
    description TEXT NOT NULL,
    debit_amount TEXT NOT NULL DEFAULT '0.00',
    credit_amount TEXT NOT NULL DEFAULT '0.00',
    balance_after TEXT NOT NULL,
    FOREIGN KEY(connection_id) REFERENCES connections(connection_id)
);
```

---

## 5. Input & Output CSV Specifications

### 5.1 Input Files
1. `connections.csv`:
   `connection_id,consumer_name,category,pipe_size_mm,sewerage_available,borewell_present,rainwater_harvesting,flat_count,contract_demand_kl,registration_date,status`
2. `readings.csv`:
   `connection_id,billing_period,reading_date,current_reading,anomaly_type,remarks`
3. `payments.csv`:
   `payment_id,connection_id,payment_date,amount,payment_mode`
4. `commands.csv`:
   `command_id,command_date,connection_id,action,parameter_1,parameter_2,remarks`

### 5.2 Generated Output Files
1. `bills.csv`:
   `bill_id,connection_id,billing_period,bill_date,due_date,previous_reading,current_reading,billed_consumption_kl,consumption_type,water_charge,sewerage_charge,meter_rent,cess,penalties_surcharges,adjustments_rebates,current_charges,arrears,interest,advance_payment,total_payable`
2. `anomaly_register.csv`:
   `anomaly_id,connection_id,billing_period,detected_date,anomaly_type,raw_reading,estimated_consumption_kl,resolution_action,status`
3. `collections.csv`:
   `collection_id,payment_id,connection_id,payment_date,amount,allocated_penalties,allocated_interest,allocated_arrears,allocated_current,advance_credit`
4. `arrears.csv`:
   `connection_id,as_of_date,current_month_due,arrears_30_days,arrears_60_days,arrears_90_plus_days,total_arrears,interest_accrued,net_balance`
5. `enforcement.csv`:
   `enforcement_id,connection_id,action_date,action_type,trigger_reason,arrears_amount,enforcement_status,remarks`
6. `audit_log.csv`:
   `log_id,timestamp,connection_id,event_type,authorized_by,description,debit_amount,credit_amount,balance_after`

