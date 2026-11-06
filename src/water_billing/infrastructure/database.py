"""Database management using embedded SQLite."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Generator, Optional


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
