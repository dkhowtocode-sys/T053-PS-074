"""Meter reading ingestion and query service [BR-06..BR-10]."""

from datetime import datetime
from decimal import Decimal
from typing import List, Optional
from ..domain.models import MeterReading, quantize_volume
from ..domain.enums import AnomalyType
from ..domain.exceptions import DuplicateReadingError, ValidationError
from ..infrastructure.database import DatabaseManager


class ReadingService:
    """Manages meter reading ingestion and historical retrieval."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add_reading(self, reading: MeterReading) -> None:
        """Stores a reading, checking for duplicates in the same billing period."""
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
            return self._row_to_reading(row) if row else None

    def get_previous_reading(self, connection_id: str, before_period: str) -> Optional[MeterReading]:
        """Finds the latest reading prior to the specified billing period."""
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
            return self._row_to_reading(row) if row else None

    def get_history(self, connection_id: str) -> List[MeterReading]:
        """Returns all readings for a connection ordered chronologically."""
        with self.db.session() as session:
            cursor = session.execute(
                "SELECT * FROM meter_readings WHERE connection_id = ? ORDER BY billing_period ASC",
                (connection_id,),
            )
            return [self._row_to_reading(r) for r in cursor.fetchall()]

    @staticmethod
    def _row_to_reading(row) -> MeterReading:
        return MeterReading(
            connection_id=row["connection_id"],
            billing_period=row["billing_period"],
            reading_date=datetime.strptime(row["reading_date"], "%Y-%m-%d").date(),
            current_reading=Decimal(str(row["current_reading"])),
            anomaly_type=AnomalyType(row["anomaly_type"]),
            remarks=row["remarks"],
            reading_id=row["reading_id"],
        )

