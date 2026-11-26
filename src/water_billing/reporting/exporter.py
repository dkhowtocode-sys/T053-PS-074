"""Reporting and CSV export coordinator."""

from pathlib import Path
from typing import List

from ..domain.models import (
    AnomalyRecord,
    ArrearsAgingRecord,
    AuditEntry,
    Bill,
    EnforcementRecord,
    PaymentAllocation,
)
from ..infrastructure.csv_io import CsvIO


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
        """Writes all 6 statutory reports to output directory."""
        CsvIO.write_bills(bills, self.output_dir / "bills.csv")
        CsvIO.write_anomaly_register(anomalies, self.output_dir / "anomaly_register.csv")
        CsvIO.write_collections(collections, self.output_dir / "collections.csv")
        CsvIO.write_arrears(arrears, self.output_dir / "arrears.csv")
        CsvIO.write_enforcement(enforcement, self.output_dir / "enforcement.csv")
        CsvIO.write_audit_log(audit_log, self.output_dir / "audit_log.csv")

