"""Bill generation engine [BR-26..BR-28]."""

from datetime import date, timedelta
from decimal import Decimal
from typing import List, Optional, Tuple

from ..domain.enums import AnomalyType, ConsumptionType
from ..domain.models import (
    AnomalyRecord,
    Bill,
    Connection,
    MeterReading,
    quantize_money,
    quantize_volume,
)
from ..anomalies.detector import AnomalyDetector
from ..anomalies.resolver import AnomalyResolver, AnomalyResolutionResult
from ..tariffs.calculator import TariffCalculator
from ..accounts.ledger import AccountLedger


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

        # 1. Detect Anomaly
        detected_anomaly = AnomalyDetector.detect_anomaly(
            current_reading=current_reading,
            previous_reading=previous_reading,
            historical_average=historical_average,
        )

        # 2. Resolve Anomaly & Billed Consumption
        resolution: AnomalyResolutionResult = AnomalyResolver.resolve(
            connection=connection,
            current_reading=current_reading,
            previous_reading=previous_reading,
            anomaly_type=detected_anomaly,
            historical_average=historical_average,
            estimated_readings_span=estimated_readings_span,
        )

        # 3. Calculate Tariff Components
        tariff = TariffCalculator.calculate(
            connection=connection,
            consumption_kl=resolution.billed_consumption_kl,
            anomaly_penalties=resolution.penalty_amount,
            other_adjustments=extra_adjustment_credit,
        )

        # 4. Arrears & Interest from Ledger [BR-30, BR-31]
        interest = ledger.calculate_interest(bill_date)
        arrears = ledger.get_total_arrears(period)

        # 5. Due date: exactly 15 calendar days from bill_date [BR-27]
        due_date = bill_date + timedelta(days=15)

        # 6. Advance payment offset [BR-32]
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

        # Record in ledger
        ledger.record_bill(bill)

        return bill, resolution.anomaly_record

