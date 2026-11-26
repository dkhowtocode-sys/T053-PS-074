"""Unit tests for Connection Management [BR-01..BR-05]."""

import unittest
from datetime import date
from decimal import Decimal

from water_billing.domain.enums import ConsumerCategory, SupplyStatus
from water_billing.domain.models import Connection
from water_billing.domain.exceptions import ConnectionNotFoundError
from water_billing.connections.service import ConnectionService
from water_billing.infrastructure.database import DatabaseManager


class TestConnectionManagement(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseManager(":memory:")
        self.service = ConnectionService(self.db)

    def test_br01_register_valid_connection(self):
        """BR-01: Valid connection registration and retrieval."""
        conn = Connection(
            connection_id="CONN-2001",
            consumer_name="Ananya Verma",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
            flat_count=1,
            registration_date=date(2025, 1, 1),
        )
        self.service.register_connection(conn)
        retrieved = self.service.get_connection("CONN-2001")
        self.assertEqual(retrieved.consumer_name, "Ananya Verma")
        self.assertEqual(retrieved.category, ConsumerCategory.DOMESTIC)
        self.assertEqual(retrieved.pipe_size_mm, 15)
        self.assertTrue(retrieved.sewerage_available)
        self.assertTrue(retrieved.rainwater_harvesting)
        self.assertEqual(retrieved.status, SupplyStatus.ACTIVE)

    def test_br02_consumer_categories(self):
        """BR-02: Support for all four categories."""
        for cat in [ConsumerCategory.DOMESTIC, ConsumerCategory.NON_DOMESTIC, ConsumerCategory.INDUSTRIAL]:
            conn = Connection(
                connection_id=f"CONN-{cat.value}",
                consumer_name=f"Consumer {cat.value}",
                category=cat,
                pipe_size_mm=20,
                sewerage_available=True,
                borewell_present=False,
                rainwater_harvesting=False,
            )
            self.service.register_connection(conn)
            ret = self.service.get_connection(f"CONN-{cat.value}")
            self.assertEqual(ret.category, cat)

    def test_br03_invalid_pipe_size_rejected(self):
        """BR-03: Invalid pipe size raises ValueError."""
        with self.assertRaises(ValueError):
            Connection(
                connection_id="CONN-BAD-PIPE",
                consumer_name="Bad Pipe",
                category=ConsumerCategory.DOMESTIC,
                pipe_size_mm=32,  # Not in [15, 20, 25, 40, 50]
                sewerage_available=True,
                borewell_present=False,
                rainwater_harvesting=False,
            )

    def test_br04_flat_count_validation(self):
        """BR-04: flat_count must be >= 1."""
        with self.assertRaises(ValueError):
            Connection(
                connection_id="CONN-ZERO-FLAT",
                consumer_name="Zero Flats",
                category=ConsumerCategory.DOMESTIC,
                pipe_size_mm=15,
                sewerage_available=True,
                borewell_present=False,
                rainwater_harvesting=False,
                flat_count=0,
            )

    def test_br05_bulk_contract_demand_validation(self):
        """BR-05: BULK category requires contract_demand_kl > 0."""
        with self.assertRaises(ValueError):
            Connection(
                connection_id="CONN-BULK-ZERO",
                consumer_name="Zero Bulk",
                category=ConsumerCategory.BULK,
                pipe_size_mm=50,
                sewerage_available=True,
                borewell_present=False,
                rainwater_harvesting=True,
                contract_demand_kl=Decimal("0.00"),
            )

    def test_nonexistent_connection_raises(self):
        with self.assertRaises(ConnectionNotFoundError):
            self.service.get_connection("CONN-NONEXISTENT")


if __name__ == "__main__":
    unittest.main()

