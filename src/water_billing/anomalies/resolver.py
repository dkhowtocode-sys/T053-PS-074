"""Meter anomaly resolution and reconciliation engine [BR-13..BR-18]."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import List, Optional, Tuple

from ..domain.enums import AnomalyType, ConsumerCategory, ConsumptionType
from ..domain.models import (
    AnomalyRecord,
    Connection,
    MeterReading,
    quantize_money,
    quantize_volume,
)
from ..consumption.calculator import ConsumptionCalculator


@dataclass
class AnomalyResolutionResult:
    """Result of anomaly processing for the current billing cycle."""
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
        """
        Processes anomaly treatment and calculates billed consumption and penalties.
        """
        prev_val = previous_reading.current_reading if previous_reading else Decimal("0.00")
        curr_val = current_reading.current_reading
        period = current_reading.billing_period

        # 1. NORMAL READING
        if anomaly_type == AnomalyType.NORMAL:
            # Check if this normal reading reconciles a prior estimated period [BR-14]
            reconciliation_adj = Decimal("0.00")
            cons_type = ConsumptionType.ACTUAL

            if estimated_readings_span and len(estimated_readings_span) > 0:
                # Historical Reconciliation [BR-14]
                # estimated_readings_span contains tuples of (period, billed_estimated_kl)
                total_estimated_billed = sum(item[1] for item in estimated_readings_span)
                # True consumption across the span: current reading - reading before estimates started
                span_true_consumption = max(Decimal("0.00"), curr_val - prev_val)
                # Deficit / Surplus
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

        # 2. DOOR_LOCKED [BR-13]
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

        # 3. STUCK METER [BR-15]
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

        # 4. REVERSED METER [BR-16]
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

        # 5. TAMPER_SEAL_BROKEN [BR-17]
        if anomaly_type == AnomalyType.TAMPER_SEAL_BROKEN:
            benchmark = ConsumptionCalculator.get_category_benchmark(connection)
            base_ref = max(historical_average, benchmark)
            punitive_consumption = quantize_volume(base_ref * Decimal("1.50"))

            # Statutory fines per category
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

        # 6. PIPE BURST RELIEF CONCESSION [BR-18]
        if anomaly_type == AnomalyType.BURST:
            raw_consumption = max(Decimal("0.00"), curr_val - prev_val)
            excess = max(Decimal("0.00"), raw_consumption - historical_average)
            # 50% of excess waived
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

        # 7. METER_REPLACED [BR-09]
        if anomaly_type == AnomalyType.METER_REPLACED:
            # When meter is replaced, current reading represents the combined consumption or reading
            # computed via replacement parameters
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

        # Fallback
        return AnomalyResolutionResult(
            billed_consumption_kl=ConsumptionCalculator.compute_normal(curr_val, prev_val),
            consumption_type=ConsumptionType.ACTUAL,
            penalty_amount=Decimal("0.00"),
            relief_concession=Decimal("0.00"),
            reconciliation_adjustment=Decimal("0.00"),
            anomaly_record=None,
        )

