# PS-074 Water and Sewerage Billing Engine — Test Strategy Document

**Project ID**: T053-PS-074  
**Domain**: Government / Utilities — Municipal Water & Sewerage  

---

## 1. Testing Philosophy & Objectives

The primary objective of the testing strategy is to guarantee 100% adherence to all registered Business Rules ([BR-01] through [BR-40]), ensure bit-for-bit financial precision, and validate robust multi-month state preservation across edge cases including anomalies, disconnections, waivers, and meter replacements.

---

## 2. Test Levels & Structure

```
tests/
  ├── unit/
  │   ├── test_connections.py     # BR-01..BR-05 Validation & categories
  │   ├── test_tariffs.py         # BR-19..BR-25 Slabs, pipe minima, cess, sewerage, RWH
  │   ├── test_consumption.py     # BR-06..BR-12 Normal consumption, carry-forward, rollover
  │   ├── test_anomalies.py       # BR-13..BR-18 Anomaly detection, estimation & reconciliation
  │   ├── test_billing.py         # BR-26..BR-28 Consolidated bill generation, decimals
  │   ├── test_payments.py        # BR-29..BR-32 FIFO allocation, aging, interest
  │   ├── test_enforcement.py     # BR-33..BR-36 Restriction notices, disconnections, reconnection
  │   └── test_commands.py        # BR-37..BR-38 Administrative overrides & audit trail
  ├── integration/
  │   ├── test_billing_pipeline.py # End-to-end pipeline execution across cycles
  │   └── test_multi_month_state.py# 4-month lifecycle with aging, interest, disconnection
  ├── acceptance/
  │   └── test_end_to_end.py      # Full CSV input -> processing -> CSV output comparison
  └── fixtures/
      ├── sample_connections.csv
      ├── sample_readings.csv
      ├── sample_payments.csv
      └── sample_commands.csv
```

---

## 3. Test Coverage Matrix against Business Rules

| Business Rule | Test Suite | Test Objective |
| :--- | :--- | :--- |
| **BR-01..BR-05** | `unit/test_connections.py` | Connection registration, enums, apartment scaling, bulk quotas |
| **BR-06..BR-12** | `unit/test_consumption.py` | Reading sequences, rollover, replacement calculation, fractional precision |
| **BR-13..BR-18** | `unit/test_anomalies.py` | Door-locked, stuck, reversed, broken seal penalty, burst concession, reconciliation |
| **BR-19..BR-25** | `unit/test_tariffs.py` | Tiered slabs, pipe size minimums, 25% sewer charge, borewell cess, RWH rebate/penalty |
| **BR-26..BR-28** | `unit/test_billing.py` | Decimal rounding, due dates, rebate, consolidated bill formula |
| **BR-29..BR-32** | `unit/test_payments.py` | FIFO allocation (penalties -> interest -> arrears -> current -> advance), aging buckets |
| **BR-33..BR-36** | `unit/test_enforcement.py` | Arrears threshold, restriction notice, disconnection, reconnection condition |
| **BR-37..BR-38** | `unit/test_commands.py` | Command execution, bill adjustment, penalty waiver, force disconnect, audit log |
| **BR-39..BR-40** | `integration/test_billing_pipeline.py` | Idempotent execution, invalid CSV schema handling |
| **E2E Lifecycle**| `acceptance/test_end_to_end.py` | Full multi-period simulation with 6 output CSV verifications |

---

## 4. Execution Tools

- Compatible with Python's standard `unittest` framework:
  ```bash
  python -m unittest discover tests
  ```
- Or with `pytest` (when installed):
  ```bash
  pytest -v
  ```
- A universal test runner script `run_tests.py` is provided in the repository root to automatically run all unit, integration, and acceptance tests with formatted summary reports and zero external dependencies.

