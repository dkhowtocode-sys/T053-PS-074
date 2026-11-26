"""Unit tests for Supply Enforcement Engine [BR-33..BR-36]."""

import unittest
from datetime import date
from decimal import Decimal

from water_billing.domain.enums import ConsumerCategory, EnforcementActionType, SupplyStatus
from water_billing.domain.models import Connection
from water_billing.enforcement.manager import EnforcementManager


class TestEnforcementEngine(unittest.TestCase):
    def setUp(self):
        self.conn = Connection(
            connection_id="CONN-ENF",
            consumer_name="Enforce Test",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
            status=SupplyStatus.ACTIVE,
        )

    def test_br34_restriction_notice_trigger(self):
        """BR-34: Restriction notice when arrears >= ₹2,000."""
        rec = EnforcementManager.evaluate(
            connection=self.conn,
            as_of_date=date(2026, 2, 1),
            total_arrears=Decimal("2500.00"),
            consecutive_unpaid_months=1,
        )
        self.assertIsNotNone(rec)
        self.assertEqual(rec.action_type, EnforcementActionType.RESTRICTION_NOTICE)
        self.assertEqual(self.conn.status, SupplyStatus.RESTRICTED)

    def test_br35_disconnection_trigger_severe_arrears(self):
        """BR-35: Disconnection when arrears >= ₹5,000."""
        rec = EnforcementManager.evaluate(
            connection=self.conn,
            as_of_date=date(2026, 2, 1),
            total_arrears=Decimal("5500.00"),
            consecutive_unpaid_months=2,
        )
        self.assertIsNotNone(rec)
        self.assertEqual(rec.action_type, EnforcementActionType.DISCONNECTION)
        self.assertEqual(self.conn.status, SupplyStatus.DISCONNECTED)

    def test_br35_disconnection_on_tampering(self):
        """BR-35: Disconnection triggered upon tampering detection."""
        rec = EnforcementManager.evaluate(
            connection=self.conn,
            as_of_date=date(2026, 2, 1),
            total_arrears=Decimal("500.00"),
            consecutive_unpaid_months=0,
            tampering_detected=True,
        )
        self.assertIsNotNone(rec)
        self.assertEqual(rec.action_type, EnforcementActionType.DISCONNECTION)
        self.assertEqual(self.conn.status, SupplyStatus.DISCONNECTED)

    def test_br36_reconnection_when_cleared(self):
        """BR-36: Reconnection restored when dues and reconnection fee are settled."""
        self.conn.status = SupplyStatus.DISCONNECTED
        rec = EnforcementManager.evaluate(
            connection=self.conn,
            as_of_date=date(2026, 3, 1),
            total_arrears=Decimal("0.00"),
            consecutive_unpaid_months=0,
            is_paid_in_full=True,
            reconnection_fee_paid=True,
        )
        self.assertIsNotNone(rec)
        self.assertEqual(rec.action_type, EnforcementActionType.RECONNECTION)
        self.assertEqual(self.conn.status, SupplyStatus.ACTIVE)


if __name__ == "__main__":
    unittest.main()

