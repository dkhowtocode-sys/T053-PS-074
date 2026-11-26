"""Unit tests for Consumption Engine [BR-06..BR-12]."""

import unittest
from datetime import date
from decimal import Decimal

from water_billing.domain.enums import AnomalyType, ConsumerCategory
from water_billing.domain.models import Connection, MeterReading
from water_billing.consumption.calculator import ConsumptionCalculator


class TestConsumptionEngine(unittest.TestCase):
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
        """BR-07: Normal consumption calculation."""
        curr = Decimal("145.50")
        prev = Decimal("120.00")
        consumption = ConsumptionCalculator.compute_normal(curr, prev)
        self.assertEqual(consumption, Decimal("25.50"))

    def test_br08_meter_dial_rollover(self):
        """BR-08: Meter rollover at 100,000 kL dial capacity."""
        prev = Decimal("99980.00")
        curr = Decimal("15.00")
        consumption = ConsumptionCalculator.compute_rollover(curr, prev, max_dial=Decimal("100000.00"))
        # (100000 - 99980) + 15 = 20 + 15 = 35 kL
        self.assertEqual(consumption, Decimal("35.00"))

    def test_br09_meter_replaced_consumption(self):
        """BR-09: Consumption across old and new meters."""
        old_prev = Decimal("250.00")
        old_final = Decimal("265.00")   # 15 kL on old meter
        new_initial = Decimal("0.00")
        new_current = Decimal("12.50")  # 12.5 kL on new meter
        consumption = ConsumptionCalculator.compute_replacement(old_prev, old_final, new_initial, new_current)
        self.assertEqual(consumption, Decimal("27.50"))

    def test_br10_fractional_precision(self):
        """BR-10: Exact 2-decimal fractional carry-forward."""
        curr = Decimal("150.37")
        prev = Decimal("120.12")
        consumption = ConsumptionCalculator.compute_normal(curr, prev)
        self.assertEqual(consumption, Decimal("30.25"))

    def test_br11_historical_average_calculation(self):
        """BR-11: 3-month moving average of normal readings."""
        history = [
            MeterReading(connection_id="CONN-T01", billing_period="2025-10", reading_date=date(2025, 10, 31), current_reading=Decimal("100.00")),
            MeterReading(connection_id="CONN-T01", billing_period="2025-11", reading_date=date(2025, 11, 30), current_reading=Decimal("120.00")), # 20
            MeterReading(connection_id="CONN-T01", billing_period="2025-12", reading_date=date(2025, 12, 31), current_reading=Decimal("150.00")), # 30
            MeterReading(connection_id="CONN-T01", billing_period="2026-01", reading_date=date(2026, 1, 31), current_reading=Decimal("190.00")),  # 40
        ]
        # Average of last 3 periods: (20 + 30 + 40) / 3 = 30.00
        avg = ConsumptionCalculator.compute_historical_average(history, self.conn_domestic)
        self.assertEqual(avg, Decimal("30.00"))

    def test_br11_fallback_to_category_benchmark_when_no_history(self):
        """BR-11: Fallback benchmark when no readings exist."""
        avg = ConsumptionCalculator.compute_historical_average([], self.conn_domestic)
        self.assertEqual(avg, Decimal("15.00"))


if __name__ == "__main__":
    unittest.main()

