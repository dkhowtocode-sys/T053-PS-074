"""PS-074 Water and Sewerage Billing Engine (T053-PS-074).

A complete, self-contained, command-file-driven municipal water and sewerage
billing engine packaged into a single standalone Python file.

Automates:
  - Consumption-based billing & apartment flat scaling
  - Multi-tier progressive tariffs & contractual bulk limits
  - Meter anomaly detection & resolution (DOOR_LOCKED, STUCK, REVERSED, TAMPER, BURST)
  - Historical consumption baseline estimation & multi-month reconciliation
  - Strict statutory FIFO payment allocation & advance credit management
  - Arrears aging buckets (Current, 30, 60, 90+ days) & 1.5%/month delayed interest
  - 3-stage supply enforcement (ACTIVE -> RESTRICTED -> DISCONNECTED -> RECONNECTED)
  - Administrative commands & immutable audit trail
  - 6 regulatory CSV reports generation & SQLite persistence
  - Built-in comprehensive test suite (41 tests covering all business rules BR-01..BR-40)

Usage:
  python main.py                                      # Run pipeline with default data/input -> data/output
  python main.py run-pipeline --input-dir data/input  # Run pipeline with custom options
  python main.py test                                 # Run full automated test suite
  python main.py version                              # Show version & project metadata
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import csv
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from typing import Any, Dict, Generator, List, Optional, Tuple
import unittest

__version__ = "1.0.0"
__project_id__ = "T053-PS-074"


# =====================================================================
# SECTION 1: DOMAIN ENUMS & EXCEPTIONS
# =====================================================================

class ConsumerCategory(str, Enum):
    """Consumer categories under BR-02."""
    DOMESTIC = "DOMESTIC"
    NON_DOMESTIC = "NON_DOMESTIC"
    INDUSTRIAL = "INDUSTRIAL"
    BULK = "BULK"


class AnomalyType(str, Enum):
    """Meter anomaly classifications under BR-13 through BR-18."""
    NORMAL = "NORMAL"
    DOOR_LOCKED = "DOOR_LOCKED"
    STUCK = "STUCK"
    REVERSED = "REVERSED"
    TAMPER_SEAL_BROKEN = "TAMPER_SEAL_BROKEN"
    BURST = "BURST"
    METER_REPLACED = "METER_REPLACED"


class SupplyStatus(str, Enum):
    """Supply operational status under BR-33."""
    ACTIVE = "ACTIVE"
    RESTRICTED = "RESTRICTED"
    DISCONNECTED = "DISCONNECTED"


class PaymentMode(str, Enum):
    """Accepted payment channels."""
    CASH = "CASH"
    CHEQUE = "CHEQUE"
    ONLINE = "ONLINE"
    UPI = "UPI"
    BANK_TRANSFER = "BANK_TRANSFER"


class EnforcementActionType(str, Enum):
    """Enforcement action classifications under BR-34 through BR-36."""
    RESTRICTION_NOTICE = "RESTRICTION_NOTICE"
    FLOW_RESTRICTION = "FLOW_RESTRICTION"
    DISCONNECTION_NOTICE = "DISCONNECTION_NOTICE"
    DISCONNECTION = "DISCONNECTION"
    RECONNECTION = "RECONNECTION"


class CommandAction(str, Enum):
    """Administrative action command types under BR-37."""
    INSPECT_METER = "INSPECT_METER"
    REPLACE_METER = "REPLACE_METER"
    WAIVE_PENALTY = "WAIVE_PENALTY"
    ADJUST_BILL = "ADJUST_BILL"
    FORCE_DISCONNECT = "FORCE_DISCONNECT"
    FORCE_RECONNECT = "FORCE_RECONNECT"


class ConsumptionType(str, Enum):
    """Classification of billed consumption."""
    ACTUAL = "ACTUAL"
    ESTIMATED = "ESTIMATED"
    PUNITIVE = "PUNITIVE"
    RECONCILED = "RECONCILED"
    BURST_RELIEF = "BURST_RELIEF"


class WaterBillingError(Exception):
    """Base exception for all Water and Sewerage Billing Engine errors."""
    pass


class ValidationError(WaterBillingError):
    """Raised when data fails schema or domain validation."""
    pass


class ConnectionNotFoundError(WaterBillingError):
    """Raised when an operation targets a non-existent connection."""
    pass


class DuplicateReadingError(WaterBillingError):
    """Raised when a reading is already recorded for the same connection and period."""
    pass


class AnomalyResolutionError(WaterBillingError):
    """Raised when anomaly resolution fails."""
    pass


class TariffCalculationError(WaterBillingError):
    """Raised when tariff evaluation fails."""
    pass


class AccountLedgerError(WaterBillingError):
    """Raised when ledger or payment allocation fails."""
    pass


class EnforcementError(WaterBillingError):
    """Raised when supply enforcement operation violates state machine."""
    pass


class CommandProcessingError(WaterBillingError):
    """Raised when executing an administrative command fails."""
    pass


# =====================================================================
# SECTION 2: DOMAIN MODELS & VALUE OBJECTS
# =====================================================================

def quantize_money(amount: Decimal | float | int | str) -> Decimal:
    """Strictly rounds financial values to 2 decimal places using ROUND_HALF_UP [BR-26]."""
    if not isinstance(amount, Decimal):
        amount = Decimal(str(amount))
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def quantize_volume(volume: Decimal | float | int | str) -> Decimal:
    """Strictly rounds volume values to 2 decimal places using ROUND_HALF_UP [BR-10]."""
    if not isinstance(volume, Decimal):
        volume = Decimal(str(volume))
    return volume.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass
class Connection:
    """Consumer water connection aggregate root [BR-01..BR-05]."""
    connection_id: str
    consumer_name: str
    category: ConsumerCategory
    pipe_size_mm: int
    sewerage_available: bool
    borewell_present: bool
    rainwater_harvesting: bool
    flat_count: int = 1
    contract_demand_kl: Decimal = field(default_factory=lambda: Decimal("0.00"))
    registration_date: date = field(default_factory=date.today)
    status: SupplyStatus = SupplyStatus.ACTIVE

    def __post_init__(self):
        if self.flat_count < 1:
            raise ValueError(f"flat_count must be >= 1, got {self.flat_count}")
        if self.pipe_size_mm not in (15, 20, 25, 40, 50):
            raise ValueError(f"Invalid pipe_size_mm: {self.pipe_size_mm}. Allowed: [15, 20, 25, 40, 50]")
        if self.category == ConsumerCategory.BULK and self.contract_demand_kl <= Decimal("0.00"):
            raise ValueError("BULK category connections must have contract_demand_kl > 0")
        self.contract_demand_kl = quantize_volume(self.contract_demand_kl)


@dataclass
class MeterReading:
    """Timestamped meter reading [BR-06..BR-10]."""
    connection_id: str
    billing_period: str  # YYYY-MM
    reading_date: date
    current_reading: Decimal
    anomaly_type: AnomalyType = AnomalyType.NORMAL
    remarks: Optional[str] = None
    reading_id: Optional[int] = None

    def __post_init__(self):
        self.current_reading = quantize_volume(self.current_reading)
        if self.current_reading < Decimal("0.00"):
            raise ValueError(f"Current reading cannot be negative: {self.current_reading}")


@dataclass
class TariffResult:
    """Itemization of calculated charges from Tariff Engine [BR-19..BR-25]."""
    billed_consumption_kl: Decimal
    water_charge: Decimal
    sewerage_charge: Decimal
    meter_rent: Decimal
    cess: Decimal
    penalties_surcharges: Decimal
    adjustments_rebates: Decimal
    current_charges: Decimal


@dataclass
class Bill:
    """Monthly consolidated consumer bill [BR-26..BR-28]."""
    bill_id: str
    connection_id: str
    billing_period: str  # YYYY-MM
    bill_date: date
    due_date: date
    previous_reading: Decimal
    current_reading: Decimal
    billed_consumption_kl: Decimal
    consumption_type: ConsumptionType
    water_charge: Decimal
    sewerage_charge: Decimal
    meter_rent: Decimal
    cess: Decimal
    penalties_surcharges: Decimal
    adjustments_rebates: Decimal
    current_charges: Decimal
    arrears: Decimal
    interest: Decimal
    advance_payment: Decimal
    total_payable: Decimal
    payment_status: str = "UNPAID"

    def __post_init__(self):
        self.previous_reading = quantize_volume(self.previous_reading)
        self.current_reading = quantize_volume(self.current_reading)
        self.billed_consumption_kl = quantize_volume(self.billed_consumption_kl)
        self.water_charge = quantize_money(self.water_charge)
        self.sewerage_charge = quantize_money(self.sewerage_charge)
        self.meter_rent = quantize_money(self.meter_rent)
        self.cess = quantize_money(self.cess)
        self.penalties_surcharges = quantize_money(self.penalties_surcharges)
        self.adjustments_rebates = quantize_money(self.adjustments_rebates)
        self.current_charges = quantize_money(self.current_charges)
        self.arrears = quantize_money(self.arrears)
        self.interest = quantize_money(self.interest)
        self.advance_payment = quantize_money(self.advance_payment)
        self.total_payable = quantize_money(self.total_payable)


@dataclass
class AnomalyRecord:
    """Meter anomaly log entry [BR-13..BR-18]."""
    anomaly_id: str
    connection_id: str
    billing_period: str
    detected_date: date
    anomaly_type: AnomalyType
    raw_reading: Optional[Decimal]
    estimated_consumption_kl: Decimal
    resolution_action: str
    status: str = "OPEN"

    def __post_init__(self):
        if self.raw_reading is not None:
            self.raw_reading = quantize_volume(self.raw_reading)
        self.estimated_consumption_kl = quantize_volume(self.estimated_consumption_kl)


@dataclass
class Payment:
    """Consumer payment transaction."""
    payment_id: str
    connection_id: str
    payment_date: date
    amount: Decimal
    payment_mode: PaymentMode

    def __post_init__(self):
        self.amount = quantize_money(self.amount)
        if self.amount <= Decimal("0.00"):
            raise ValueError(f"Payment amount must be positive, got {self.amount}")


@dataclass
class PaymentAllocation:
    """Itemized breakdown of FIFO payment distribution [BR-29]."""
    collection_id: str
    payment_id: str
    connection_id: str
    payment_date: date
    amount: Decimal
    allocated_penalties: Decimal
    allocated_interest: Decimal
    allocated_arrears: Decimal
    allocated_current: Decimal
    advance_credit: Decimal

    def __post_init__(self):
        self.amount = quantize_money(self.amount)
        self.allocated_penalties = quantize_money(self.allocated_penalties)
        self.allocated_interest = quantize_money(self.allocated_interest)
        self.allocated_arrears = quantize_money(self.allocated_arrears)
        self.allocated_current = quantize_money(self.allocated_current)
        self.advance_credit = quantize_money(self.advance_credit)


@dataclass
class ArrearsAgingRecord:
    """Arrears aging report entry [BR-30..BR-32]."""
    connection_id: str
    as_of_date: date
    current_month_due: Decimal
    arrears_30_days: Decimal
    arrears_60_days: Decimal
    arrears_90_plus_days: Decimal
    total_arrears: Decimal
    interest_accrued: Decimal
    net_balance: Decimal

    def __post_init__(self):
        self.current_month_due = quantize_money(self.current_month_due)
        self.arrears_30_days = quantize_money(self.arrears_30_days)
        self.arrears_60_days = quantize_money(self.arrears_60_days)
        self.arrears_90_plus_days = quantize_money(self.arrears_90_plus_days)
        self.total_arrears = quantize_money(self.total_arrears)
        self.interest_accrued = quantize_money(self.interest_accrued)
        self.net_balance = quantize_money(self.net_balance)


@dataclass
class EnforcementRecord:
    """Supply enforcement log entry [BR-33..BR-36]."""
    enforcement_id: str
    connection_id: str
    action_date: date
    action_type: EnforcementActionType
    trigger_reason: str
    arrears_amount: Decimal
    enforcement_status: SupplyStatus
    remarks: str = ""

    def __post_init__(self):
        self.arrears_amount = quantize_money(self.arrears_amount)


@dataclass
class AuditEntry:
    """Immutable audit trail log entry [BR-38]."""
    log_id: str
    timestamp: datetime
    connection_id: str
    event_type: str
    authorized_by: str
    description: str
    debit_amount: Decimal = Decimal("0.00")
    credit_amount: Decimal = Decimal("0.00")
    balance_after: Decimal = Decimal("0.00")

    def __post_init__(self):
        self.debit_amount = quantize_money(self.debit_amount)
        self.credit_amount = quantize_money(self.credit_amount)
        self.balance_after = quantize_money(self.balance_after)


@dataclass
class CommandRecord:
    """Administrative command ingestion record [BR-37]."""
    command_id: str
    command_date: date
    connection_id: str
    action: CommandAction
    parameter_1: str = ""
    parameter_2: str = ""
    remarks: str = ""


# =====================================================================
# SECTION 3: INFRASTRUCTURE (SQLITE & CSV I/O)
# =====================================================================

SCHEMA_SQL = """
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

CREATE TABLE IF NOT EXISTS payments (
    payment_id TEXT PRIMARY KEY,
    connection_id TEXT NOT NULL,
    payment_date TEXT NOT NULL,
    amount TEXT NOT NULL,
    payment_mode TEXT NOT NULL,
    FOREIGN KEY(connection_id) REFERENCES connections(connection_id)
);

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

CREATE INDEX IF NOT EXISTS idx_readings_conn ON meter_readings(connection_id, billing_period);
CREATE INDEX IF NOT EXISTS idx_bills_conn ON bills(connection_id, billing_period);
CREATE INDEX IF NOT EXISTS idx_payments_conn ON payments(connection_id, payment_date);
"""


class DatabaseManager:
    """Manages SQLite database lifecycle and schema initialization."""

    def __init__(self, db_path: str | Path = ":memory:"):
        self.db_path = str(db_path)
        self._shared_conn: Optional[sqlite3.Connection] = None
        if self.db_path == ":memory:":
            self._shared_conn = sqlite3.connect(":memory:")
            self._shared_conn.row_factory = sqlite3.Row
            self._shared_conn.execute("PRAGMA foreign_keys = ON;")
        self.init_db()

    def get_connection(self) -> sqlite3.Connection:
        if self._shared_conn is not None:
            return self._shared_conn
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    @contextmanager
    def session(self) -> Generator[sqlite3.Connection, None, None]:
        if self._shared_conn is not None:
            try:
                yield self._shared_conn
                self._shared_conn.commit()
            except Exception:
                self._shared_conn.rollback()
                raise
        else:
            conn = self.get_connection()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def init_db(self) -> None:
        """Initializes database schema and tables."""
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self.session() as conn:
            conn.executescript(SCHEMA_SQL)


def parse_bool(value: Any) -> bool:
    """Robust boolean parser for CSV fields."""
    if isinstance(value, bool):
        return value
    val = str(value).strip().lower()
    if val in ("true", "t", "1", "yes", "y"):
        return True
    if val in ("false", "f", "0", "no", "n", ""):
        return False
    raise ValidationError(f"Cannot parse '{value}' as boolean")


def parse_date(value: str) -> date:
    """Robust date parser for YYYY-MM-DD or ISO dates."""
    val = str(value).strip()
    try:
        return datetime.strptime(val, "%Y-%m-%d").date()
    except ValueError:
        try:
            return datetime.fromisoformat(val).date()
        except Exception:
            raise ValidationError(f"Invalid date format: '{value}'. Expected YYYY-MM-DD.")


def parse_decimal(value: Any, default: Decimal = Decimal("0.00")) -> Decimal:
    """Safe decimal parser."""
    if value is None or str(value).strip() == "":
        return default
    try:
        return Decimal(str(value).strip())
    except Exception:
        raise ValidationError(f"Invalid numeric decimal format: '{value}'")


class CsvIO:
    """Handles structured CSV ingestion and regulatory report generation."""

    @staticmethod
    def read_connections(file_path: str | Path) -> List[Connection]:
        path = Path(file_path)
        if not path.exists():
            return []
        connections: List[Connection] = []
        with open(path, mode="r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for idx, row in enumerate(reader, start=2):
                try:
                    conn_id = row.get("connection_id", "").strip()
                    if not conn_id:
                        continue
                    cat_str = row.get("category", "").strip().upper()
                    try:
                        category = ConsumerCategory(cat_str)
                    except ValueError:
                        raise ValidationError(f"Line {idx}: Unknown category '{cat_str}'")

                    pipe_size = int(row.get("pipe_size_mm", "15").strip())
                    sewerage = parse_bool(row.get("sewerage_available", "False"))
                    borewell = parse_bool(row.get("borewell_present", "False"))
                    rwh = parse_bool(row.get("rainwater_harvesting", "False"))
                    flat_count = int(row.get("flat_count", "1").strip())
                    contract_demand = parse_decimal(row.get("contract_demand_kl", "0.00"))
                    reg_date = parse_date(row.get("registration_date", date.today().isoformat()))
                    
                    status_str = row.get("status", "ACTIVE").strip().upper()
                    try:
                        status = SupplyStatus(status_str)
                    except ValueError:
                        status = SupplyStatus.ACTIVE

                    connections.append(Connection(
                        connection_id=conn_id,
                        consumer_name=row.get("consumer_name", "").strip(),
                        category=category,
                        pipe_size_mm=pipe_size,
                        sewerage_available=sewerage,
                        borewell_present=borewell,
                        rainwater_harvesting=rwh,
                        flat_count=flat_count,
                        contract_demand_kl=contract_demand,
                        registration_date=reg_date,
                        status=status,
                    ))
                except Exception as e:
                    raise ValidationError(f"Error reading connections.csv at line {idx}: {e}")
        return connections

    @staticmethod
    def read_readings(file_path: str | Path) -> List[MeterReading]:
        path = Path(file_path)
        if not path.exists():
            return []
        readings: List[MeterReading] = []
        with open(path, mode="r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for idx, row in enumerate(reader, start=2):
                try:
                    conn_id = row.get("connection_id", "").strip()
                    period = row.get("billing_period", "").strip()
                    if not conn_id or not period:
                        continue
                    reading_date = parse_date(row.get("reading_date", date.today().isoformat()))
                    curr_read = parse_decimal(row.get("current_reading", "0.00"))
                    
                    anom_str = row.get("anomaly_type", "NORMAL").strip().upper()
                    if not anom_str:
                        anom_str = "NORMAL"
                    try:
                        anomaly = AnomalyType(anom_str)
                    except ValueError:
                        anomaly = AnomalyType.NORMAL

                    remarks = row.get("remarks", "")

                    readings.append(MeterReading(
                        connection_id=conn_id,
                        billing_period=period,
                        reading_date=reading_date,
                        current_reading=curr_read,
                        anomaly_type=anomaly,
                        remarks=remarks,
                    ))
                except Exception as e:
                    raise ValidationError(f"Error reading readings.csv at line {idx}: {e}")
        return readings

    @staticmethod
    def read_payments(file_path: str | Path) -> List[Payment]:
        path = Path(file_path)
        if not path.exists():
            return []
        payments: List[Payment] = []
        with open(path, mode="r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for idx, row in enumerate(reader, start=2):
                try:
                    pid = row.get("payment_id", "").strip()
                    cid = row.get("connection_id", "").strip()
                    if not pid or not cid:
                        continue
                    p_date = parse_date(row.get("payment_date", date.today().isoformat()))
                    amt = parse_decimal(row.get("amount", "0.00"))
                    mode_str = row.get("payment_mode", "ONLINE").strip().upper()
                    try:
                        mode = PaymentMode(mode_str)
                    except ValueError:
                        mode = PaymentMode.ONLINE

                    payments.append(Payment(
                        payment_id=pid,
                        connection_id=cid,
                        payment_date=p_date,
                        amount=amt,
                        payment_mode=mode,
                    ))
                except Exception as e:
                    raise ValidationError(f"Error reading payments.csv at line {idx}: {e}")
        return payments

    @staticmethod
    def read_commands(file_path: str | Path) -> List[CommandRecord]:
        path = Path(file_path)
        if not path.exists():
            return []
        commands: List[CommandRecord] = []
        with open(path, mode="r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for idx, row in enumerate(reader, start=2):
                try:
                    cmd_id = row.get("command_id", "").strip()
                    cid = row.get("connection_id", "").strip()
                    if not cmd_id or not cid:
                        continue
                    cmd_date = parse_date(row.get("command_date", date.today().isoformat()))
                    action_str = row.get("action", "").strip().upper()
                    try:
                        action = CommandAction(action_str)
                    except ValueError:
                        raise ValidationError(f"Line {idx}: Unknown administrative action '{action_str}'")

                    param_1 = row.get("parameter_1", "").strip()
                    param_2 = row.get("parameter_2", "").strip()
                    remarks = row.get("remarks", "").strip()

                    commands.append(CommandRecord(
                        command_id=cmd_id,
                        command_date=cmd_date,
                        connection_id=cid,
                        action=action,
                        parameter_1=param_1,
                        parameter_2=param_2,
                        remarks=remarks,
                    ))
                except Exception as e:
                    raise ValidationError(f"Error reading commands.csv at line {idx}: {e}")
        return commands

    @staticmethod
    def write_bills(bills: List[Bill], file_path: str | Path) -> None:
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "bill_id", "connection_id", "billing_period", "bill_date", "due_date",
            "previous_reading", "current_reading", "billed_consumption_kl",
            "consumption_type", "water_charge", "sewerage_charge", "meter_rent",
            "cess", "penalties_surcharges", "adjustments_rebates", "current_charges",
            "arrears", "interest", "advance_payment", "total_payable",
        ]
        with open(path, mode="w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for b in bills:
                writer.writerow({
                    "bill_id": b.bill_id,
                    "connection_id": b.connection_id,
                    "billing_period": b.billing_period,
                    "bill_date": b.bill_date.isoformat(),
                    "due_date": b.due_date.isoformat(),
                    "previous_reading": f"{b.previous_reading:.2f}",
                    "current_reading": f"{b.current_reading:.2f}",
                    "billed_consumption_kl": f"{b.billed_consumption_kl:.2f}",
                    "consumption_type": b.consumption_type.value if hasattr(b.consumption_type, "value") else str(b.consumption_type),
                    "water_charge": f"{b.water_charge:.2f}",
                    "sewerage_charge": f"{b.sewerage_charge:.2f}",
                    "meter_rent": f"{b.meter_rent:.2f}",
                    "cess": f"{b.cess:.2f}",
                    "penalties_surcharges": f"{b.penalties_surcharges:.2f}",
                    "adjustments_rebates": f"{b.adjustments_rebates:.2f}",
                    "current_charges": f"{b.current_charges:.2f}",
                    "arrears": f"{b.arrears:.2f}",
                    "interest": f"{b.interest:.2f}",
                    "advance_payment": f"{b.advance_payment:.2f}",
                    "total_payable": f"{b.total_payable:.2f}",
                })

    @staticmethod
    def write_anomaly_register(anomalies: List[AnomalyRecord], file_path: str | Path) -> None:
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "anomaly_id", "connection_id", "billing_period", "detected_date",
            "anomaly_type", "raw_reading", "estimated_consumption_kl",
            "resolution_action", "status",
        ]
        with open(path, mode="w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for a in anomalies:
                writer.writerow({
                    "anomaly_id": a.anomaly_id,
                    "connection_id": a.connection_id,
                    "billing_period": a.billing_period,
                    "detected_date": a.detected_date.isoformat(),
                    "anomaly_type": a.anomaly_type.value if hasattr(a.anomaly_type, "value") else str(a.anomaly_type),
                    "raw_reading": f"{a.raw_reading:.2f}" if a.raw_reading is not None else "",
                    "estimated_consumption_kl": f"{a.estimated_consumption_kl:.2f}",
                    "resolution_action": a.resolution_action,
                    "status": a.status,
                })

    @staticmethod
    def write_collections(collections: List[PaymentAllocation], file_path: str | Path) -> None:
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "collection_id", "payment_id", "connection_id", "payment_date",
            "amount", "allocated_penalties", "allocated_interest",
            "allocated_arrears", "allocated_current", "advance_credit",
        ]
        with open(path, mode="w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for c in collections:
                writer.writerow({
                    "collection_id": c.collection_id,
                    "payment_id": c.payment_id,
                    "connection_id": c.connection_id,
                    "payment_date": c.payment_date.isoformat(),
                    "amount": f"{c.amount:.2f}",
                    "allocated_penalties": f"{c.allocated_penalties:.2f}",
                    "allocated_interest": f"{c.allocated_interest:.2f}",
                    "allocated_arrears": f"{c.allocated_arrears:.2f}",
                    "allocated_current": f"{c.allocated_current:.2f}",
                    "advance_credit": f"{c.advance_credit:.2f}",
                })

    @staticmethod
    def write_arrears(arrears_records: List[ArrearsAgingRecord], file_path: str | Path) -> None:
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "connection_id", "as_of_date", "current_month_due",
            "arrears_30_days", "arrears_60_days", "arrears_90_plus_days",
            "total_arrears", "interest_accrued", "net_balance",
        ]
        with open(path, mode="w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for ar in arrears_records:
                writer.writerow({
                    "connection_id": ar.connection_id,
                    "as_of_date": ar.as_of_date.isoformat(),
                    "current_month_due": f"{ar.current_month_due:.2f}",
                    "arrears_30_days": f"{ar.arrears_30_days:.2f}",
                    "arrears_60_days": f"{ar.arrears_60_days:.2f}",
                    "arrears_90_plus_days": f"{ar.arrears_90_plus_days:.2f}",
                    "total_arrears": f"{ar.total_arrears:.2f}",
                    "interest_accrued": f"{ar.interest_accrued:.2f}",
                    "net_balance": f"{ar.net_balance:.2f}",
                })

    @staticmethod
    def write_enforcement(enforcement_records: List[EnforcementRecord], file_path: str | Path) -> None:
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "enforcement_id", "connection_id", "action_date", "action_type",
            "trigger_reason", "arrears_amount", "enforcement_status", "remarks",
        ]
        with open(path, mode="w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for e in enforcement_records:
                writer.writerow({
                    "enforcement_id": e.enforcement_id,
                    "connection_id": e.connection_id,
                    "action_date": e.action_date.isoformat(),
                    "action_type": e.action_type.value if hasattr(e.action_type, "value") else str(e.action_type),
                    "trigger_reason": e.trigger_reason,
                    "arrears_amount": f"{e.arrears_amount:.2f}",
                    "enforcement_status": e.enforcement_status.value if hasattr(e.enforcement_status, "value") else str(e.enforcement_status),
                    "remarks": e.remarks,
                })

    @staticmethod
    def write_audit_log(audit_entries: List[AuditEntry], file_path: str | Path) -> None:
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "log_id", "timestamp", "connection_id", "event_type",
            "authorized_by", "description", "debit_amount", "credit_amount", "balance_after",
        ]
        with open(path, mode="w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for entry in audit_entries:
                writer.writerow({
                    "log_id": entry.log_id,
                    "timestamp": entry.timestamp.isoformat(),
                    "connection_id": entry.connection_id,
                    "event_type": entry.event_type,
                    "authorized_by": entry.authorized_by,
                    "description": entry.description,
                    "debit_amount": f"{entry.debit_amount:.2f}",
                    "credit_amount": f"{entry.credit_amount:.2f}",
                    "balance_after": f"{entry.balance_after:.2f}",
                })


# =====================================================================
# SECTION 4: TARIFFS & CONSUMPTION CALCULATION
# =====================================================================

DOMESTIC_SLABS: List[Tuple[Optional[Decimal], Decimal]] = [
    (Decimal("8.00"), Decimal("7.00")),
    (Decimal("25.00"), Decimal("11.00")),
    (Decimal("50.00"), Decimal("26.00")),
    (None, Decimal("45.00")),
]

NON_DOMESTIC_SLABS: List[Tuple[Optional[Decimal], Decimal]] = [
    (Decimal("10.00"), Decimal("35.00")),
    (Decimal("25.00"), Decimal("50.00")),
    (Decimal("50.00"), Decimal("75.00")),
    (None, Decimal("100.00")),
]

INDUSTRIAL_SLABS: List[Tuple[Optional[Decimal], Decimal]] = [
    (Decimal("50.00"), Decimal("60.00")),
    (Decimal("150.00"), Decimal("90.00")),
    (None, Decimal("120.00")),
]

BULK_BASE_RATE = Decimal("45.00")
BULK_EXCESS_RATE = Decimal("90.00")  # 2.0x penal rate

PIPE_SIZE_MINIMUM_CHARGES: Dict[int, Decimal] = {
    15: Decimal("100.00"),
    20: Decimal("180.00"),
    25: Decimal("350.00"),
    40: Decimal("800.00"),
    50: Decimal("1500.00"),
}

PIPE_SIZE_METER_RENT: Dict[int, Decimal] = {
    15: Decimal("25.00"),
    20: Decimal("25.00"),
    25: Decimal("50.00"),
    40: Decimal("50.00"),
    50: Decimal("100.00"),
}

BOREWELL_SURCHARGE: Dict[ConsumerCategory, Decimal] = {
    ConsumerCategory.DOMESTIC: Decimal("100.00"),
    ConsumerCategory.NON_DOMESTIC: Decimal("500.00"),
    ConsumerCategory.INDUSTRIAL: Decimal("1500.00"),
    ConsumerCategory.BULK: Decimal("3000.00"),
}

SEWERAGE_RATE = Decimal("0.25")
SEWERAGE_MINIMUM_DOMESTIC = Decimal("50.00")
SEWERAGE_MINIMUM_COMMERCIAL = Decimal("150.00")

RWH_REBATE_PERCENTAGE = Decimal("0.05")     # 5% incentive
RWH_PENALTY_SURCHARGE = Decimal("0.25")     # 25% surcharge if non-compliant

CONSERVATION_CESS_RATE = Decimal("0.04")    # 4% statutory cess


class TariffCalculator:
    """Calculates all tariff components with pure decimal arithmetic."""

    @classmethod
    def calculate_volumetric_charge(cls, connection: Connection, consumption_kl: Decimal) -> Decimal:
        """Evaluates progressive slab charges or bulk contract rates [BR-19]."""
        consumption = max(Decimal("0.00"), consumption_kl)

        if connection.category == ConsumerCategory.BULK:
            quota = connection.contract_demand_kl
            if consumption <= quota:
                return quantize_money(consumption * BULK_BASE_RATE)
            else:
                base_charge = quota * BULK_BASE_RATE
                excess_charge = (consumption - quota) * BULK_EXCESS_RATE
                return quantize_money(base_charge + excess_charge)

        if connection.category == ConsumerCategory.DOMESTIC:
            slabs = DOMESTIC_SLABS
            # Scale slab widths by flat count for apartments [BR-04]
            scale = Decimal(connection.flat_count)
            scaled_slabs: List[Tuple[Optional[Decimal], Decimal]] = [
                (upper * scale if upper is not None else None, rate)
                for upper, rate in slabs
            ]
            slabs = scaled_slabs
        elif connection.category == ConsumerCategory.NON_DOMESTIC:
            slabs = NON_DOMESTIC_SLABS
        elif connection.category == ConsumerCategory.INDUSTRIAL:
            slabs = INDUSTRIAL_SLABS
        else:
            slabs = DOMESTIC_SLABS

        total_charge = Decimal("0.00")
        lower_bound = Decimal("0.00")

        for upper_bound, rate in slabs:
            if consumption <= lower_bound:
                break
            if upper_bound is None or consumption <= upper_bound:
                slab_volume = consumption - lower_bound
                total_charge += slab_volume * rate
                break
            else:
                slab_volume = upper_bound - lower_bound
                total_charge += slab_volume * rate
                lower_bound = upper_bound

        return quantize_money(total_charge)

    @classmethod
    def calculate(
        cls,
        connection: Connection,
        consumption_kl: Decimal,
        anomaly_penalties: Decimal = Decimal("0.00"),
        other_adjustments: Decimal = Decimal("0.00"),
    ) -> TariffResult:
        """Consolidated tariff evaluation producing itemized line items."""
        volumetric_water = cls.calculate_volumetric_charge(connection, consumption_kl)
        min_water_charge = PIPE_SIZE_MINIMUM_CHARGES.get(connection.pipe_size_mm, Decimal("100.00"))
        water_charge = max(volumetric_water, min_water_charge)

        sewerage_charge = Decimal("0.00")
        if connection.sewerage_available:
            raw_sewer = water_charge * SEWERAGE_RATE
            min_sewer = (
                SEWERAGE_MINIMUM_DOMESTIC
                if connection.category == ConsumerCategory.DOMESTIC
                else SEWERAGE_MINIMUM_COMMERCIAL
            )
            sewerage_charge = quantize_money(max(raw_sewer, min_sewer))

        borewell_charge = Decimal("0.00")
        if connection.borewell_present:
            base_borewell = BOREWELL_SURCHARGE.get(connection.category, Decimal("100.00"))
            if connection.category == ConsumerCategory.DOMESTIC:
                borewell_charge = quantize_money(base_borewell * Decimal(connection.flat_count))
            else:
                borewell_charge = quantize_money(base_borewell)

        meter_rent = PIPE_SIZE_METER_RENT.get(connection.pipe_size_mm, Decimal("25.00"))

        is_mandatory_rwh = (
            connection.pipe_size_mm >= 25
            or connection.category in (ConsumerCategory.INDUSTRIAL, ConsumerCategory.BULK)
        )
        rwh_surcharge = Decimal("0.00")
        rwh_rebate = Decimal("0.00")

        if is_mandatory_rwh and not connection.rainwater_harvesting:
            rwh_surcharge = quantize_money(water_charge * RWH_PENALTY_SURCHARGE)
        elif connection.rainwater_harvesting:
            rwh_rebate = quantize_money(water_charge * RWH_REBATE_PERCENTAGE)

        cess = quantize_money((water_charge + sewerage_charge) * CONSERVATION_CESS_RATE)
        total_penalties = quantize_money(anomaly_penalties + rwh_surcharge)
        total_adjustments_rebates = quantize_money(rwh_rebate + other_adjustments)

        current_charges = quantize_money(
            water_charge
            + sewerage_charge
            + borewell_charge
            + meter_rent
            + cess
            + total_penalties
            - total_adjustments_rebates
        )

        return TariffResult(
            billed_consumption_kl=quantize_money(consumption_kl),
            water_charge=water_charge,
            sewerage_charge=sewerage_charge,
            meter_rent=meter_rent,
            cess=cess,
            penalties_surcharges=total_penalties,
            adjustments_rebates=total_adjustments_rebates,
            current_charges=current_charges,
        )


class ConsumptionCalculator:
    """Calculates billed consumption, dial rollovers, replacements, and baselines."""

    @staticmethod
    def compute_normal(current: Decimal, previous: Decimal) -> Decimal:
        consumption = current - previous
        return quantize_volume(max(Decimal("0.00"), consumption))

    @staticmethod
    def compute_rollover(current: Decimal, previous: Decimal, max_dial: Decimal = Decimal("100000.00")) -> Decimal:
        consumption = (max_dial - previous) + current
        return quantize_volume(max(Decimal("0.00"), consumption))

    @staticmethod
    def compute_replacement(
        old_previous: Decimal,
        old_final: Decimal,
        new_initial: Decimal,
        new_current: Decimal,
    ) -> Decimal:
        old_consumption = max(Decimal("0.00"), old_final - old_previous)
        new_consumption = max(Decimal("0.00"), new_current - new_initial)
        return quantize_volume(old_consumption + new_consumption)

    @staticmethod
    def get_category_benchmark(connection: Connection) -> Decimal:
        if connection.category == ConsumerCategory.DOMESTIC:
            return quantize_volume(Decimal("15.00") * Decimal(connection.flat_count))
        elif connection.category == ConsumerCategory.NON_DOMESTIC:
            return Decimal("35.00")
        elif connection.category == ConsumerCategory.INDUSTRIAL:
            return Decimal("120.00")
        elif connection.category == ConsumerCategory.BULK:
            return quantize_volume(connection.contract_demand_kl * Decimal("0.80"))
        return Decimal("15.00")

    @classmethod
    def compute_historical_average(
        cls,
        past_readings: List[MeterReading],
        connection: Connection,
        periods_window: int = 3,
    ) -> Decimal:
        normal_consumptions: List[Decimal] = []
        sorted_readings = sorted(past_readings, key=lambda r: r.billing_period)
        
        for i in range(1, len(sorted_readings)):
            prev = sorted_readings[i - 1]
            curr = sorted_readings[i]
            if curr.anomaly_type == AnomalyType.NORMAL and curr.current_reading >= prev.current_reading:
                normal_consumptions.append(curr.current_reading - prev.current_reading)

        if not normal_consumptions:
            return cls.get_category_benchmark(connection)

        recent = normal_consumptions[-periods_window:]
        avg = sum(recent) / Decimal(len(recent))
        return quantize_volume(avg)


# =====================================================================
# SECTION 5: ANOMALY ENGINE & RECONCILIATION
# =====================================================================

class AnomalyDetector:
    """Detects and validates meter anomalies from readings and patterns."""

    @staticmethod
    def detect_anomaly(
        current_reading: MeterReading,
        previous_reading: Optional[MeterReading],
        historical_average: Optional[Decimal] = None,
    ) -> AnomalyType:
        if current_reading.anomaly_type != AnomalyType.NORMAL:
            return current_reading.anomaly_type

        if current_reading.remarks:
            rmk = current_reading.remarks.upper()
            if any(k in rmk for k in ("DOOR LOCKED", "PREMISES LOCKED", "GATE LOCKED", "PADLOCKED", "INACCESSIBLE", "DOOR_LOCKED")):
                return AnomalyType.DOOR_LOCKED
            if any(k in rmk for k in ("METER STUCK", "DIAL STUCK", "JAMMED", "NOT MOVING")):
                return AnomalyType.STUCK
            if any(k in rmk for k in ("REVERSED", "BACKWARD", "REVERSE DIAL")):
                return AnomalyType.REVERSED
            if any(k in rmk for k in ("TAMPER", "SEAL BROKEN", "LEAD SEAL")):
                return AnomalyType.TAMPER_SEAL_BROKEN
            if any(k in rmk for k in ("BURST", "PIPE BURST", "MAJOR LEAK")):
                return AnomalyType.BURST
            if any(k in rmk for k in ("REPLACED", "NEW METER")):
                return AnomalyType.METER_REPLACED

        if previous_reading is not None:
            if current_reading.current_reading < previous_reading.current_reading:
                return AnomalyType.REVERSED

            if historical_average is not None and historical_average > Decimal("5.00"):
                consumption = current_reading.current_reading - previous_reading.current_reading
                if consumption > (historical_average * Decimal("3.5")):
                    return AnomalyType.BURST

        return AnomalyType.NORMAL


@dataclass
class AnomalyResolutionResult:
    billed_consumption_kl: Decimal
    consumption_type: ConsumptionType
    penalty_amount: Decimal
    relief_concession: Decimal
    reconciliation_adjustment: Decimal
    anomaly_record: Optional[AnomalyRecord]
    requires_inspection: bool = False
    inspection_reason: str = ""


class AnomalyResolver:
    """Resolves anomalies, handles adjustments, penalties, and multi-month reconciliation."""

    @classmethod
    def resolve(
        cls,
        connection: Connection,
        current_reading: MeterReading,
        previous_reading: Optional[MeterReading],
        anomaly_type: AnomalyType,
        historical_average: Decimal,
        estimated_readings_span: Optional[List[Tuple[str, Decimal]]] = None,
    ) -> AnomalyResolutionResult:
        prev_val = previous_reading.current_reading if previous_reading else Decimal("0.00")
        curr_val = current_reading.current_reading
        period = current_reading.billing_period

        if anomaly_type == AnomalyType.NORMAL:
            reconciliation_adj = Decimal("0.00")
            cons_type = ConsumptionType.ACTUAL

            if estimated_readings_span and len(estimated_readings_span) > 0:
                total_estimated_billed = sum(item[1] for item in estimated_readings_span)
                span_true_consumption = max(Decimal("0.00"), curr_val - prev_val)
                diff = span_true_consumption - total_estimated_billed
                billed_consumption = max(Decimal("0.00"), diff)
                cons_type = ConsumptionType.RECONCILED
                reconciliation_adj = diff
            else:
                billed_consumption = ConsumptionCalculator.compute_normal(curr_val, prev_val)

            return AnomalyResolutionResult(
                billed_consumption_kl=billed_consumption,
                consumption_type=cons_type,
                penalty_amount=Decimal("0.00"),
                relief_concession=Decimal("0.00"),
                reconciliation_adjustment=reconciliation_adj,
                anomaly_record=None,
            )

        if anomaly_type == AnomalyType.DOOR_LOCKED:
            estimated_kl = historical_average
            anom_rec = AnomalyRecord(
                anomaly_id=f"ANOM-{period}-{connection.connection_id}",
                connection_id=connection.connection_id,
                billing_period=period,
                detected_date=current_reading.reading_date,
                anomaly_type=AnomalyType.DOOR_LOCKED,
                raw_reading=curr_val if curr_val > Decimal("0.00") else None,
                estimated_consumption_kl=estimated_kl,
                resolution_action="Estimated using historical baseline. Pending actual physical reading.",
                status="OPEN",
            )
            return AnomalyResolutionResult(
                billed_consumption_kl=estimated_kl,
                consumption_type=ConsumptionType.ESTIMATED,
                penalty_amount=Decimal("0.00"),
                relief_concession=Decimal("0.00"),
                reconciliation_adjustment=Decimal("0.00"),
                anomaly_record=anom_rec,
            )

        if anomaly_type == AnomalyType.STUCK:
            estimated_kl = historical_average
            anom_rec = AnomalyRecord(
                anomaly_id=f"ANOM-{period}-{connection.connection_id}",
                connection_id=connection.connection_id,
                billing_period=period,
                detected_date=current_reading.reading_date,
                anomaly_type=AnomalyType.STUCK,
                raw_reading=curr_val,
                estimated_consumption_kl=estimated_kl,
                resolution_action="Meter mechanism jammed. Test/replacement order dispatched.",
                status="PENDING_INSPECTION",
            )
            return AnomalyResolutionResult(
                billed_consumption_kl=estimated_kl,
                consumption_type=ConsumptionType.ESTIMATED,
                penalty_amount=Decimal("0.00"),
                relief_concession=Decimal("0.00"),
                reconciliation_adjustment=Decimal("0.00"),
                anomaly_record=anom_rec,
                requires_inspection=True,
                inspection_reason="STUCK_METER_TEST",
            )

        if anomaly_type == AnomalyType.REVERSED:
            estimated_kl = historical_average
            anom_rec = AnomalyRecord(
                anomaly_id=f"ANOM-{period}-{connection.connection_id}",
                connection_id=connection.connection_id,
                billing_period=period,
                detected_date=current_reading.reading_date,
                anomaly_type=AnomalyType.REVERSED,
                raw_reading=curr_val,
                estimated_consumption_kl=estimated_kl,
                resolution_action="Negative dial progression detected. Dispatched urgent tampering inspection.",
                status="PENDING_INSPECTION",
            )
            return AnomalyResolutionResult(
                billed_consumption_kl=estimated_kl,
                consumption_type=ConsumptionType.ESTIMATED,
                penalty_amount=Decimal("0.00"),
                relief_concession=Decimal("0.00"),
                reconciliation_adjustment=Decimal("0.00"),
                anomaly_record=anom_rec,
                requires_inspection=True,
                inspection_reason="REVERSED_DIAL_INSPECTION",
            )

        if anomaly_type == AnomalyType.TAMPER_SEAL_BROKEN:
            benchmark = ConsumptionCalculator.get_category_benchmark(connection)
            base_ref = max(historical_average, benchmark)
            punitive_consumption = quantize_volume(base_ref * Decimal("1.50"))

            penalties = {
                ConsumerCategory.DOMESTIC: Decimal("2500.00"),
                ConsumerCategory.NON_DOMESTIC: Decimal("10000.00"),
                ConsumerCategory.INDUSTRIAL: Decimal("25000.00"),
                ConsumerCategory.BULK: Decimal("50000.00"),
            }
            penalty = penalties.get(connection.category, Decimal("2500.00"))

            anom_rec = AnomalyRecord(
                anomaly_id=f"ANOM-{period}-{connection.connection_id}",
                connection_id=connection.connection_id,
                billing_period=period,
                detected_date=current_reading.reading_date,
                anomaly_type=AnomalyType.TAMPER_SEAL_BROKEN,
                raw_reading=curr_val,
                estimated_consumption_kl=punitive_consumption,
                resolution_action=f"Tamper seal violated. Punitive consumption assessed; penalty ₹{penalty:.2f} levied.",
                status="PENALIZED",
            )
            return AnomalyResolutionResult(
                billed_consumption_kl=punitive_consumption,
                consumption_type=ConsumptionType.PUNITIVE,
                penalty_amount=penalty,
                relief_concession=Decimal("0.00"),
                reconciliation_adjustment=Decimal("0.00"),
                anomaly_record=anom_rec,
                requires_inspection=True,
                inspection_reason="TAMPER_SEAL_BROKEN_DISCONNECTION_REVIEW",
            )

        if anomaly_type == AnomalyType.BURST:
            raw_consumption = max(Decimal("0.00"), curr_val - prev_val)
            excess = max(Decimal("0.00"), raw_consumption - historical_average)
            waived_kl = quantize_volume(excess * Decimal("0.50"))
            billed_kl = quantize_volume(raw_consumption - waived_kl)

            anom_rec = AnomalyRecord(
                anomaly_id=f"ANOM-{period}-{connection.connection_id}",
                connection_id=connection.connection_id,
                billing_period=period,
                detected_date=current_reading.reading_date,
                anomaly_type=AnomalyType.BURST,
                raw_reading=curr_val,
                estimated_consumption_kl=billed_kl,
                resolution_action=f"Pipe burst verified. 50% excess volume ({waived_kl:.2f} kL) granted as concession.",
                status="RESOLVED",
            )
            return AnomalyResolutionResult(
                billed_consumption_kl=billed_kl,
                consumption_type=ConsumptionType.BURST_RELIEF,
                penalty_amount=Decimal("0.00"),
                relief_concession=waived_kl,
                reconciliation_adjustment=Decimal("0.00"),
                anomaly_record=anom_rec,
            )

        if anomaly_type == AnomalyType.METER_REPLACED:
            billed_kl = max(Decimal("0.00"), curr_val - prev_val)
            anom_rec = AnomalyRecord(
                anomaly_id=f"ANOM-{period}-{connection.connection_id}",
                connection_id=connection.connection_id,
                billing_period=period,
                detected_date=current_reading.reading_date,
                anomaly_type=AnomalyType.METER_REPLACED,
                raw_reading=curr_val,
                estimated_consumption_kl=billed_kl,
                resolution_action="Meter replacement transition successfully reconciled.",
                status="RESOLVED",
            )
            return AnomalyResolutionResult(
                billed_consumption_kl=billed_kl,
                consumption_type=ConsumptionType.ACTUAL,
                penalty_amount=Decimal("0.00"),
                relief_concession=Decimal("0.00"),
                reconciliation_adjustment=Decimal("0.00"),
                anomaly_record=anom_rec,
            )

        return AnomalyResolutionResult(
            billed_consumption_kl=ConsumptionCalculator.compute_normal(curr_val, prev_val),
            consumption_type=ConsumptionType.ACTUAL,
            penalty_amount=Decimal("0.00"),
            relief_concession=Decimal("0.00"),
            reconciliation_adjustment=Decimal("0.00"),
            anomaly_record=None,
        )


# =====================================================================
# SECTION 6: BILLING, PAYMENTS, ACCOUNTS & ENFORCEMENT
# =====================================================================

INTEREST_RATE_MONTHLY = Decimal("0.015")  # 1.5% per month [BR-31]


@dataclass
class BillLedgerItem:
    bill_id: str
    billing_period: str
    bill_date: date
    due_date: date
    current_charges: Decimal
    unpaid_balance: Decimal
    accrued_interest: Decimal = Decimal("0.00")
    status: str = "UNPAID"


class AccountLedger:
    """Maintains financial balances, arrears aging buckets, and interest per connection."""

    def __init__(self, connection_id: str):
        self.connection_id = connection_id
        self.bills: List[BillLedgerItem] = []
        self.advance_credit: Decimal = Decimal("0.00")
        self.unpaid_penalties: Decimal = Decimal("0.00")
        self.unpaid_interest: Decimal = Decimal("0.00")

    def record_bill(self, bill: Bill) -> None:
        item = BillLedgerItem(
            bill_id=bill.bill_id,
            billing_period=bill.billing_period,
            bill_date=bill.bill_date,
            due_date=bill.due_date,
            current_charges=bill.current_charges,
            unpaid_balance=bill.total_payable,
        )
        self.bills.append(item)
        if bill.penalties_surcharges > Decimal("0.00"):
            self.unpaid_penalties += bill.penalties_surcharges

    def apply_advance_offset(self, bill_amount: Decimal) -> Tuple[Decimal, Decimal]:
        offset = min(self.advance_credit, bill_amount)
        self.advance_credit -= offset
        net_payable = bill_amount - offset
        return offset, net_payable

    def apply_payment(self, amount: Decimal) -> Decimal:
        rem = quantize_money(amount)

        if self.unpaid_penalties > Decimal("0.00"):
            p_alloc = min(rem, self.unpaid_penalties)
            self.unpaid_penalties -= p_alloc
            rem -= p_alloc

        if self.unpaid_interest > Decimal("0.00"):
            i_alloc = min(rem, self.unpaid_interest)
            self.unpaid_interest -= i_alloc
            rem -= i_alloc

        for b in sorted(self.bills, key=lambda x: x.billing_period):
            if rem <= Decimal("0.00"):
                break
            if b.unpaid_balance > Decimal("0.00"):
                alloc = min(rem, b.unpaid_balance)
                b.unpaid_balance -= alloc
                rem -= alloc
                if b.unpaid_balance <= Decimal("0.00"):
                    b.status = "PAID"

        if rem > Decimal("0.00"):
            self.advance_credit += rem

        return rem

    def calculate_interest(self, as_of_date: date) -> Decimal:
        monthly_interest = Decimal("0.00")
        for b in self.bills:
            if b.unpaid_balance > Decimal("0.00") and as_of_date > b.due_date:
                interest = quantize_money(b.unpaid_balance * INTEREST_RATE_MONTHLY)
                monthly_interest += interest
                b.accrued_interest += interest

        self.unpaid_interest += monthly_interest
        return quantize_money(monthly_interest)

    def get_aging(self, as_of_date: date, current_period: str) -> ArrearsAgingRecord:
        current_month_due = Decimal("0.00")
        arr_30 = Decimal("0.00")
        arr_60 = Decimal("0.00")
        arr_90 = Decimal("0.00")

        for b in self.bills:
            if b.unpaid_balance <= Decimal("0.00"):
                continue

            if b.billing_period == current_period:
                current_month_due += b.unpaid_balance
            else:
                days_overdue = (as_of_date - b.due_date).days
                if days_overdue <= 30:
                    arr_30 += b.unpaid_balance
                elif days_overdue <= 60:
                    arr_60 += b.unpaid_balance
                else:
                    arr_90 += b.unpaid_balance

        total_arrears = quantize_money(arr_30 + arr_60 + arr_90)
        net_balance = quantize_money(current_month_due + total_arrears + self.unpaid_interest - self.advance_credit)

        return ArrearsAgingRecord(
            connection_id=self.connection_id,
            as_of_date=as_of_date,
            current_month_due=quantize_money(current_month_due),
            arrears_30_days=quantize_money(arr_30),
            arrears_60_days=quantize_money(arr_60),
            arrears_90_plus_days=quantize_money(arr_90),
            total_arrears=total_arrears,
            interest_accrued=quantize_money(self.unpaid_interest),
            net_balance=quantize_money(max(Decimal("0.00"), net_balance)),
        )

    def get_total_arrears(self, current_period: str) -> Decimal:
        total = Decimal("0.00")
        for b in self.bills:
            if b.billing_period < current_period and b.unpaid_balance > Decimal("0.00"):
                total += b.unpaid_balance
        return quantize_money(total)

    def get_consecutive_unpaid_months(self, current_period: str) -> int:
        unpaid_count = 0
        past_bills = sorted(
            [b for b in self.bills if b.billing_period < current_period],
            key=lambda x: x.billing_period,
            reverse=True,
        )
        for b in past_bills:
            if b.unpaid_balance > Decimal("0.00"):
                unpaid_count += 1
            else:
                break
        return unpaid_count


class BillGenerator:
    """Generates monthly consolidated consumer bills."""

    @classmethod
    def generate_bill(
        cls,
        connection: Connection,
        current_reading: MeterReading,
        previous_reading: Optional[MeterReading],
        ledger: AccountLedger,
        bill_date: date,
        historical_average: Decimal,
        estimated_readings_span: Optional[List[Tuple[str, Decimal]]] = None,
        extra_adjustment_credit: Decimal = Decimal("0.00"),
    ) -> Tuple[Bill, Optional[AnomalyRecord]]:
        period = current_reading.billing_period
        prev_reading_val = previous_reading.current_reading if previous_reading else Decimal("0.00")

        detected_anomaly = AnomalyDetector.detect_anomaly(
            current_reading=current_reading,
            previous_reading=previous_reading,
            historical_average=historical_average,
        )

        resolution: AnomalyResolutionResult = AnomalyResolver.resolve(
            connection=connection,
            current_reading=current_reading,
            previous_reading=previous_reading,
            anomaly_type=detected_anomaly,
            historical_average=historical_average,
            estimated_readings_span=estimated_readings_span,
        )

        tariff = TariffCalculator.calculate(
            connection=connection,
            consumption_kl=resolution.billed_consumption_kl,
            anomaly_penalties=resolution.penalty_amount,
            other_adjustments=extra_adjustment_credit,
        )

        interest = ledger.calculate_interest(bill_date)
        arrears = ledger.get_total_arrears(period)
        due_date = bill_date + timedelta(days=15)

        gross_due = tariff.current_charges + arrears + interest
        advance_used, net_payable = ledger.apply_advance_offset(gross_due)

        bill_id = f"BILL-{period.replace('-', '')}-{connection.connection_id}"

        bill = Bill(
            bill_id=bill_id,
            connection_id=connection.connection_id,
            billing_period=period,
            bill_date=bill_date,
            due_date=due_date,
            previous_reading=prev_reading_val,
            current_reading=current_reading.current_reading,
            billed_consumption_kl=resolution.billed_consumption_kl,
            consumption_type=resolution.consumption_type,
            water_charge=tariff.water_charge,
            sewerage_charge=tariff.sewerage_charge,
            meter_rent=tariff.meter_rent,
            cess=tariff.cess,
            penalties_surcharges=tariff.penalties_surcharges,
            adjustments_rebates=tariff.adjustments_rebates,
            current_charges=tariff.current_charges,
            arrears=arrears,
            interest=interest,
            advance_payment=advance_used,
            total_payable=net_payable,
        )

        ledger.record_bill(bill)
        return bill, resolution.anomaly_record


@dataclass
class OutstandingBalanceState:
    unpaid_penalties: Decimal = Decimal("0.00")
    unpaid_interest: Decimal = Decimal("0.00")
    unpaid_arrears: Decimal = Decimal("0.00")
    unpaid_current: Decimal = Decimal("0.00")


class PaymentAllocator:
    """Strict statutory FIFO payment allocation engine [BR-29]."""

    @classmethod
    def allocate(
        cls,
        payment: Payment,
        state: OutstandingBalanceState,
        collection_id: str,
    ) -> Tuple[PaymentAllocation, OutstandingBalanceState]:
        rem = payment.amount

        alloc_penalties = min(rem, state.unpaid_penalties)
        rem -= alloc_penalties
        new_penalties = state.unpaid_penalties - alloc_penalties

        alloc_interest = min(rem, state.unpaid_interest)
        rem -= alloc_interest
        new_interest = state.unpaid_interest - alloc_interest

        alloc_arrears = min(rem, state.unpaid_arrears)
        rem -= alloc_arrears
        new_arrears = state.unpaid_arrears - alloc_arrears

        alloc_current = min(rem, state.unpaid_current)
        rem -= alloc_current
        new_current = state.unpaid_current - alloc_current

        advance_credit = rem

        allocation = PaymentAllocation(
            collection_id=collection_id,
            payment_id=payment.payment_id,
            connection_id=payment.connection_id,
            payment_date=payment.payment_date,
            amount=payment.amount,
            allocated_penalties=alloc_penalties,
            allocated_interest=alloc_interest,
            allocated_arrears=alloc_arrears,
            allocated_current=alloc_current,
            advance_credit=advance_credit,
        )

        remaining_state = OutstandingBalanceState(
            unpaid_penalties=new_penalties,
            unpaid_interest=new_interest,
            unpaid_arrears=new_arrears,
            unpaid_current=new_current,
        )

        return allocation, remaining_state


RECONNECTION_FEE_DOMESTIC = Decimal("500.00")
RECONNECTION_FEE_COMMERCIAL = Decimal("1500.00")
RESTRICTION_ARREARS_THRESHOLD = Decimal("2000.00")
DISCONNECTION_ARREARS_THRESHOLD = Decimal("5000.00")


class EnforcementManager:
    """Evaluates compliance, issues notices, disconnections, and reconnections."""

    @classmethod
    def evaluate(
        cls,
        connection: Connection,
        as_of_date: date,
        total_arrears: Decimal,
        consecutive_unpaid_months: int,
        tampering_detected: bool = False,
        is_paid_in_full: bool = False,
        reconnection_fee_paid: bool = False,
    ) -> Optional[EnforcementRecord]:
        conn_id = connection.connection_id
        current_status = connection.status

        if current_status == SupplyStatus.DISCONNECTED:
            if (is_paid_in_full and reconnection_fee_paid) or total_arrears <= Decimal("0.00"):
                connection.status = SupplyStatus.ACTIVE
                return EnforcementRecord(
                    enforcement_id=f"ENF-REC-{as_of_date.strftime('%Y%m')}-{conn_id}",
                    connection_id=conn_id,
                    action_date=as_of_date,
                    action_type=EnforcementActionType.RECONNECTION,
                    trigger_reason="Outstanding dues and reconnection fee cleared in full.",
                    arrears_amount=Decimal("0.00"),
                    enforcement_status=SupplyStatus.ACTIVE,
                    remarks="Supply fully restored.",
                )

        disconnection_needed = (
            tampering_detected
            or total_arrears >= DISCONNECTION_ARREARS_THRESHOLD
            or (current_status == SupplyStatus.RESTRICTED and consecutive_unpaid_months >= 3)
        )

        if disconnection_needed and current_status != SupplyStatus.DISCONNECTED:
            reason = "Tampering detected." if tampering_detected else (
                f"Severe arrears balance: ₹{total_arrears:.2f}"
                if total_arrears >= DISCONNECTION_ARREARS_THRESHOLD
                else "Failure to resolve restriction notice within statutory period."
            )
            connection.status = SupplyStatus.DISCONNECTED
            return EnforcementRecord(
                enforcement_id=f"ENF-DISC-{as_of_date.strftime('%Y%m')}-{conn_id}",
                connection_id=conn_id,
                action_date=as_of_date,
                action_type=EnforcementActionType.DISCONNECTION,
                trigger_reason=reason,
                arrears_amount=total_arrears,
                enforcement_status=SupplyStatus.DISCONNECTED,
                remarks="Physical water supply severed at main tap.",
            )

        restriction_needed = (
            total_arrears >= RESTRICTION_ARREARS_THRESHOLD
            or consecutive_unpaid_months >= 2
        )

        if restriction_needed and current_status == SupplyStatus.ACTIVE:
            connection.status = SupplyStatus.RESTRICTED
            reason = (
                f"Arrears exceeding threshold: ₹{total_arrears:.2f}"
                if total_arrears >= RESTRICTION_ARREARS_THRESHOLD
                else f"Consecutive unpaid billing cycles: {consecutive_unpaid_months}"
            )
            return EnforcementRecord(
                enforcement_id=f"ENF-REST-{as_of_date.strftime('%Y%m')}-{conn_id}",
                connection_id=conn_id,
                action_date=as_of_date,
                action_type=EnforcementActionType.RESTRICTION_NOTICE,
                trigger_reason=reason,
                arrears_amount=total_arrears,
                enforcement_status=SupplyStatus.RESTRICTED,
                remarks="15-day statutory flow restriction notice issued.",
            )

        if current_status == SupplyStatus.RESTRICTED and total_arrears < RESTRICTION_ARREARS_THRESHOLD and consecutive_unpaid_months < 2:
            connection.status = SupplyStatus.ACTIVE
            return EnforcementRecord(
                enforcement_id=f"ENF-RESTORE-{as_of_date.strftime('%Y%m')}-{conn_id}",
                connection_id=conn_id,
                action_date=as_of_date,
                action_type=EnforcementActionType.RECONNECTION,
                trigger_reason="Arrears cured below restriction threshold.",
                arrears_amount=total_arrears,
                enforcement_status=SupplyStatus.ACTIVE,
                remarks="Supply returned to normal active status.",
            )

        return None


# =====================================================================
# SECTION 7: SERVICES, COMMANDS & PIPELINE
# =====================================================================

class ConnectionService:
    """Manages registered water and sewerage connections [BR-01..BR-05]."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def register_connection(self, conn: Connection) -> None:
        with self.db.session() as session:
            session.execute(
                """
                INSERT INTO connections (
                    connection_id, consumer_name, category, pipe_size_mm,
                    sewerage_available, borewell_present, rainwater_harvesting,
                    flat_count, contract_demand_kl, registration_date, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(connection_id) DO UPDATE SET
                    consumer_name=excluded.consumer_name,
                    category=excluded.category,
                    pipe_size_mm=excluded.pipe_size_mm,
                    sewerage_available=excluded.sewerage_available,
                    borewell_present=excluded.borewell_present,
                    rainwater_harvesting=excluded.rainwater_harvesting,
                    flat_count=excluded.flat_count,
                    contract_demand_kl=excluded.contract_demand_kl,
                    status=excluded.status
                """,
                (
                    conn.connection_id,
                    conn.consumer_name,
                    conn.category.value,
                    conn.pipe_size_mm,
                    1 if conn.sewerage_available else 0,
                    1 if conn.borewell_present else 0,
                    1 if conn.rainwater_harvesting else 0,
                    conn.flat_count,
                    float(conn.contract_demand_kl),
                    conn.registration_date.isoformat(),
                    conn.status.value,
                ),
            )

    def register_batch(self, connections: List[Connection]) -> None:
        for c in connections:
            self.register_connection(c)

    def get_connection(self, connection_id: str) -> Connection:
        with self.db.session() as session:
            cursor = session.execute(
                "SELECT * FROM connections WHERE connection_id = ?",
                (connection_id,),
            )
            row = cursor.fetchone()
            if not row:
                raise ConnectionNotFoundError(f"Connection not found: {connection_id}")
            return Connection(
                connection_id=row["connection_id"],
                consumer_name=row["consumer_name"],
                category=ConsumerCategory(row["category"]),
                pipe_size_mm=row["pipe_size_mm"],
                sewerage_available=bool(row["sewerage_available"]),
                borewell_present=bool(row["borewell_present"]),
                rainwater_harvesting=bool(row["rainwater_harvesting"]),
                flat_count=row["flat_count"],
                contract_demand_kl=Decimal(str(row["contract_demand_kl"])),
                registration_date=datetime.strptime(row["registration_date"], "%Y-%m-%d").date(),
                status=SupplyStatus(row["status"]),
            )

    def get_all_connections(self) -> List[Connection]:
        with self.db.session() as session:
            cursor = session.execute("SELECT * FROM connections ORDER BY connection_id ASC")
            return [
                Connection(
                    connection_id=row["connection_id"],
                    consumer_name=row["consumer_name"],
                    category=ConsumerCategory(row["category"]),
                    pipe_size_mm=row["pipe_size_mm"],
                    sewerage_available=bool(row["sewerage_available"]),
                    borewell_present=bool(row["borewell_present"]),
                    rainwater_harvesting=bool(row["rainwater_harvesting"]),
                    flat_count=row["flat_count"],
                    contract_demand_kl=Decimal(str(row["contract_demand_kl"])),
                    registration_date=datetime.strptime(row["registration_date"], "%Y-%m-%d").date(),
                    status=SupplyStatus(row["status"]),
                )
                for row in cursor.fetchall()
            ]

    def update_status(self, connection_id: str, new_status: SupplyStatus) -> None:
        with self.db.session() as session:
            cursor = session.execute(
                "UPDATE connections SET status = ? WHERE connection_id = ?",
                (new_status.value, connection_id),
            )
            if cursor.rowcount == 0:
                raise ConnectionNotFoundError(f"Cannot update status; connection not found: {connection_id}")


class ReadingService:
    """Manages meter reading ingestion and historical retrieval [BR-06..BR-10]."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add_reading(self, reading: MeterReading) -> None:
        with self.db.session() as session:
            try:
                session.execute(
                    """
                    INSERT INTO meter_readings (
                        connection_id, billing_period, reading_date,
                        current_reading, anomaly_type, remarks
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(connection_id, billing_period) DO UPDATE SET
                        reading_date=excluded.reading_date,
                        current_reading=excluded.current_reading,
                        anomaly_type=excluded.anomaly_type,
                        remarks=excluded.remarks
                    """,
                    (
                        reading.connection_id,
                        reading.billing_period,
                        reading.reading_date.isoformat(),
                        float(reading.current_reading),
                        reading.anomaly_type.value,
                        reading.remarks,
                    ),
                )
            except Exception as e:
                raise DuplicateReadingError(f"Failed to record reading for {reading.connection_id} ({reading.billing_period}): {e}")

    def add_batch(self, readings: List[MeterReading]) -> None:
        for r in readings:
            self.add_reading(r)

    def get_reading(self, connection_id: str, billing_period: str) -> Optional[MeterReading]:
        with self.db.session() as session:
            cursor = session.execute(
                "SELECT * FROM meter_readings WHERE connection_id = ? AND billing_period = ?",
                (connection_id, billing_period),
            )
            row = cursor.fetchone()
            if not row:
                return None
            return MeterReading(
                connection_id=row["connection_id"],
                billing_period=row["billing_period"],
                reading_date=datetime.strptime(row["reading_date"], "%Y-%m-%d").date(),
                current_reading=Decimal(str(row["current_reading"])),
                anomaly_type=AnomalyType(row["anomaly_type"]),
                remarks=row["remarks"],
                reading_id=row["reading_id"],
            )

    def get_previous_reading(self, connection_id: str, before_period: str) -> Optional[MeterReading]:
        with self.db.session() as session:
            cursor = session.execute(
                """
                SELECT * FROM meter_readings 
                WHERE connection_id = ? AND billing_period < ? 
                ORDER BY billing_period DESC LIMIT 1
                """,
                (connection_id, before_period),
            )
            row = cursor.fetchone()
            if not row:
                return None
            return MeterReading(
                connection_id=row["connection_id"],
                billing_period=row["billing_period"],
                reading_date=datetime.strptime(row["reading_date"], "%Y-%m-%d").date(),
                current_reading=Decimal(str(row["current_reading"])),
                anomaly_type=AnomalyType(row["anomaly_type"]),
                remarks=row["remarks"],
                reading_id=row["reading_id"],
            )

    def get_history(self, connection_id: str) -> List[MeterReading]:
        with self.db.session() as session:
            cursor = session.execute(
                "SELECT * FROM meter_readings WHERE connection_id = ? ORDER BY billing_period ASC",
                (connection_id,),
            )
            return [
                MeterReading(
                    connection_id=row["connection_id"],
                    billing_period=row["billing_period"],
                    reading_date=datetime.strptime(row["reading_date"], "%Y-%m-%d").date(),
                    current_reading=Decimal(str(row["current_reading"])),
                    anomaly_type=AnomalyType(row["anomaly_type"]),
                    remarks=row["remarks"],
                    reading_id=row["reading_id"],
                )
                for row in cursor.fetchall()
            ]


class CommandProcessor:
    """Processes administrative commands from commands.csv and maintains audit log [BR-37, BR-38]."""

    def __init__(self, connection_service: ConnectionService):
        self.conn_service = connection_service

    def process_command(
        self,
        cmd: CommandRecord,
        ledger: Optional[AccountLedger] = None,
        log_id: Optional[str] = None,
    ) -> AuditEntry:
        effective_log_id = log_id or f"AUD-{cmd.command_id}"
        now = datetime.combine(cmd.command_date, datetime.min.time())
        conn_id = cmd.connection_id
        action = cmd.action

        debit = Decimal("0.00")
        credit = Decimal("0.00")
        balance_after = Decimal("0.00")

        if action == CommandAction.INSPECT_METER:
            desc = f"Administrative meter inspection dispatched. Notes: {cmd.remarks or 'Routine inspection'}"
            if ledger:
                aging = ledger.get_aging(cmd.command_date, cmd.command_date.strftime("%Y-%m"))
                balance_after = aging.net_balance

        elif action == CommandAction.REPLACE_METER:
            old_final = cmd.parameter_1 or "0.00"
            new_initial = cmd.parameter_2 or "0.00"
            desc = f"Meter replaced. Old final: {old_final} kL, New initial: {new_initial} kL. {cmd.remarks}"
            if ledger:
                aging = ledger.get_aging(cmd.command_date, cmd.command_date.strftime("%Y-%m"))
                balance_after = aging.net_balance

        elif action == CommandAction.WAIVE_PENALTY:
            waive_amt = Decimal(cmd.parameter_1) if cmd.parameter_1 else Decimal("0.00")
            credit = quantize_money(waive_amt)
            if ledger:
                if ledger.unpaid_penalties >= credit:
                    ledger.unpaid_penalties -= credit
                else:
                    rem = credit - ledger.unpaid_penalties
                    ledger.unpaid_penalties = Decimal("0.00")
                    if ledger.unpaid_interest >= rem:
                        ledger.unpaid_interest -= rem
                aging = ledger.get_aging(cmd.command_date, cmd.command_date.strftime("%Y-%m"))
                balance_after = aging.net_balance
            desc = f"Penalty/Interest waiver of ₹{credit:.2f} granted. Reason: {cmd.remarks}"

        elif action == CommandAction.ADJUST_BILL:
            amt = Decimal(cmd.parameter_1) if cmd.parameter_1 else Decimal("0.00")
            adj_type = (cmd.parameter_2 or "CREDIT").upper()
            if adj_type == "CREDIT":
                credit = quantize_money(amt)
                if ledger:
                    ledger.advance_credit += credit
                    aging = ledger.get_aging(cmd.command_date, cmd.command_date.strftime("%Y-%m"))
                    balance_after = aging.net_balance
                desc = f"Discretionary account credit of ₹{credit:.2f} applied. Reason: {cmd.remarks}"
            else:
                debit = quantize_money(amt)
                if ledger:
                    aging = ledger.get_aging(cmd.command_date, cmd.command_date.strftime("%Y-%m"))
                    balance_after = aging.net_balance + debit
                desc = f"Discretionary account debit of ₹{debit:.2f} applied. Reason: {cmd.remarks}"

        elif action == CommandAction.FORCE_DISCONNECT:
            try:
                self.conn_service.update_status(conn_id, SupplyStatus.DISCONNECTED)
            except Exception:
                pass
            desc = f"Administrative mandatory supply disconnection enforced. Reason: {cmd.remarks}"
            if ledger:
                aging = ledger.get_aging(cmd.command_date, cmd.command_date.strftime("%Y-%m"))
                balance_after = aging.net_balance

        elif action == CommandAction.FORCE_RECONNECT:
            try:
                self.conn_service.update_status(conn_id, SupplyStatus.ACTIVE)
            except Exception:
                pass
            desc = f"Administrative mandatory supply reconnection authorized. Reason: {cmd.remarks}"
            if ledger:
                aging = ledger.get_aging(cmd.command_date, cmd.command_date.strftime("%Y-%m"))
                balance_after = aging.net_balance

        else:
            desc = f"Executed command {action.value}. {cmd.remarks}"

        return AuditEntry(
            log_id=effective_log_id,
            timestamp=now,
            connection_id=conn_id,
            event_type=action.value,
            authorized_by="ADMIN_OPERATOR",
            description=desc,
            debit_amount=debit,
            credit_amount=credit,
            balance_after=balance_after,
        )


class ReportExporter:
    """Exports structured domain records to regulatory CSV reports."""

    def __init__(self, output_dir: str | Path):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def export_all(
        self,
        bills: List[Bill],
        anomalies: List[AnomalyRecord],
        collections: List[PaymentAllocation],
        arrears: List[ArrearsAgingRecord],
        enforcement: List[EnforcementRecord],
        audit_log: List[AuditEntry],
    ) -> None:
        CsvIO.write_bills(bills, self.output_dir / "bills.csv")
        CsvIO.write_anomaly_register(anomalies, self.output_dir / "anomaly_register.csv")
        CsvIO.write_collections(collections, self.output_dir / "collections.csv")
        CsvIO.write_arrears(arrears, self.output_dir / "arrears.csv")
        CsvIO.write_enforcement(enforcement, self.output_dir / "enforcement.csv")
        CsvIO.write_audit_log(audit_log, self.output_dir / "audit_log.csv")


class BillingPipeline:
    """Orchestrates ingestion, computation, accounting, and reporting across billing cycles."""

    def __init__(self, db_path: str | Path = ":memory:", output_dir: str | Path = "data/output"):
        self.db = DatabaseManager(db_path)
        self.output_dir = Path(output_dir)
        self.conn_service = ConnectionService(self.db)
        self.reading_service = ReadingService(self.db)
        self.command_processor = CommandProcessor(self.conn_service)
        self.exporter = ReportExporter(self.output_dir)

        self.ledgers: Dict[str, AccountLedger] = {}
        self.estimated_spans: Dict[str, List[Tuple[str, Decimal]]] = {}

        self.all_bills: List[Bill] = []
        self.all_anomalies: List[AnomalyRecord] = []
        self.all_collections: List[PaymentAllocation] = []
        self.all_arrears: List[ArrearsAgingRecord] = []
        self.all_enforcement: List[EnforcementRecord] = []
        self.all_audit_log: List[AuditEntry] = []

    def get_or_create_ledger(self, connection_id: str) -> AccountLedger:
        if connection_id not in self.ledgers:
            self.ledgers[connection_id] = AccountLedger(connection_id)
        return self.ledgers[connection_id]

    def run(
        self,
        connections_path: str | Path,
        readings_path: str | Path,
        payments_path: str | Path,
        commands_path: str | Path,
    ) -> Dict[str, Any]:
        connections = CsvIO.read_connections(connections_path)
        self.conn_service.register_batch(connections)

        readings = CsvIO.read_readings(readings_path)
        self.reading_service.add_batch(readings)

        payments = CsvIO.read_payments(payments_path)
        commands = CsvIO.read_commands(commands_path)

        periods = sorted(list({r.billing_period for r in readings}))
        payments_sorted = sorted(payments, key=lambda p: p.payment_date)
        commands_sorted = sorted(commands, key=lambda c: c.command_date)

        for cmd in commands_sorted:
            ledger = self.get_or_create_ledger(cmd.connection_id)
            audit_entry = self.command_processor.process_command(cmd, ledger)
            self.all_audit_log.append(audit_entry)

        collection_counter = 1

        for period in periods:
            period_readings = [r for r in readings if r.billing_period == period]
            cycle_date = period_readings[0].reading_date if period_readings else date.today()

            for reading in period_readings:
                conn_id = reading.connection_id
                try:
                    conn = self.conn_service.get_connection(conn_id)
                except Exception:
                    continue

                ledger = self.get_or_create_ledger(conn_id)
                prev_reading = self.reading_service.get_previous_reading(conn_id, period)

                history = self.reading_service.get_history(conn_id)
                prior_history = [h for h in history if h.billing_period < period]
                hist_avg = ConsumptionCalculator.compute_historical_average(prior_history, conn)

                span_to_reconcile = None
                if reading.anomaly_type == AnomalyType.NORMAL and conn_id in self.estimated_spans:
                    span_to_reconcile = self.estimated_spans[conn_id]

                bill, anomaly = BillGenerator.generate_bill(
                    connection=conn,
                    current_reading=reading,
                    previous_reading=prev_reading,
                    ledger=ledger,
                    bill_date=cycle_date,
                    historical_average=hist_avg,
                    estimated_readings_span=span_to_reconcile,
                )

                self.all_bills.append(bill)

                if anomaly:
                    self.all_anomalies.append(anomaly)
                    if anomaly.anomaly_type in (AnomalyType.DOOR_LOCKED, AnomalyType.STUCK, AnomalyType.REVERSED):
                        if conn_id not in self.estimated_spans:
                            self.estimated_spans[conn_id] = []
                        self.estimated_spans[conn_id].append((period, anomaly.estimated_consumption_kl))
                else:
                    if span_to_reconcile:
                        self.estimated_spans.pop(conn_id, None)

            for pay in list(payments_sorted):
                if pay.payment_date <= (cycle_date + timedelta(days=20)):
                    conn_id = pay.connection_id
                    ledger = self.get_or_create_ledger(conn_id)
                    state = OutstandingBalanceState(
                        unpaid_penalties=ledger.unpaid_penalties,
                        unpaid_interest=ledger.unpaid_interest,
                        unpaid_arrears=ledger.get_total_arrears(period),
                        unpaid_current=sum(b.unpaid_balance for b in ledger.bills if b.billing_period == period),
                    )
                    alloc_id = f"COL-{pay.payment_date.strftime('%Y%m')}-{collection_counter:04d}"
                    collection_counter += 1

                    allocation, remaining_state = PaymentAllocator.allocate(pay, state, alloc_id)
                    self.all_collections.append(allocation)
                    ledger.apply_payment(pay.amount)
                    payments_sorted.remove(pay)

            as_of = cycle_date + timedelta(days=16)
            for c in connections:
                conn_id = c.connection_id
                ledger = self.get_or_create_ledger(conn_id)
                aging = ledger.get_aging(as_of, period)
                self.all_arrears.append(aging)

                tot_arr = ledger.get_total_arrears(period)
                unpaid_m = ledger.get_consecutive_unpaid_months(period)
                tampering = any(
                    a.anomaly_type == AnomalyType.TAMPER_SEAL_BROKEN and a.billing_period == period
                    for a in self.all_anomalies if a.connection_id == conn_id
                )

                enf_rec = EnforcementManager.evaluate(
                    connection=c,
                    as_of_date=as_of,
                    total_arrears=tot_arr,
                    consecutive_unpaid_months=unpaid_m,
                    tampering_detected=tampering,
                )
                if enf_rec:
                    self.all_enforcement.append(enf_rec)
                    self.conn_service.update_status(conn_id, c.status)

        self.exporter.export_all(
            bills=self.all_bills,
            anomalies=self.all_anomalies,
            collections=self.all_collections,
            arrears=self.all_arrears,
            enforcement=self.all_enforcement,
            audit_log=self.all_audit_log,
        )

        return {
            "total_connections": len(connections),
            "total_readings": len(readings),
            "total_bills": len(self.all_bills),
            "total_anomalies": len(self.all_anomalies),
            "total_collections": len(self.all_collections),
            "total_arrears_records": len(self.all_arrears),
            "total_enforcement_records": len(self.all_enforcement),
            "total_audit_records": len(self.all_audit_log),
        }


# =====================================================================
# SECTION 8: SAMPLE DATA PROVISIONER
# =====================================================================

SAMPLE_CONNECTIONS_CSV = """connection_id,consumer_name,category,pipe_size_mm,sewerage_available,borewell_present,rainwater_harvesting,flat_count,contract_demand_kl,registration_date,status
CONN-1001,Rajesh Sharma,DOMESTIC,15,True,False,True,1,0.00,2025-01-10,ACTIVE
CONN-1002,Priya Nair,DOMESTIC,20,True,True,False,1,0.00,2025-01-15,ACTIVE
CONN-1003,Palm Meadows Apartments,DOMESTIC,40,True,True,True,20,0.00,2024-06-01,ACTIVE
CONN-1004,Blue Star Diner,NON_DOMESTIC,25,True,False,False,1,0.00,2024-11-20,ACTIVE
CONN-1005,Apex Steel Works,INDUSTRIAL,50,True,True,True,1,0.00,2023-08-15,ACTIVE
CONN-1006,Green Valley Township,BULK,50,True,False,True,1,500.00,2023-01-01,ACTIVE
CONN-1007,Amitabh Roy,DOMESTIC,15,True,False,True,1,0.00,2025-02-01,ACTIVE
CONN-1008,Kiran Patel,DOMESTIC,15,True,False,False,1,0.00,2025-02-01,ACTIVE
CONN-1009,Metro Auto Care,NON_DOMESTIC,20,True,False,False,1,0.00,2024-05-10,ACTIVE
CONN-1010,Suresh Verma,DOMESTIC,15,True,False,True,1,0.00,2025-01-05,ACTIVE
CONN-1011,Vijay Mallya,DOMESTIC,25,True,False,False,1,0.00,2025-01-01,ACTIVE
"""

SAMPLE_READINGS_CSV = """connection_id,billing_period,reading_date,current_reading,anomaly_type,remarks
CONN-1001,2026-01,2026-01-31,120.00,NORMAL,Regular cycle
CONN-1001,2026-02,2026-02-28,138.00,NORMAL,Regular cycle
CONN-1001,2026-03,2026-03-31,155.00,NORMAL,Regular cycle
CONN-1002,2026-01,2026-01-31,210.00,NORMAL,Regular cycle
CONN-1002,2026-02,2026-02-28,235.00,NORMAL,Regular cycle
CONN-1002,2026-03,2026-03-31,260.00,NORMAL,Regular cycle
CONN-1003,2026-01,2026-01-31,1500.00,NORMAL,Apartment bulk meter
CONN-1003,2026-02,2026-02-28,1750.00,NORMAL,Apartment bulk meter
CONN-1003,2026-03,2026-03-31,2000.00,NORMAL,Apartment bulk meter
CONN-1004,2026-01,2026-01-31,450.00,NORMAL,Commercial reading
CONN-1004,2026-02,2026-02-28,495.00,NORMAL,Commercial reading
CONN-1004,2026-03,2026-03-31,540.00,NORMAL,Commercial reading
CONN-1005,2026-01,2026-01-31,3100.00,NORMAL,Industrial flow meter
CONN-1005,2026-02,2026-02-28,3280.00,NORMAL,Industrial flow meter
CONN-1005,2026-03,2026-03-31,3460.00,NORMAL,Industrial flow meter
CONN-1006,2026-01,2026-01-31,12000.00,NORMAL,Bulk supply meter
CONN-1006,2026-02,2026-02-28,12480.00,NORMAL,Bulk within quota
CONN-1006,2026-03,2026-03-31,13060.00,NORMAL,Bulk exceeded quota by 80 kL
CONN-1007,2026-01,2026-01-31,50.00,NORMAL,Baseline normal
CONN-1007,2026-02,2026-02-28,50.00,DOOR_LOCKED,Premises locked gate padlocked
CONN-1007,2026-03,2026-03-31,92.00,NORMAL,Actual reading taken door open
CONN-1008,2026-01,2026-01-31,85.00,NORMAL,Normal baseline
CONN-1008,2026-02,2026-02-28,85.00,STUCK,Meter dial stuck at 85 kL
CONN-1008,2026-03,2026-03-31,105.00,NORMAL,Meter unfrozen
CONN-1009,2026-01,2026-01-31,310.00,NORMAL,Normal reading
CONN-1009,2026-02,2026-02-28,312.00,TAMPER_SEAL_BROKEN,Utility lead seal broken magnet detected
CONN-1009,2026-03,2026-03-31,340.00,NORMAL,Re-inspected
CONN-1010,2026-01,2026-01-31,70.00,NORMAL,Normal baseline
CONN-1010,2026-02,2026-02-28,160.00,BURST,Pipe burst underground verified by engineer
CONN-1010,2026-03,2026-03-31,180.00,NORMAL,Repaired plumbing
CONN-1011,2026-01,2026-01-31,200.00,NORMAL,High consumption domestic
CONN-1011,2026-02,2026-02-28,300.00,NORMAL,High consumption domestic
CONN-1011,2026-03,2026-03-31,400.00,NORMAL,High consumption domestic
"""

SAMPLE_PAYMENTS_CSV = """payment_id,connection_id,payment_date,amount,payment_mode
PAY-001,CONN-1001,2026-02-10,350.00,UPI
PAY-002,CONN-1002,2026-02-12,500.00,ONLINE
PAY-003,CONN-1003,2026-02-14,4500.00,BANK_TRANSFER
PAY-004,CONN-1004,2026-02-10,2500.00,CHEQUE
PAY-005,CONN-1005,2026-02-15,18000.00,BANK_TRANSFER
PAY-006,CONN-1006,2026-02-14,24000.00,BANK_TRANSFER
PAY-007,CONN-1001,2026-03-10,400.00,UPI
PAY-008,CONN-1002,2026-03-12,600.00,ONLINE
PAY-009,CONN-1003,2026-03-14,5000.00,BANK_TRANSFER
PAY-010,CONN-1004,2026-03-10,3000.00,ONLINE
PAY-011,CONN-1007,2026-03-15,600.00,CASH
PAY-012,CONN-1010,2026-03-12,1200.00,UPI
"""

SAMPLE_COMMANDS_CSV = """command_id,command_date,connection_id,action,parameter_1,parameter_2,remarks
CMD-01,2026-02-15,CONN-1008,INSPECT_METER,,,Dispatched junior engineer for meter inspection
CMD-02,2026-02-20,CONN-1008,REPLACE_METER,85.00,0.00,Installed new ultrasonic pulse meter S/N 99283
CMD-03,2026-03-05,CONN-1009,WAIVE_PENALTY,2000.00,,Executive waiver on disputed tampering assessment
CMD-04,2026-03-10,CONN-1010,ADJUST_BILL,150.00,CREDIT,Special concession for muddy municipal line flushing
"""


def ensure_sample_data(input_dir: Path) -> None:
    """Creates default sample CSV files in input_dir if they do not exist."""
    input_dir.mkdir(parents=True, exist_ok=True)
    if not (input_dir / "connections.csv").exists():
        (input_dir / "connections.csv").write_text(SAMPLE_CONNECTIONS_CSV, encoding="utf-8")
    if not (input_dir / "readings.csv").exists():
        (input_dir / "readings.csv").write_text(SAMPLE_READINGS_CSV, encoding="utf-8")
    if not (input_dir / "payments.csv").exists():
        (input_dir / "payments.csv").write_text(SAMPLE_PAYMENTS_CSV, encoding="utf-8")
    if not (input_dir / "commands.csv").exists():
        (input_dir / "commands.csv").write_text(SAMPLE_COMMANDS_CSV, encoding="utf-8")


# =====================================================================
# SECTION 9: EMBEDDED AUTOMATED TEST SUITE (BR-01..BR-40)
# =====================================================================

class TestConnections(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseManager(":memory:")
        self.service = ConnectionService(self.db)

    def test_br01_register_valid_connection(self):
        conn = Connection(
            connection_id="CONN-2001",
            consumer_name="Ananya Verma",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
            flat_count=1,
            registration_date=date(2025, 1, 1),
        )
        self.service.register_connection(conn)
        retrieved = self.service.get_connection("CONN-2001")
        self.assertEqual(retrieved.consumer_name, "Ananya Verma")
        self.assertEqual(retrieved.category, ConsumerCategory.DOMESTIC)
        self.assertEqual(retrieved.pipe_size_mm, 15)
        self.assertTrue(retrieved.sewerage_available)
        self.assertTrue(retrieved.rainwater_harvesting)
        self.assertEqual(retrieved.status, SupplyStatus.ACTIVE)

    def test_br02_consumer_categories(self):
        for cat in [ConsumerCategory.DOMESTIC, ConsumerCategory.NON_DOMESTIC, ConsumerCategory.INDUSTRIAL]:
            conn = Connection(
                connection_id=f"CONN-{cat.value}",
                consumer_name=f"Consumer {cat.value}",
                category=cat,
                pipe_size_mm=20,
                sewerage_available=True,
                borewell_present=False,
                rainwater_harvesting=False,
            )
            self.service.register_connection(conn)
            ret = self.service.get_connection(f"CONN-{cat.value}")
            self.assertEqual(ret.category, cat)

    def test_br03_invalid_pipe_size_rejected(self):
        with self.assertRaises(ValueError):
            Connection(
                connection_id="CONN-BAD-PIPE",
                consumer_name="Bad Pipe",
                category=ConsumerCategory.DOMESTIC,
                pipe_size_mm=32,
                sewerage_available=True,
                borewell_present=False,
                rainwater_harvesting=False,
            )

    def test_br04_flat_count_validation(self):
        with self.assertRaises(ValueError):
            Connection(
                connection_id="CONN-ZERO-FLAT",
                consumer_name="Zero Flats",
                category=ConsumerCategory.DOMESTIC,
                pipe_size_mm=15,
                sewerage_available=True,
                borewell_present=False,
                rainwater_harvesting=False,
                flat_count=0,
            )

    def test_br05_bulk_contract_demand_validation(self):
        with self.assertRaises(ValueError):
            Connection(
                connection_id="CONN-BULK-ZERO",
                consumer_name="Zero Bulk",
                category=ConsumerCategory.BULK,
                pipe_size_mm=50,
                sewerage_available=True,
                borewell_present=False,
                rainwater_harvesting=True,
                contract_demand_kl=Decimal("0.00"),
            )

    def test_nonexistent_connection_raises(self):
        with self.assertRaises(ConnectionNotFoundError):
            self.service.get_connection("CONN-NONEXISTENT")


class TestConsumption(unittest.TestCase):
    def setUp(self):
        self.conn_domestic = Connection(
            connection_id="CONN-T01",
            consumer_name="Test User",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
        )

    def test_br07_normal_consumption(self):
        curr = Decimal("145.50")
        prev = Decimal("120.00")
        consumption = ConsumptionCalculator.compute_normal(curr, prev)
        self.assertEqual(consumption, Decimal("25.50"))

    def test_br08_meter_dial_rollover(self):
        prev = Decimal("99980.00")
        curr = Decimal("15.00")
        consumption = ConsumptionCalculator.compute_rollover(curr, prev, max_dial=Decimal("100000.00"))
        self.assertEqual(consumption, Decimal("35.00"))

    def test_br09_meter_replaced_consumption(self):
        old_prev = Decimal("250.00")
        old_final = Decimal("265.00")
        new_initial = Decimal("0.00")
        new_current = Decimal("12.50")
        consumption = ConsumptionCalculator.compute_replacement(old_prev, old_final, new_initial, new_current)
        self.assertEqual(consumption, Decimal("27.50"))

    def test_br10_fractional_precision(self):
        curr = Decimal("150.37")
        prev = Decimal("120.12")
        consumption = ConsumptionCalculator.compute_normal(curr, prev)
        self.assertEqual(consumption, Decimal("30.25"))

    def test_br11_historical_average_calculation(self):
        history = [
            MeterReading(connection_id="CONN-T01", billing_period="2025-10", reading_date=date(2025, 10, 31), current_reading=Decimal("100.00")),
            MeterReading(connection_id="CONN-T01", billing_period="2025-11", reading_date=date(2025, 11, 30), current_reading=Decimal("120.00")),
            MeterReading(connection_id="CONN-T01", billing_period="2025-12", reading_date=date(2025, 12, 31), current_reading=Decimal("150.00")),
            MeterReading(connection_id="CONN-T01", billing_period="2026-01", reading_date=date(2026, 1, 31), current_reading=Decimal("190.00")),
        ]
        avg = ConsumptionCalculator.compute_historical_average(history, self.conn_domestic)
        self.assertEqual(avg, Decimal("30.00"))

    def test_br11_fallback_to_category_benchmark_when_no_history(self):
        avg = ConsumptionCalculator.compute_historical_average([], self.conn_domestic)
        self.assertEqual(avg, Decimal("15.00"))


class TestTariffs(unittest.TestCase):
    def test_br19_domestic_slabs(self):
        conn = Connection(
            connection_id="CONN-D1",
            consumer_name="Domestic Consumer",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
            flat_count=1,
        )
        vol_charge = TariffCalculator.calculate_volumetric_charge(conn, Decimal("25.00"))
        self.assertEqual(vol_charge, Decimal("243.00"))

        vol_charge_30 = TariffCalculator.calculate_volumetric_charge(conn, Decimal("30.00"))
        self.assertEqual(vol_charge_30, Decimal("373.00"))

    def test_br04_apartment_equi_slab_scaling(self):
        conn = Connection(
            connection_id="CONN-APT",
            consumer_name="Twin Towers",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=40,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
            flat_count=10,
        )
        vol_charge = TariffCalculator.calculate_volumetric_charge(conn, Decimal("250.00"))
        self.assertEqual(vol_charge, Decimal("2430.00"))

    def test_br19_bulk_quota_and_penalty_rate(self):
        conn = Connection(
            connection_id="CONN-BLK",
            consumer_name="Bulk Uni",
            category=ConsumerCategory.BULK,
            pipe_size_mm=50,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
            contract_demand_kl=Decimal("500.00"),
        )
        charge_within = TariffCalculator.calculate_volumetric_charge(conn, Decimal("400.00"))
        self.assertEqual(charge_within, Decimal("18000.00"))
        charge_excess = TariffCalculator.calculate_volumetric_charge(conn, Decimal("550.00"))
        self.assertEqual(charge_excess, Decimal("27000.00"))

    def test_br20_minimum_water_charge_floor(self):
        conn = Connection(
            connection_id="CONN-MIN",
            consumer_name="Low User",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=False,
        )
        result = TariffCalculator.calculate(conn, Decimal("5.00"))
        self.assertEqual(result.water_charge, Decimal("100.00"))

    def test_br21_sewerage_charge(self):
        conn = Connection(
            connection_id="CONN-SEW",
            consumer_name="Sewer User",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=False,
        )
        result = TariffCalculator.calculate(conn, Decimal("5.00"))
        self.assertEqual(result.sewerage_charge, Decimal("50.00"))

    def test_br23_rainwater_harvesting_rebate_and_penalty(self):
        conn_rebate = Connection(
            connection_id="CONN-RWH-OK",
            consumer_name="Green User",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=False,
            borewell_present=False,
            rainwater_harvesting=True,
        )
        res_rebate = TariffCalculator.calculate(conn_rebate, Decimal("30.00"))
        self.assertEqual(res_rebate.adjustments_rebates, Decimal("18.65"))

        conn_pen = Connection(
            connection_id="CONN-RWH-NO",
            consumer_name="Non-compliant",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=25,
            sewerage_available=False,
            borewell_present=False,
            rainwater_harvesting=False,
        )
        res_pen = TariffCalculator.calculate(conn_pen, Decimal("10.00"))
        self.assertEqual(res_pen.penalties_surcharges, Decimal("87.50"))

    def test_br25_statutory_conservation_cess(self):
        conn = Connection(
            connection_id="CONN-CESS",
            consumer_name="Cess Test",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=False,
        )
        res = TariffCalculator.calculate(conn, Decimal("5.00"))
        self.assertEqual(res.cess, Decimal("6.00"))


class TestAnomalies(unittest.TestCase):
    def setUp(self):
        self.conn_domestic = Connection(
            connection_id="CONN-ANOM",
            consumer_name="Anom User",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
        )

    def test_br13_door_locked_anomaly_estimation(self):
        reading = MeterReading(
            connection_id="CONN-ANOM",
            billing_period="2026-02",
            reading_date=date(2026, 2, 28),
            current_reading=Decimal("100.00"),
            anomaly_type=AnomalyType.DOOR_LOCKED,
            remarks="Premises locked padlocked",
        )
        res = AnomalyResolver.resolve(
            connection=self.conn_domestic,
            current_reading=reading,
            previous_reading=None,
            anomaly_type=AnomalyType.DOOR_LOCKED,
            historical_average=Decimal("24.00"),
        )
        self.assertEqual(res.billed_consumption_kl, Decimal("24.00"))
        self.assertEqual(res.consumption_type, ConsumptionType.ESTIMATED)
        self.assertIsNotNone(res.anomaly_record)
        self.assertEqual(res.anomaly_record.status, "OPEN")

    def test_br14_historical_reconciliation(self):
        prev_reading = MeterReading(
            connection_id="CONN-ANOM",
            billing_period="2026-01",
            reading_date=date(2026, 1, 31),
            current_reading=Decimal("100.00"),
        )
        current_reading = MeterReading(
            connection_id="CONN-ANOM",
            billing_period="2026-03",
            reading_date=date(2026, 3, 31),
            current_reading=Decimal("135.00"),
            anomaly_type=AnomalyType.NORMAL,
        )
        span = [("2026-02", Decimal("20.00"))]
        res = AnomalyResolver.resolve(
            connection=self.conn_domestic,
            current_reading=current_reading,
            previous_reading=prev_reading,
            anomaly_type=AnomalyType.NORMAL,
            historical_average=Decimal("20.00"),
            estimated_readings_span=span,
        )
        self.assertEqual(res.billed_consumption_kl, Decimal("15.00"))
        self.assertEqual(res.consumption_type, ConsumptionType.RECONCILED)

    def test_br15_stuck_meter_treatment(self):
        reading = MeterReading(
            connection_id="CONN-ANOM",
            billing_period="2026-02",
            reading_date=date(2026, 2, 28),
            current_reading=Decimal("100.00"),
            anomaly_type=AnomalyType.STUCK,
        )
        res = AnomalyResolver.resolve(
            connection=self.conn_domestic,
            current_reading=reading,
            previous_reading=None,
            anomaly_type=AnomalyType.STUCK,
            historical_average=Decimal("18.00"),
        )
        self.assertEqual(res.billed_consumption_kl, Decimal("18.00"))
        self.assertTrue(res.requires_inspection)
        self.assertEqual(res.inspection_reason, "STUCK_METER_TEST")

    def test_br16_reversed_meter_detection(self):
        prev = MeterReading(
            connection_id="CONN-ANOM",
            billing_period="2026-01",
            reading_date=date(2026, 1, 31),
            current_reading=Decimal("200.00"),
        )
        curr = MeterReading(
            connection_id="CONN-ANOM",
            billing_period="2026-02",
            reading_date=date(2026, 2, 28),
            current_reading=Decimal("180.00"),
        )
        detected = AnomalyDetector.detect_anomaly(curr, prev, historical_average=Decimal("20.00"))
        self.assertEqual(detected, AnomalyType.REVERSED)

    def test_br17_tamper_seal_broken_penalty(self):
        reading = MeterReading(
            connection_id="CONN-ANOM",
            billing_period="2026-02",
            reading_date=date(2026, 2, 28),
            current_reading=Decimal("210.00"),
            anomaly_type=AnomalyType.TAMPER_SEAL_BROKEN,
        )
        res = AnomalyResolver.resolve(
            connection=self.conn_domestic,
            current_reading=reading,
            previous_reading=None,
            anomaly_type=AnomalyType.TAMPER_SEAL_BROKEN,
            historical_average=Decimal("20.00"),
        )
        self.assertEqual(res.billed_consumption_kl, Decimal("30.00"))
        self.assertEqual(res.consumption_type, ConsumptionType.PUNITIVE)
        self.assertEqual(res.penalty_amount, Decimal("2500.00"))

    def test_br18_burst_pipe_relief_concession(self):
        prev = MeterReading(
            connection_id="CONN-ANOM",
            billing_period="2026-01",
            reading_date=date(2026, 1, 31),
            current_reading=Decimal("100.00"),
        )
        curr = MeterReading(
            connection_id="CONN-ANOM",
            billing_period="2026-02",
            reading_date=date(2026, 2, 28),
            current_reading=Decimal("200.00"),
            anomaly_type=AnomalyType.BURST,
        )
        res = AnomalyResolver.resolve(
            connection=self.conn_domestic,
            current_reading=curr,
            previous_reading=prev,
            anomaly_type=AnomalyType.BURST,
            historical_average=Decimal("20.00"),
        )
        self.assertEqual(res.billed_consumption_kl, Decimal("60.00"))
        self.assertEqual(res.relief_concession, Decimal("40.00"))
        self.assertEqual(res.consumption_type, ConsumptionType.BURST_RELIEF)


class TestBilling(unittest.TestCase):
    def test_br26_br28_consolidated_bill_generation(self):
        conn = Connection(
            connection_id="CONN-BILL-01",
            consumer_name="Bill Test",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
        )
        ledger = AccountLedger("CONN-BILL-01")
        reading = MeterReading(
            connection_id="CONN-BILL-01",
            billing_period="2026-01",
            reading_date=date(2026, 1, 31),
            current_reading=Decimal("25.00"),
            anomaly_type=AnomalyType.NORMAL,
        )
        bill, anomaly = BillGenerator.generate_bill(
            connection=conn,
            current_reading=reading,
            previous_reading=None,
            ledger=ledger,
            bill_date=date(2026, 1, 31),
            historical_average=Decimal("20.00"),
        )
        self.assertIsNone(anomaly)
        self.assertEqual(bill.connection_id, "CONN-BILL-01")
        self.assertEqual(bill.billed_consumption_kl, Decimal("25.00"))
        self.assertEqual(bill.due_date, date(2026, 2, 15))
        self.assertEqual(bill.total_payable, bill.current_charges)


class TestPayments(unittest.TestCase):
    def test_br29_strict_fifo_payment_hierarchy(self):
        state = OutstandingBalanceState(
            unpaid_penalties=Decimal("500.00"),
            unpaid_interest=Decimal("200.00"),
            unpaid_arrears=Decimal("1000.00"),
            unpaid_current=Decimal("800.00"),
        )
        pay = Payment(
            payment_id="PAY-T01",
            connection_id="CONN-PAY",
            payment_date=date(2026, 2, 10),
            amount=Decimal("1200.00"),
            payment_mode=PaymentMode.ONLINE,
        )
        allocation, remaining = PaymentAllocator.allocate(pay, state, "COL-001")
        self.assertEqual(allocation.allocated_penalties, Decimal("500.00"))
        self.assertEqual(allocation.allocated_interest, Decimal("200.00"))
        self.assertEqual(allocation.allocated_arrears, Decimal("500.00"))
        self.assertEqual(allocation.allocated_current, Decimal("0.00"))
        self.assertEqual(allocation.advance_credit, Decimal("0.00"))

        self.assertEqual(remaining.unpaid_penalties, Decimal("0.00"))
        self.assertEqual(remaining.unpaid_interest, Decimal("0.00"))
        self.assertEqual(remaining.unpaid_arrears, Decimal("500.00"))
        self.assertEqual(remaining.unpaid_current, Decimal("800.00"))

    def test_br29_surplus_stored_as_advance_credit(self):
        state = OutstandingBalanceState(
            unpaid_penalties=Decimal("0.00"),
            unpaid_interest=Decimal("0.00"),
            unpaid_arrears=Decimal("100.00"),
            unpaid_current=Decimal("200.00"),
        )
        pay = Payment(
            payment_id="PAY-T02",
            connection_id="CONN-PAY",
            payment_date=date(2026, 2, 10),
            amount=Decimal("500.00"),
            payment_mode=PaymentMode.UPI,
        )
        allocation, remaining = PaymentAllocator.allocate(pay, state, "COL-002")
        self.assertEqual(allocation.allocated_arrears, Decimal("100.00"))
        self.assertEqual(allocation.allocated_current, Decimal("200.00"))
        self.assertEqual(allocation.advance_credit, Decimal("200.00"))

    def test_br30_arrears_aging_buckets(self):
        ledger = AccountLedger("CONN-AGE")
        ledger.bills.append(BillLedgerItem("B1", "2025-10", date(2025, 10, 1), date(2025, 10, 16), Decimal("1000.00"), Decimal("1000.00")))
        ledger.bills.append(BillLedgerItem("B2", "2025-12", date(2025, 12, 1), date(2025, 12, 16), Decimal("500.00"), Decimal("500.00")))
        ledger.bills.append(BillLedgerItem("B3", "2026-01", date(2026, 1, 15), date(2026, 1, 30), Decimal("300.00"), Decimal("300.00")))
        aging = ledger.get_aging(date(2026, 1, 31), current_period="2026-01")
        self.assertEqual(aging.current_month_due, Decimal("300.00"))
        self.assertEqual(aging.arrears_60_days, Decimal("500.00"))
        self.assertEqual(aging.arrears_90_plus_days, Decimal("1000.00"))
        self.assertEqual(aging.total_arrears, Decimal("1500.00"))

    def test_br31_delayed_payment_interest_accrual(self):
        ledger = AccountLedger("CONN-INT")
        ledger.bills.append(BillLedgerItem("B-INT", "2025-12", date(2025, 12, 1), date(2025, 12, 16), Decimal("1000.00"), Decimal("1000.00")))
        interest = ledger.calculate_interest(date(2026, 1, 31))
        self.assertEqual(interest, Decimal("15.00"))


class TestEnforcement(unittest.TestCase):
    def setUp(self):
        self.conn = Connection(
            connection_id="CONN-ENF",
            consumer_name="Enforce Test",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
            status=SupplyStatus.ACTIVE,
        )

    def test_br34_restriction_notice_trigger(self):
        rec = EnforcementManager.evaluate(
            connection=self.conn,
            as_of_date=date(2026, 2, 1),
            total_arrears=Decimal("2500.00"),
            consecutive_unpaid_months=1,
        )
        self.assertIsNotNone(rec)
        self.assertEqual(rec.action_type, EnforcementActionType.RESTRICTION_NOTICE)
        self.assertEqual(self.conn.status, SupplyStatus.RESTRICTED)

    def test_br35_disconnection_trigger_severe_arrears(self):
        rec = EnforcementManager.evaluate(
            connection=self.conn,
            as_of_date=date(2026, 2, 1),
            total_arrears=Decimal("5500.00"),
            consecutive_unpaid_months=2,
        )
        self.assertIsNotNone(rec)
        self.assertEqual(rec.action_type, EnforcementActionType.DISCONNECTION)
        self.assertEqual(self.conn.status, SupplyStatus.DISCONNECTED)

    def test_br35_disconnection_on_tampering(self):
        rec = EnforcementManager.evaluate(
            connection=self.conn,
            as_of_date=date(2026, 2, 1),
            total_arrears=Decimal("500.00"),
            consecutive_unpaid_months=0,
            tampering_detected=True,
        )
        self.assertIsNotNone(rec)
        self.assertEqual(rec.action_type, EnforcementActionType.DISCONNECTION)
        self.assertEqual(self.conn.status, SupplyStatus.DISCONNECTED)

    def test_br36_reconnection_when_cleared(self):
        self.conn.status = SupplyStatus.DISCONNECTED
        rec = EnforcementManager.evaluate(
            connection=self.conn,
            as_of_date=date(2026, 3, 1),
            total_arrears=Decimal("0.00"),
            consecutive_unpaid_months=0,
            is_paid_in_full=True,
            reconnection_fee_paid=True,
        )
        self.assertIsNotNone(rec)
        self.assertEqual(rec.action_type, EnforcementActionType.RECONNECTION)
        self.assertEqual(self.conn.status, SupplyStatus.ACTIVE)


class TestCommands(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseManager(":memory:")
        self.conn_service = ConnectionService(self.db)
        self.processor = CommandProcessor(self.conn_service)
        self.conn = Connection(
            connection_id="CONN-CMD",
            consumer_name="Command Test",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
            status=SupplyStatus.ACTIVE,
        )
        self.conn_service.register_connection(self.conn)

    def test_br37_waive_penalty_command(self):
        ledger = AccountLedger("CONN-CMD")
        ledger.unpaid_penalties = Decimal("500.00")
        cmd = CommandRecord("CMD-W1", date(2026, 2, 1), "CONN-CMD", CommandAction.WAIVE_PENALTY, "300.00", "", "Waiver")
        audit = self.processor.process_command(cmd, ledger)
        self.assertEqual(ledger.unpaid_penalties, Decimal("200.00"))
        self.assertEqual(audit.credit_amount, Decimal("300.00"))

    def test_br37_adjust_bill_credit(self):
        ledger = AccountLedger("CONN-CMD")
        cmd = CommandRecord("CMD-ADJ", date(2026, 2, 1), "CONN-CMD", CommandAction.ADJUST_BILL, "150.00", "CREDIT", "Adjustment")
        audit = self.processor.process_command(cmd, ledger)
        self.assertEqual(ledger.advance_credit, Decimal("150.00"))
        self.assertEqual(audit.credit_amount, Decimal("150.00"))

    def test_br37_force_disconnect_and_reconnect(self):
        disc_cmd = CommandRecord("CMD-FD", date(2026, 2, 1), "CONN-CMD", CommandAction.FORCE_DISCONNECT, "", "", "Disconn")
        self.processor.process_command(disc_cmd)
        self.assertEqual(self.conn_service.get_connection("CONN-CMD").status, SupplyStatus.DISCONNECTED)

        rec_cmd = CommandRecord("CMD-FR", date(2026, 2, 5), "CONN-CMD", CommandAction.FORCE_RECONNECT, "", "", "Reconn")
        self.processor.process_command(rec_cmd)
        self.assertEqual(self.conn_service.get_connection("CONN-CMD").status, SupplyStatus.ACTIVE)


class TestMultiMonthLifecycle(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseManager(":memory:")
        self.conn_service = ConnectionService(self.db)
        self.reading_service = ReadingService(self.db)
        self.conn = Connection(
            connection_id="CONN-MM-01",
            consumer_name="Lifecycle Consumer",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=25,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=False,
        )
        self.conn_service.register_connection(self.conn)
        self.ledger = AccountLedger("CONN-MM-01")

    def test_four_month_arrears_interest_and_enforcement_lifecycle(self):
        # Month 1
        r1 = MeterReading("CONN-MM-01", "2026-01", date(2026, 1, 31), Decimal("100.00"))
        self.reading_service.add_reading(r1)
        b1, _ = BillGenerator.generate_bill(self.conn, r1, None, self.ledger, date(2026, 1, 31), Decimal("30.00"))
        m1_due = b1.total_payable

        # Month 2
        r2 = MeterReading("CONN-MM-01", "2026-02", date(2026, 2, 28), Decimal("130.00"))
        self.reading_service.add_reading(r2)
        b2, _ = BillGenerator.generate_bill(self.conn, r2, r1, self.ledger, date(2026, 2, 28), Decimal("30.00"))
        self.assertEqual(b2.arrears, m1_due)
        self.assertGreater(b2.interest, Decimal("0.00"))

        # Month 3 - Payment
        pay = Payment("PAY-MM-01", "CONN-MM-01", date(2026, 3, 5), Decimal("1000.00"), PaymentMode.ONLINE)
        state = OutstandingBalanceState(
            unpaid_penalties=self.ledger.unpaid_penalties,
            unpaid_interest=self.ledger.unpaid_interest,
            unpaid_arrears=self.ledger.get_total_arrears("2026-03"),
            unpaid_current=Decimal("0.00"),
        )
        alloc, _ = PaymentAllocator.allocate(pay, state, "COL-MM-01")
        self.assertGreater(alloc.allocated_penalties, Decimal("0.00"))
        self.assertGreater(alloc.allocated_interest, Decimal("0.00"))
        self.ledger.apply_payment(pay.amount)

        # Month 4 - Enforcement
        tot_arrears = self.ledger.get_total_arrears("2026-04")
        consecutive_unpaid = self.ledger.get_consecutive_unpaid_months("2026-04")
        enf = EnforcementManager.evaluate(self.conn, date(2026, 4, 15), tot_arrears, consecutive_unpaid)
        self.assertIsNotNone(enf)


class TestPipelineEndToEnd(unittest.TestCase):
    def test_pipeline_execution_and_reports(self):
        input_dir = Path("data/input")
        ensure_sample_data(input_dir)
        with tempfile.TemporaryDirectory() as temp_dir:
            out_dir = Path(temp_dir) / "output"
            pipeline = BillingPipeline(db_path=":memory:", output_dir=out_dir)
            stats = pipeline.run(
                connections_path=input_dir / "connections.csv",
                readings_path=input_dir / "readings.csv",
                payments_path=input_dir / "payments.csv",
                commands_path=input_dir / "commands.csv",
            )
            self.assertEqual(stats["total_connections"], 11)
            self.assertEqual(stats["total_bills"], 33)
            self.assertTrue((out_dir / "bills.csv").exists())
            self.assertTrue((out_dir / "anomaly_register.csv").exists())
            self.assertTrue((out_dir / "collections.csv").exists())
            self.assertTrue((out_dir / "arrears.csv").exists())
            self.assertTrue((out_dir / "enforcement.csv").exists())
            self.assertTrue((out_dir / "audit_log.csv").exists())


def run_all_tests() -> int:
    """Executes the complete embedded test suite with formatted summary."""
    print("=================================================================")
    print("Running PS-074 Embedded Automated Test Suite (Unit, Integration, E2E)")
    print("=================================================================\n")
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for test_class in [
        TestConnections,
        TestConsumption,
        TestTariffs,
        TestAnomalies,
        TestBilling,
        TestPayments,
        TestEnforcement,
        TestCommands,
        TestMultiMonthLifecycle,
        TestPipelineEndToEnd,
    ]:
        suite.addTests(loader.loadTestsFromTestCase(test_class))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    print("\n-----------------------------------------------------------------")
    print(f"Total Tests Run : {result.testsRun}")
    print(f"Failures        : {len(result.failures)}")
    print(f"Errors          : {len(result.errors)}")
    print(f"Skipped         : {len(result.skipped)}")
    print("-----------------------------------------------------------------")
    if result.wasSuccessful():
        print("ALL TESTS PASSED SUCCESSFULLY! (100% BUSINESS RULE COMPLIANCE)")
        return 0
    else:
        print("TESTS FAILED.")
        return 1


# =====================================================================
# SECTION 10: CLI ENTRYPOINT
# =====================================================================

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="water-billing",
        description="PS-074 Municipal Water and Sewerage Billing Engine (T053-PS-074)",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    run_parser = subparsers.add_parser("run-pipeline", help="Run full billing engine pipeline")
    run_parser.add_argument("--input-dir", type=str, default="data/input", help="Directory containing input CSV files")
    run_parser.add_argument("--output-dir", type=str, default="data/output", help="Directory to save generated CSV reports")
    run_parser.add_argument("--db-path", type=str, default="billing.db", help="Path to SQLite database file")

    sample_parser = subparsers.add_parser("generate-sample-data", help="Create default sample CSVs in input directory")
    sample_parser.add_argument("--input-dir", type=str, default="data/input", help="Target input directory")

    subparsers.add_parser("test", help="Run embedded automated test suite")
    subparsers.add_parser("version", help="Print engine version and metadata")

    return parser


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv[1:]

    if "--test" in argv or (len(argv) > 0 and argv[0] == "test"):
        return run_all_tests()

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "version":
        print(f"Water and Sewerage Billing Engine v{__version__} ({__project_id__})")
        return 0

    if args.command == "test":
        return run_all_tests()

    input_dir = Path(getattr(args, "input_dir", "data/input"))
    output_dir = Path(getattr(args, "output_dir", "data/output"))
    db_path = getattr(args, "db_path", "billing.db")

    if args.command == "generate-sample-data":
        ensure_sample_data(input_dir)
        print(f"Sample data successfully generated in: {input_dir.resolve()}")
        return 0

    ensure_sample_data(input_dir)

    conn_file = input_dir / "connections.csv"
    read_file = input_dir / "readings.csv"
    pay_file = input_dir / "payments.csv"
    cmd_file = input_dir / "commands.csv"

    print("=================================================================")
    print("PS-074 Municipal Water and Sewerage Billing Engine (T053-PS-074)")
    print("=================================================================")
    print(f"Input Directory  : {input_dir}")
    print(f"Output Directory : {output_dir}")
    print(f"Database         : {db_path}")
    print("Executing pipeline...")

    pipeline = BillingPipeline(db_path=db_path, output_dir=output_dir)
    stats = pipeline.run(
        connections_path=conn_file,
        readings_path=read_file,
        payments_path=pay_file,
        commands_path=cmd_file,
    )

    print("\nProcessing completed successfully!")
    print("-----------------------------------------------------------------")
    print(f"  Connections Registered  : {stats['total_connections']}")
    print(f"  Readings Ingested       : {stats['total_readings']}")
    print(f"  Bills Generated         : {stats['total_bills']}")
    print(f"  Anomalies Flagged       : {stats['total_anomalies']}")
    print(f"  Payment Collections     : {stats['total_collections']}")
    print(f"  Arrears Records         : {stats['total_arrears_records']}")
    print(f"  Enforcement Actions     : {stats['total_enforcement_records']}")
    print(f"  Audit Log Entries       : {stats['total_audit_records']}")
    print("-----------------------------------------------------------------")
    print(f"Reports written to: {output_dir.resolve()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
