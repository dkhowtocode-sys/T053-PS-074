"""Integration tests for Multi-Month State Management & Arrears Lifecycle."""

import unittest
from datetime import date
from decimal import Decimal

from water_billing.domain.enums import AnomalyType, ConsumerCategory, EnforcementActionType, PaymentMode, SupplyStatus
from water_billing.domain.models import Connection, MeterReading, Payment
from water_billing.connections.service import ConnectionService
from water_billing.readings.service import ReadingService
from water_billing.accounts.ledger import AccountLedger
from water_billing.billing.generator import BillGenerator
from water_billing.payments.allocator import PaymentAllocator, OutstandingBalanceState
from water_billing.enforcement.manager import EnforcementManager
from water_billing.infrastructure.database import DatabaseManager


class TestMultiMonthStateIntegration(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseManager(":memory:")
        self.conn_service = ConnectionService(self.db)
        self.reading_service = ReadingService(self.db)

        self.conn = Connection(
            connection_id="CONN-MM-01",
            consumer_name="Lifecycle Consumer",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=25,  # Min charge 350.00
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=False,  # 25% penalty on water charge
        )
        self.conn_service.register_connection(self.conn)
        self.ledger = AccountLedger("CONN-MM-01")

    def test_four_month_arrears_interest_and_enforcement_lifecycle(self):
        """Validates multi-month state progression: bill -> unpaid arrears -> interest -> restriction."""
        # --- MONTH 1 (2026-01) ---
        r1 = MeterReading(
            connection_id="CONN-MM-01",
            billing_period="2026-01",
            reading_date=date(2026, 1, 31),
            current_reading=Decimal("100.00"),
        )
        self.reading_service.add_reading(r1)

        b1, _ = BillGenerator.generate_bill(
            connection=self.conn,
            current_reading=r1,
            previous_reading=None,
            ledger=self.ledger,
            bill_date=date(2026, 1, 31),
            historical_average=Decimal("30.00"),
        )
        self.assertGreater(b1.total_payable, Decimal("0.00"))
        m1_due = b1.total_payable

        # Consumer DOES NOT pay Month 1

        # --- MONTH 2 (2026-02) ---
        r2 = MeterReading(
            connection_id="CONN-MM-01",
            billing_period="2026-02",
            reading_date=date(2026, 2, 28),
            current_reading=Decimal("130.00"),  # 30 kL consumption
        )
        self.reading_service.add_reading(r2)

        # Bill 2 generation as of 2026-02-28 (> 2026-01 bill due date of 2026-02-15)
        # Interest should accrue on Month 1 balance: 1.5% of m1_due
        b2, _ = BillGenerator.generate_bill(
            connection=self.conn,
            current_reading=r2,
            previous_reading=r1,
            ledger=self.ledger,
            bill_date=date(2026, 2, 28),
            historical_average=Decimal("30.00"),
        )
        self.assertEqual(b2.arrears, m1_due)
        self.assertGreater(b2.interest, Decimal("0.00"))

        # --- MONTH 3 (2026-03) ---
        # Payment made on 2026-03-05 to cover penalties and interest
        pay = Payment(
            payment_id="PAY-MM-01",
            connection_id="CONN-MM-01",
            payment_date=date(2026, 3, 5),
            amount=Decimal("1000.00"),
            payment_mode=PaymentMode.ONLINE,
        )
        state = OutstandingBalanceState(
            unpaid_penalties=self.ledger.unpaid_penalties,
            unpaid_interest=self.ledger.unpaid_interest,
            unpaid_arrears=self.ledger.get_total_arrears("2026-03"),
            unpaid_current=Decimal("0.00"),
        )
        alloc, _ = PaymentAllocator.allocate(pay, state, "COL-MM-01")
        # Under BR-29: Penalties are cleared first, then interest!
        self.assertGreater(alloc.allocated_penalties, Decimal("0.00"))
        self.assertGreater(alloc.allocated_interest, Decimal("0.00"))
        self.ledger.apply_payment(pay.amount)

        # --- MONTH 4 (2026-04) ---
        # Unpaid streak continues -> Enforcement evaluates RESTRICTION
        tot_arrears = self.ledger.get_total_arrears("2026-04")
        consecutive_unpaid = self.ledger.get_consecutive_unpaid_months("2026-04")
        enf = EnforcementManager.evaluate(
            connection=self.conn,
            as_of_date=date(2026, 4, 15),
            total_arrears=tot_arrears,
            consecutive_unpaid_months=consecutive_unpaid,
        )
        self.assertIsNotNone(enf)
        self.assertIn(enf.action_type, (EnforcementActionType.RESTRICTION_NOTICE, EnforcementActionType.DISCONNECTION))
        self.assertIn(self.conn.status, (SupplyStatus.RESTRICTED, SupplyStatus.DISCONNECTED))


if __name__ == "__main__":
    unittest.main()
