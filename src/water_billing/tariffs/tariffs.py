"""Tariff schedules, slab thresholds, and fixed charge definitions [BR-19..BR-25]."""

from decimal import Decimal
from typing import Dict, List, Tuple, Optional
from ..domain.enums import ConsumerCategory


# Slabs: List of (upper_bound_kl, rate_per_kl). None as upper_bound means infinity.
DOMESTIC_SLABS: List[Tuple[Optional[Decimal], Decimal]] = [
    (Decimal("8.00"), Decimal("7.00")),
    (Decimal("25.00"), Decimal("11.00")),
    (Decimal("50.00"), Decimal("26.00")),
    (None, Decimal("45.00")),
]

NON_DOMESTIC_SLABS: List[Tuple[Optional[Decimal], Decimal]] = [
    (Decimal("10.00"), Decimal("35.00")),
    (Decimal("25.00"), Decimal("50.00")),
    (Decimal("50.00"), Decimal("75.00")),
    (None, Decimal("100.00")),
]

INDUSTRIAL_SLABS: List[Tuple[Optional[Decimal], Decimal]] = [
    (Decimal("50.00"), Decimal("60.00")),
    (Decimal("150.00"), Decimal("90.00")),
    (None, Decimal("120.00")),
]

# Bulk Base and Excess Rates [BR-19]
BULK_BASE_RATE = Decimal("45.00")
BULK_EXCESS_RATE = Decimal("90.00")  # 2.0x penal rate

# Minimum Fixed Water Charges by pipe size (mm) [BR-20]
PIPE_SIZE_MINIMUM_CHARGES: Dict[int, Decimal] = {
    15: Decimal("100.00"),
    20: Decimal("180.00"),
    25: Decimal("350.00"),
    40: Decimal("800.00"),
    50: Decimal("1500.00"),
}

# Meter Rent / Maintenance by pipe size (mm) [BR-24]
PIPE_SIZE_METER_RENT: Dict[int, Decimal] = {
    15: Decimal("25.00"),
    20: Decimal("25.00"),
    25: Decimal("50.00"),
    40: Decimal("50.00"),
    50: Decimal("100.00"),
}

# Borewell Sewerage Surcharge [BR-22]
BOREWELL_SURCHARGE: Dict[ConsumerCategory, Decimal] = {
    ConsumerCategory.DOMESTIC: Decimal("100.00"),  # per flat for apartments
    ConsumerCategory.NON_DOMESTIC: Decimal("500.00"),
    ConsumerCategory.INDUSTRIAL: Decimal("1500.00"),
    ConsumerCategory.BULK: Decimal("3000.00"),
}

# Sewerage Charge: 25% of Billed Water Charge [BR-21]
SEWERAGE_RATE = Decimal("0.25")
SEWERAGE_MINIMUM_DOMESTIC = Decimal("50.00")
SEWERAGE_MINIMUM_COMMERCIAL = Decimal("150.00")

# Rainwater Harvesting Rates [BR-23]
RWH_REBATE_PERCENTAGE = Decimal("0.05")     # 5% discount
RWH_PENALTY_SURCHARGE = Decimal("0.25")     # 25% penalty surcharge if mandatory and missing

# Statutory Conservation Cess: 4.0% of (Water + Sewerage) [BR-25]
CONSERVATION_CESS_RATE = Decimal("0.04")
