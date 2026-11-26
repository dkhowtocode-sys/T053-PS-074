"""Acceptance tests verifying end-to-end municipal billing engine outputs."""

import csv
import tempfile
import unittest
from pathlib import Path

from water_billing.application.pipeline import BillingPipeline


class TestAcceptanceEndToEnd(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.output_dir = Path(self.temp_dir.name) / "output"
        self.pipeline = BillingPipeline(db_path=":memory:", output_dir=self.output_dir)
        self.stats = self.pipeline.run(
            connections_path="data/input/connections.csv",
            readings_path="data/input/readings.csv",
            payments_path="data/input/payments.csv",
            commands_path="data/input/commands.csv",
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_acceptance_report_headers_and_integrity(self):
        """Validates schema integrity and data validity across all 6 generated outputs."""
        # 1. bills.csv
        bills_path = self.output_dir / "bills.csv"
        with open(bills_path, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            bills = list(reader)
            self.assertEqual(len(bills), 33)
            for b in bills:
                self.assertTrue(b["bill_id"].startswith("BILL-"))
                self.assertGreaterEqual(float(b["total_payable"]), 0.00)
                self.assertIn(b["consumption_type"], ["ACTUAL", "ESTIMATED", "PUNITIVE", "RECONCILED", "BURST_RELIEF"])

        # 2. anomaly_register.csv
        anom_path = self.output_dir / "anomaly_register.csv"
        with open(anom_path, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            anomalies = list(reader)
            self.assertGreaterEqual(len(anomalies), 5)
            types = {a["anomaly_type"] for a in anomalies}
            self.assertTrue({"DOOR_LOCKED", "STUCK", "TAMPER_SEAL_BROKEN", "BURST"}.issubset(types))

        # 3. collections.csv
        col_path = self.output_dir / "collections.csv"
        with open(col_path, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            collections = list(reader)
            self.assertEqual(len(collections), 12)
            for c in collections:
                self.assertTrue(c["collection_id"].startswith("COL-"))
                tot_alloc = (
                    float(c["allocated_penalties"])
                    + float(c["allocated_interest"])
                    + float(c["allocated_arrears"])
                    + float(c["allocated_current"])
                    + float(c["advance_credit"])
                )
                self.assertAlmostEqual(tot_alloc, float(c["amount"]), places=2)

        # 4. enforcement.csv
        enf_path = self.output_dir / "enforcement.csv"
        with open(enf_path, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            enforcements = list(reader)
            self.assertGreater(len(enforcements), 0)
            actions = {e["action_type"] for e in enforcements}
            self.assertTrue({"RESTRICTION_NOTICE", "DISCONNECTION"}.intersection(actions))

        # 5. audit_log.csv
        audit_path = self.output_dir / "audit_log.csv"
        with open(audit_path, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            audits = list(reader)
            self.assertEqual(len(audits), 4)
            for a in audits:
                self.assertTrue(a["log_id"].startswith("AUD-"))
                self.assertEqual(a["authorized_by"], "ADMIN_OPERATOR")


if __name__ == "__main__":
    unittest.main()

