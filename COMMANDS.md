# PS-074 Water and Sewerage Billing Engine — Command Reference Guide

This document lists all command-line instructions to run, test, administer, and manage the **PS-074 Water and Sewerage Billing Engine** (`T053-PS-074`).

---

## 1. Prerequisites

- **Python**: Python 3.10 or higher.
- **Dependencies**: None (Uses Python standard library: `sqlite3`, `csv`, `decimal`, `unittest`, `argparse`, `dataclasses`, `pathlib`).

Verify Python installation:
```bash
python --version
```

---

## 2. Running the Billing Engine

### 2.1 Standard Execution (Recommended)
Processes input CSVs from `data/input/`, updates/persists state in `billing.db`, and outputs reports to `data/output/`:
```bash
python main.py
```
*(If no input CSV files exist, the engine will automatically generate default sample datasets and process them).*

### 2.2 Explicit Pipeline Subcommand
```bash
python main.py run-pipeline
```

### 2.3 Custom Paths & Parameters
Run with custom directories or a specific SQLite database path:
```bash
python main.py run-pipeline --input-dir path/to/custom_input --output-dir path/to/custom_output --db-path path/to/custom.db
```

---

## 3. Running the Automated Test Suite

Runs all 39 embedded unit, integration, and end-to-end acceptance tests verifying rules `[BR-01]` through `[BR-40]`:
```bash
python main.py test
```

---

## 4. Generating Sample Input Data

Generates or resets default sample datasets (`connections.csv`, `readings.csv`, `payments.csv`, `commands.csv`):

```bash
# Generate in default 'data/input/' directory:
python main.py generate-sample-data

# Generate in a custom directory:
python main.py generate-sample-data --input-dir my_test_data/input
```

---

## 5. Metadata & Help Commands

### 5.1 Version Information
```bash
python main.py version
```

### 5.2 General CLI Help
```bash
python main.py --help
```

### 5.3 Subcommand Options Help
```bash
python main.py run-pipeline --help
python main.py generate-sample-data --help
```

---

## 6. Generated Output Reports (`data/output/`)

After executing `python main.py`, the following 6 statutory reports are generated in `data/output/`:

| Output File | Description |
| :--- | :--- |
| `bills.csv` | Itemized consumer monthly bills (water, sewerage, cess, RWH rebate/penalty) |
| `anomaly_register.csv` | Flagged meter anomalies (`DOOR_LOCKED`, `STUCK`, `REVERSED`, `TAMPER_SEAL_BROKEN`, `BURST`) |
| `collections.csv` | Payment collections and reconciliation receipts |
| `arrears.csv` | Arrears aging buckets (`Current`, `30-Day`, `60-Day`, `90+-Day`) and 1.5% interest |
| `enforcement.csv` | Supply restriction notices, disconnection orders, and reconnection records |
| `audit_log.csv` | Immutable log of administrative adjustments, penalty waivers, and meter replacements |

---

## 7. Git & Version Control Commands

### 7.1 Clone the Repository (New Setup)
```bash
git clone https://github.com/dkhowtocode-sys/T053-PS-074.git
cd T053-PS-074
```

### 7.2 Check Repository Status
```bash
git status
```

### 7.3 View Recent Commits
```bash
git log --oneline -n 5
```

### 7.4 Pull Latest Changes
```bash
git pull origin main
```

### 7.5 Commit and Push Local Changes
```bash
git add main.py README.md COMMANDS.md
git commit -m "feat: your descriptive commit message"
git push origin main
```
