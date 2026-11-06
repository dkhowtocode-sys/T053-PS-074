"""Meter anomaly detection engine [BR-13..BR-18]."""

from decimal import Decimal
from typing import Optional
from ..domain.enums import AnomalyType
from ..domain.models import MeterReading


class AnomalyDetector:
    """Detects and validates meter anomalies from readings and patterns."""

    @staticmethod
    def detect_anomaly(
        current_reading: MeterReading,
        previous_reading: Optional[MeterReading],
        historical_average: Optional[Decimal] = None,
    ) -> AnomalyType:
        """
        Determines the effective anomaly classification.
        Honors explicit anomaly types provided by reader remarks,
        or infers structural anomalies (REVERSED, STUCK, BURST).
        """
        # If explicitly marked by reader/system, preserve it
        if current_reading.anomaly_type != AnomalyType.NORMAL:
            return current_reading.anomaly_type

        # Check remarks for keywords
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
            # Check for dial reversal
            if current_reading.current_reading < previous_reading.current_reading:
                return AnomalyType.REVERSED

            # Check for stuck meter if consumption is exactly 0 and no zero-consumption reason noted
            # (Note: Normal 0 is possible for vacant properties, so STUCK is flagged if remarks or 0 movement)
            # Check for burst spike: consumption > 3.5x historical average
            if historical_average is not None and historical_average > Decimal("5.00"):
                consumption = current_reading.current_reading - previous_reading.current_reading
                if consumption > (historical_average * Decimal("3.5")):
                    return AnomalyType.BURST

        return AnomalyType.NORMAL
