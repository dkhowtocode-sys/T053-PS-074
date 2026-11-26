"""CSV file reader and writer adapters with validation."""

import csv
from datetime import datetime, date
from decimal import Decimal
from pathlib import Path
from typing import List, Dict, Any, Optional

from ..domain.enums import (
    ConsumerCategory,
    AnomalyType,
    SupplyStatus,
    PaymentMode,
    CommandAction,
    ConsumptionType,
    EnforcementActionType,
)
from ..domain.models import (
    Connection,
    MeterReading,
    Bill,
    AnomalyRecord,
    Payment,
    PaymentAllocation,
    ArrearsAgingRecord,
    EnforcementRecord,
    AuditEntry,
    CommandRecord,
    quantize_money,
    quantize_volume,
)
from ..domain.exceptions import ValidationError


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
    """Handles all structured CSV reading and report generation."""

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

    # --- Writers for the 6 output files ---

    @staticmethod
    def write_bills(bills: List[Bill], file_path: str | Path) -> None:
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "bill_id",
            "connection_id",
            "billing_period",
            "bill_date",
            "due_date",
            "previous_reading",
            "current_reading",
            "billed_consumption_kl",
            "consumption_type",
            "water_charge",
            "sewerage_charge",
            "meter_rent",
            "cess",
            "penalties_surcharges",
            "adjustments_rebates",
            "current_charges",
            "arrears",
            "interest",
            "advance_payment",
            "total_payable",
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
            "anomaly_id",
            "connection_id",
            "billing_period",
            "detected_date",
            "anomaly_type",
            "raw_reading",
            "estimated_consumption_kl",
            "resolution_action",
            "status",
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
            "collection_id",
            "payment_id",
            "connection_id",
            "payment_date",
            "amount",
            "allocated_penalties",
            "allocated_interest",
            "allocated_arrears",
            "allocated_current",
            "advance_credit",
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
            "connection_id",
            "as_of_date",
            "current_month_due",
            "arrears_30_days",
            "arrears_60_days",
            "arrears_90_plus_days",
            "total_arrears",
            "interest_accrued",
            "net_balance",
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
            "enforcement_id",
            "connection_id",
            "action_date",
            "action_type",
            "trigger_reason",
            "arrears_amount",
            "enforcement_status",
            "remarks",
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
            "log_id",
            "timestamp",
            "connection_id",
            "event_type",
            "authorized_by",
            "description",
            "debit_amount",
            "credit_amount",
            "balance_after",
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

