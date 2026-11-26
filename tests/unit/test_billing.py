"""Unit tests for Consolidated Bill Generator [BR-26..BR-28]."""

import unittest
from datetime import date
from decimal import Decimal

from water_billing.domain.enums import AnomalyType, ConsumerCategory, ConsumptionType
from water_billing.domain.models import Connection, MeterReading
from water_billing.accounts.ledger import AccountLedger
from water_billing.billing.generator import BillGenerator


class TestBillGenerator(unittest.TestCase):
    def setUp(self):
        self.conn = Connection(
            connection_id="CONN-BILL-01",
            consumer_name="Bill Test",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
        )
        self.ledger = AccountLedger("CONN-BILL-01")

    def test_br26_br28_consolidated_bill_generation(self):
        """BR-26..BR-28: Itemized monthly bill with decimal precision and 15-day due date."""
        reading = MeterReading(
            connection_id="CONN-BILL-01",
            billing_period="2026-01",
            reading_date=date(2026, 1, 31),
            current_reading=Decimal("25.00"),
            anomaly_type=AnomalyType.NORMAL,
        )
        bill, anomaly = BillGenerator.generate_bill(
            connection=self.conn,
            current_reading=reading,
            previous_reading=None,
            ledger=self.ledger,
            bill_date=date(2026, 1, 31),
            historical_average=Decimal("20.00"),
        )

        self.assertIsNone(anomaly)
        self.assertEqual(bill.connection_id, "CONN-BILL-01")
        self.assertEqual(bill.billing_period, "2026-01")
        self.assertEqual(bill.consumption_type, ConsumptionType.ACTUAL)
        self.assertEqual(bill.billed_consumption_kl, Decimal("25.00"))
        # Due date is 15 calendar days from 2026-01-31 -> 2026-02-15
        self.assertEqual(bill.due_date, date(2026, 2, 15))
        # Total payable equals current charges (no prior arrears)
        self.assertEqual(bill.total_payable, bill.current_charges)
        self.assertGreater(bill.total_payable, Decimal("0.00"))


if __name__ == "__main__":
    unittest.main()

