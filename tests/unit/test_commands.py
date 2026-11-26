"""Unit tests for Administrative Command Processor [BR-37..BR-38]."""

import unittest
from datetime import date
from decimal import Decimal

from water_billing.domain.enums import CommandAction, ConsumerCategory, SupplyStatus
from water_billing.domain.models import CommandRecord, Connection
from water_billing.connections.service import ConnectionService
from water_billing.accounts.ledger import AccountLedger
from water_billing.commands.processor import CommandProcessor
from water_billing.infrastructure.database import DatabaseManager


class TestCommandProcessor(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseManager(":memory:")
        self.conn_service = ConnectionService(self.db)
        self.processor = CommandProcessor(self.conn_service)

        self.conn = Connection(
            connection_id="CONN-CMD",
            consumer_name="Command Test",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
            status=SupplyStatus.ACTIVE,
        )
        self.conn_service.register_connection(self.conn)

    def test_br37_waive_penalty_command(self):
        """BR-37: WAIVE_PENALTY reduces unpaid penalties and records audit entry."""
        ledger = AccountLedger("CONN-CMD")
        ledger.unpaid_penalties = Decimal("500.00")

        cmd = CommandRecord(
            command_id="CMD-W1",
            command_date=date(2026, 2, 1),
            connection_id="CONN-CMD",
            action=CommandAction.WAIVE_PENALTY,
            parameter_1="300.00",
            remarks="Authorised 60% penalty waiver",
        )
        audit = self.processor.process_command(cmd, ledger)

        self.assertEqual(ledger.unpaid_penalties, Decimal("200.00"))
        self.assertEqual(audit.credit_amount, Decimal("300.00"))
        self.assertIn("waiver", audit.description.lower())

    def test_br37_adjust_bill_credit(self):
        """BR-37: ADJUST_BILL adds credit adjustment to consumer ledger."""
        ledger = AccountLedger("CONN-CMD")
        cmd = CommandRecord(
            command_id="CMD-ADJ",
            command_date=date(2026, 2, 1),
            connection_id="CONN-CMD",
            action=CommandAction.ADJUST_BILL,
            parameter_1="150.00",
            parameter_2="CREDIT",
            remarks="Compensation for line repair outage",
        )
        audit = self.processor.process_command(cmd, ledger)
        self.assertEqual(ledger.advance_credit, Decimal("150.00"))
        self.assertEqual(audit.credit_amount, Decimal("150.00"))

    def test_br37_force_disconnect_and_reconnect(self):
        """BR-37: FORCE_DISCONNECT and FORCE_RECONNECT update connection supply state."""
        disc_cmd = CommandRecord(
            command_id="CMD-FD",
            command_date=date(2026, 2, 1),
            connection_id="CONN-CMD",
            action=CommandAction.FORCE_DISCONNECT,
            remarks="Court order pending dispute",
        )
        self.processor.process_command(disc_cmd)
        updated = self.conn_service.get_connection("CONN-CMD")
        self.assertEqual(updated.status, SupplyStatus.DISCONNECTED)

        rec_cmd = CommandRecord(
            command_id="CMD-FR",
            command_date=date(2026, 2, 5),
            connection_id="CONN-CMD",
            action=CommandAction.FORCE_RECONNECT,
            remarks="Court stay granted",
        )
        self.processor.process_command(rec_cmd)
        restored = self.conn_service.get_connection("CONN-CMD")
        self.assertEqual(restored.status, SupplyStatus.ACTIVE)


if __name__ == "__main__":
    unittest.main()

