"""End-to-end processing pipeline orchestrator."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..domain.enums import AnomalyType, SupplyStatus
from ..domain.models import (
    AnomalyRecord,
    ArrearsAgingRecord,
    AuditEntry,
    Bill,
    CommandRecord,
    Connection,
    EnforcementRecord,
    MeterReading,
    Payment,
    PaymentAllocation,
)
from ..domain.exceptions import ValidationError
from ..infrastructure.database import DatabaseManager
from ..infrastructure.csv_io import CsvIO
from ..connections.service import ConnectionService
from ..readings.service import ReadingService
from ..consumption.calculator import ConsumptionCalculator
from ..billing.generator import BillGenerator
from ..payments.allocator import PaymentAllocator, OutstandingBalanceState
from ..accounts.ledger import AccountLedger
from ..enforcement.manager import EnforcementManager
from ..commands.processor import CommandProcessor
from ..reporting.exporter import ReportExporter


class BillingPipeline:
    """Orchestrates ingestion, computation, accounting, and reporting across billing cycles."""

    def __init__(self, db_path: str | Path = ":memory:", output_dir: str | Path = "data/output"):
        self.db = DatabaseManager(db_path)
        self.output_dir = Path(output_dir)
        self.conn_service = ConnectionService(self.db)
        self.reading_service = ReadingService(self.db)
        self.command_processor = CommandProcessor(self.conn_service)
        self.exporter = ReportExporter(self.output_dir)

        # In-memory account ledgers per connection for fast state maintenance
        self.ledgers: Dict[str, AccountLedger] = {}
        # Estimated reading spans: connection_id -> list of (period, estimated_kl)
        self.estimated_spans: Dict[str, List[Tuple[str, Decimal]]] = {}

        # Accumulated outputs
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
        """Executes full pipeline processing from input CSV files."""
        # 1. Ingest Connections
        connections = CsvIO.read_connections(connections_path)
        self.conn_service.register_batch(connections)

        # 2. Ingest Readings
        readings = CsvIO.read_readings(readings_path)
        self.reading_service.add_batch(readings)

        # 3. Ingest Payments and Commands
        payments = CsvIO.read_payments(payments_path)
        commands = CsvIO.read_commands(commands_path)

        # Group readings by period (chronological)
        periods = sorted(list({r.billing_period for r in readings}))
        
        # Sort payments and commands chronologically
        payments_sorted = sorted(payments, key=lambda p: p.payment_date)
        commands_sorted = sorted(commands, key=lambda c: c.command_date)

        # Initial command execution (pre-billing)
        for cmd in commands_sorted:
            ledger = self.get_or_create_ledger(cmd.connection_id)
            audit_entry = self.command_processor.process_command(cmd, ledger)
            self.all_audit_log.append(audit_entry)

        collection_counter = 1

        # Process cycle by cycle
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

                # Fetch past readings for historical average
                history = self.reading_service.get_history(conn_id)
                prior_history = [h for h in history if h.billing_period < period]
                hist_avg = ConsumptionCalculator.compute_historical_average(prior_history, conn)

                # Check if this reading is normal and reconciles an estimated span
                span_to_reconcile = None
                if reading.anomaly_type == AnomalyType.NORMAL and conn_id in self.estimated_spans:
                    span_to_reconcile = self.estimated_spans[conn_id]

                # Generate Bill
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
                    # Track estimated periods
                    if anomaly.anomaly_type in (AnomalyType.DOOR_LOCKED, AnomalyType.STUCK, AnomalyType.REVERSED):
                        if conn_id not in self.estimated_spans:
                            self.estimated_spans[conn_id] = []
                        self.estimated_spans[conn_id].append((period, anomaly.estimated_consumption_kl))
                else:
                    # Clear reconciled span once resolved
                    if span_to_reconcile:
                        self.estimated_spans.pop(conn_id, None)

            # Process payments made in or up to this period's due date
            period_year, period_month = int(period[:4]), int(period[5:7])
            # Next month boundary or date check
            for pay in list(payments_sorted):
                # Apply payment if on or before cycle due date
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

                    # Update ledger
                    ledger.apply_payment(pay.amount)
                    payments_sorted.remove(pay)

            # Evaluate arrears aging and enforcement for all connections as of cycle close
            as_of = cycle_date + timedelta(days=16)
            for c in connections:
                conn_id = c.connection_id
                ledger = self.get_or_create_ledger(conn_id)
                aging = ledger.get_aging(as_of, period)
                self.all_arrears.append(aging)

                # Enforcement check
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

        # 4. Export all 6 reports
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
