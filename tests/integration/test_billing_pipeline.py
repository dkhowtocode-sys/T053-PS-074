"""Integration tests for End-to-End Billing Pipeline [BR-39..BR-40]."""

import tempfile
import unittest
from pathlib import Path

from water_billing.application.pipeline import BillingPipeline


class TestBillingPipelineIntegration(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.output_dir = Path(self.temp_dir.name) / "output"
        self.input_dir = Path("data/input")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_pipeline_execution_and_reports_generation(self):
        """Validates that running the pipeline creates all 6 regulatory reports."""
        pipeline = BillingPipeline(db_path=":memory:", output_dir=self.output_dir)
        stats = pipeline.run(
            connections_path=self.input_dir / "connections.csv",
            readings_path=self.input_dir / "readings.csv",
            payments_path=self.input_dir / "payments.csv",
            commands_path=self.input_dir / "commands.csv",
        )

        self.assertGreater(stats["total_bills"], 0)
        self.assertGreater(stats["total_anomalies"], 0)
        self.assertGreater(stats["total_collections"], 0)
        self.assertGreater(stats["total_arrears_records"], 0)
        self.assertGreater(stats["total_enforcement_records"], 0)
        self.assertGreater(stats["total_audit_records"], 0)

        # Check all 6 output files exist
        expected_files = [
            "bills.csv",
            "anomaly_register.csv",
            "collections.csv",
            "arrears.csv",
            "enforcement.csv",
            "audit_log.csv",
        ]
        for filename in expected_files:
            file_path = self.output_dir / filename
            self.assertTrue(file_path.exists(), f"Output file missing: {filename}")
            self.assertGreater(file_path.stat().st_size, 0, f"Output file is empty: {filename}")

    def test_br39_idempotent_processing(self):
        """BR-39: Consecutive pipeline runs produce deterministic identical outputs."""
        out1 = Path(self.temp_dir.name) / "run1"
        out2 = Path(self.temp_dir.name) / "run2"

        pipe1 = BillingPipeline(db_path=":memory:", output_dir=out1)
        pipe1.run(
            connections_path=self.input_dir / "connections.csv",
            readings_path=self.input_dir / "readings.csv",
            payments_path=self.input_dir / "payments.csv",
            commands_path=self.input_dir / "commands.csv",
        )

        pipe2 = BillingPipeline(db_path=":memory:", output_dir=out2)
        pipe2.run(
            connections_path=self.input_dir / "connections.csv",
            readings_path=self.input_dir / "readings.csv",
            payments_path=self.input_dir / "payments.csv",
            commands_path=self.input_dir / "commands.csv",
        )

        # Compare outputs byte-for-byte
        for fname in ["bills.csv", "anomaly_register.csv", "collections.csv", "arrears.csv"]:
            content1 = (out1 / fname).read_text(encoding="utf-8")
            content2 = (out2 / fname).read_text(encoding="utf-8")
            self.assertEqual(content1, content2, f"Idempotency mismatch in {fname}")


if __name__ == "__main__":
    unittest.main()

