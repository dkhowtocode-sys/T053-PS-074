"""Unit tests for Meter Anomaly Engine [BR-13..BR-18]."""

import unittest
from datetime import date
from decimal import Decimal

from water_billing.domain.enums import AnomalyType, ConsumerCategory, ConsumptionType
from water_billing.domain.models import Connection, MeterReading
from water_billing.anomalies.detector import AnomalyDetector
from water_billing.anomalies.resolver import AnomalyResolver


class TestAnomalyEngine(unittest.TestCase):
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
        """BR-13: DOOR_LOCKED estimates on historical average."""
        reading = MeterReading(
            connection_id="CONN-ANOM",
            billing_period="2026-02",
            reading_date=date(2026, 2, 28),
            current_reading=Decimal("100.00"),
            anomaly_type=AnomalyType.DOOR_LOCKED,
            remarks="Premises locked padlocked",
        )
        hist_avg = Decimal("24.00")
        res = AnomalyResolver.resolve(
            connection=self.conn_domestic,
            current_reading=reading,
            previous_reading=None,
            anomaly_type=AnomalyType.DOOR_LOCKED,
            historical_average=hist_avg,
        )
        self.assertEqual(res.billed_consumption_kl, Decimal("24.00"))
        self.assertEqual(res.consumption_type, ConsumptionType.ESTIMATED)
        self.assertIsNotNone(res.anomaly_record)
        self.assertEqual(res.anomaly_record.status, "OPEN")

    def test_br14_historical_reconciliation(self):
        """BR-14: Reconciliation when actual reading resumes after estimated periods."""
        # Suppose previous month was estimated at 20 kL (reading was 100, now 135 actual)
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
        # Span: period 2026-02 was estimated at 20 kL
        span = [("2026-02", Decimal("20.00"))]
        # True total span consumption = 135 - 100 = 35 kL. Billed estimated was 20 kL.
        # Deficit = 35 - 20 = 15 kL to be billed now.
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
        """BR-15: STUCK meter triggers inspection and estimates consumption."""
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
        """BR-16: Current < Previous triggers REVERSED anomaly."""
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
            current_reading=Decimal("180.00"),  # Dial went backward
        )
        detected = AnomalyDetector.detect_anomaly(curr, prev, historical_average=Decimal("20.00"))
        self.assertEqual(detected, AnomalyType.REVERSED)

    def test_br17_tamper_seal_broken_penalty(self):
        """BR-17: Tamper seal violation applies punitive consumption and statutory penalty."""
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
        # Punitive consumption: 1.5 * 20 = 30.00 kL
        self.assertEqual(res.billed_consumption_kl, Decimal("30.00"))
        self.assertEqual(res.consumption_type, ConsumptionType.PUNITIVE)
        # Domestic statutory penalty: ₹2,500.00
        self.assertEqual(res.penalty_amount, Decimal("2500.00"))

    def test_br18_burst_pipe_relief_concession(self):
        """BR-18: Burst pipe grants 50% concession on excess volume."""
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
            current_reading=Decimal("200.00"),  # 100 kL raw consumption
            anomaly_type=AnomalyType.BURST,
        )
        hist_avg = Decimal("20.00")
        # Raw = 100 kL. Excess = 80 kL.
        # Waived = 50% of 80 = 40 kL. Billed = 100 - 40 = 60 kL.
        res = AnomalyResolver.resolve(
            connection=self.conn_domestic,
            current_reading=curr,
            previous_reading=prev,
            anomaly_type=AnomalyType.BURST,
            historical_average=hist_avg,
        )
        self.assertEqual(res.billed_consumption_kl, Decimal("60.00"))
        self.assertEqual(res.relief_concession, Decimal("40.00"))
        self.assertEqual(res.consumption_type, ConsumptionType.BURST_RELIEF)


if __name__ == "__main__":
    unittest.main()

