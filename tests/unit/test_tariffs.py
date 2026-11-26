"""Unit tests for Tariff Engine [BR-19..BR-25]."""

import unittest
from datetime import date
from decimal import Decimal

from water_billing.domain.enums import ConsumerCategory
from water_billing.domain.models import Connection
from water_billing.tariffs.calculator import TariffCalculator


class TestTariffEngine(unittest.TestCase):
    def test_br19_domestic_slabs(self):
        """BR-19: Progressive slab calculation for Domestic category."""
        conn = Connection(
            connection_id="CONN-D1",
            consumer_name="Domestic Consumer",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
            flat_count=1,
        )
        # 0 to 8 kL: ₹7/kL -> 8 * 7 = 56
        # >8 to 25 kL: ₹11/kL -> 17 * 11 = 187
        # Total for 25 kL = 56 + 187 = 243.00
        vol_charge = TariffCalculator.calculate_volumetric_charge(conn, Decimal("25.00"))
        self.assertEqual(vol_charge, Decimal("243.00"))

        # 30 kL: 243 + (5 * 26) = 243 + 130 = 373.00
        vol_charge_30 = TariffCalculator.calculate_volumetric_charge(conn, Decimal("30.00"))
        self.assertEqual(vol_charge_30, Decimal("373.00"))

    def test_br04_apartment_equi_slab_scaling(self):
        """BR-04: Slabs scale linearly with flat_count."""
        conn = Connection(
            connection_id="CONN-APT",
            consumer_name="Twin Towers",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=40,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
            flat_count=10,
        )
        # Slabs for 10 flats:
        # Tier 1: 0 to 80 kL @ ₹7 = 560
        # Tier 2: >80 to 250 kL @ ₹11 = 170 * 11 = 1870
        # Total for 250 kL = 560 + 1870 = 2430.00 (which is exactly 10 * 243.00)
        vol_charge = TariffCalculator.calculate_volumetric_charge(conn, Decimal("250.00"))
        self.assertEqual(vol_charge, Decimal("2430.00"))

    def test_br19_bulk_quota_and_penalty_rate(self):
        """BR-19: Bulk consumer within quota vs excess penal rate."""
        conn = Connection(
            connection_id="CONN-BLK",
            consumer_name="Bulk Uni",
            category=ConsumerCategory.BULK,
            pipe_size_mm=50,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=True,
            contract_demand_kl=Decimal("500.00"),
        )
        # Within quota: 400 kL @ ₹45 = 18000.00
        charge_within = TariffCalculator.calculate_volumetric_charge(conn, Decimal("400.00"))
        self.assertEqual(charge_within, Decimal("18000.00"))

        # Excess: 550 kL -> 500 * 45 (22500) + 50 * 90 (4500) = 27000.00
        charge_excess = TariffCalculator.calculate_volumetric_charge(conn, Decimal("550.00"))
        self.assertEqual(charge_excess, Decimal("27000.00"))

    def test_br20_minimum_water_charge_floor(self):
        """BR-20: Pipe size minimum charge applies when volumetric charge is lower."""
        conn = Connection(
            connection_id="CONN-MIN",
            consumer_name="Low User",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,  # Min charge is ₹100.00
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=False,
        )
        # 5 kL @ ₹7 = ₹35.00 < ₹100.00
        result = TariffCalculator.calculate(conn, Decimal("5.00"))
        self.assertEqual(result.water_charge, Decimal("100.00"))

    def test_br21_sewerage_charge(self):
        """BR-21: 25% sewerage disposal charge with minimum floor."""
        conn = Connection(
            connection_id="CONN-SEW",
            consumer_name="Sewer User",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=False,
        )
        # Water charge = 100.00, 25% = 25.00 < 50.00 min domestic sewerage
        result = TariffCalculator.calculate(conn, Decimal("5.00"))
        self.assertEqual(result.sewerage_charge, Decimal("50.00"))

    def test_br23_rainwater_harvesting_rebate_and_penalty(self):
        """BR-23: 5% green incentive vs 25% non-compliance penalty."""
        # Case A: Domestic with 15mm, RWH installed -> 5% rebate
        conn_rebate = Connection(
            connection_id="CONN-RWH-OK",
            consumer_name="Green User",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=False,
            borewell_present=False,
            rainwater_harvesting=True,
        )
        # 30 kL volumetric = 373.00, 5% rebate = 18.65
        res_rebate = TariffCalculator.calculate(conn_rebate, Decimal("30.00"))
        self.assertEqual(res_rebate.adjustments_rebates, Decimal("18.65"))

        # Case B: Pipe size >= 25mm, RWH False -> 25% penalty surcharge
        conn_pen = Connection(
            connection_id="CONN-RWH-NO",
            consumer_name="Non-compliant",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=25,  # Mandatory
            sewerage_available=False,
            borewell_present=False,
            rainwater_harvesting=False,
        )
        # Min water charge for 25mm is 350.00
        res_pen = TariffCalculator.calculate(conn_pen, Decimal("10.00"))
        # 25% penalty on 350.00 = 87.50
        self.assertEqual(res_pen.penalties_surcharges, Decimal("87.50"))

    def test_br25_statutory_conservation_cess(self):
        """BR-25: 4% cess on Water + Sewerage."""
        conn = Connection(
            connection_id="CONN-CESS",
            consumer_name="Cess Test",
            category=ConsumerCategory.DOMESTIC,
            pipe_size_mm=15,
            sewerage_available=True,
            borewell_present=False,
            rainwater_harvesting=False,
        )
        # Water charge = 100.00, Sewerage = 50.00. Total base = 150.00. Cess = 4% = 6.00
        res = TariffCalculator.calculate(conn, Decimal("5.00"))
        self.assertEqual(res.cess, Decimal("6.00"))


if __name__ == "__main__":
    unittest.main()

