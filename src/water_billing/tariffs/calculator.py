"""Tariff computation engine [BR-19..BR-25]."""

from decimal import Decimal
from typing import List, Optional, Tuple

from ..domain.enums import ConsumerCategory
from ..domain.models import Connection, TariffResult, quantize_money
from .tariffs import (
    DOMESTIC_SLABS,
    NON_DOMESTIC_SLABS,
    INDUSTRIAL_SLABS,
    BULK_BASE_RATE,
    BULK_EXCESS_RATE,
    PIPE_SIZE_MINIMUM_CHARGES,
    PIPE_SIZE_METER_RENT,
    BOREWELL_SURCHARGE,
    SEWERAGE_RATE,
    SEWERAGE_MINIMUM_DOMESTIC,
    SEWERAGE_MINIMUM_COMMERCIAL,
    RWH_REBATE_PERCENTAGE,
    RWH_PENALTY_SURCHARGE,
    CONSERVATION_CESS_RATE,
)


class TariffCalculator:
    """Calculates all tariff components with pure decimal arithmetic."""

    @classmethod
    def calculate_volumetric_charge(cls, connection: Connection, consumption_kl: Decimal) -> Decimal:
        """Evaluates progressive slab charges or bulk contract rates [BR-19]."""
        consumption = max(Decimal("0.00"), consumption_kl)

        if connection.category == ConsumerCategory.BULK:
            quota = connection.contract_demand_kl
            if consumption <= quota:
                return quantize_money(consumption * BULK_BASE_RATE)
            else:
                base_charge = quota * BULK_BASE_RATE
                excess_charge = (consumption - quota) * BULK_EXCESS_RATE
                return quantize_money(base_charge + excess_charge)

        # Select slabs
        if connection.category == ConsumerCategory.DOMESTIC:
            slabs = DOMESTIC_SLABS
            # Scale slab widths by flat count for apartments [BR-04]
            scale = Decimal(connection.flat_count)
            scaled_slabs: List[Tuple[Optional[Decimal], Decimal]] = [
                (upper * scale if upper is not None else None, rate)
                for upper, rate in slabs
            ]
            slabs = scaled_slabs
        elif connection.category == ConsumerCategory.NON_DOMESTIC:
            slabs = NON_DOMESTIC_SLABS
        elif connection.category == ConsumerCategory.INDUSTRIAL:
            slabs = INDUSTRIAL_SLABS
        else:
            slabs = DOMESTIC_SLABS

        total_charge = Decimal("0.00")
        lower_bound = Decimal("0.00")

        for upper_bound, rate in slabs:
            if consumption <= lower_bound:
                break
            if upper_bound is None or consumption <= upper_bound:
                slab_volume = consumption - lower_bound
                total_charge += slab_volume * rate
                break
            else:
                slab_volume = upper_bound - lower_bound
                total_charge += slab_volume * rate
                lower_bound = upper_bound

        return quantize_money(total_charge)

    @classmethod
    def calculate(
        cls,
        connection: Connection,
        consumption_kl: Decimal,
        anomaly_penalties: Decimal = Decimal("0.00"),
        other_adjustments: Decimal = Decimal("0.00"),
    ) -> TariffResult:
        """
        Consolidated tariff evaluation producing itemized line items.
        """
        # 1. Volumetric Water Charge
        volumetric_water = cls.calculate_volumetric_charge(connection, consumption_kl)

        # 2. Minimum Fixed Charge Floor [BR-20]
        min_water_charge = PIPE_SIZE_MINIMUM_CHARGES.get(connection.pipe_size_mm, Decimal("100.00"))
        water_charge = max(volumetric_water, min_water_charge)

        # 3. Sewerage Disposal Charge [BR-21]
        sewerage_charge = Decimal("0.00")
        if connection.sewerage_available:
            raw_sewer = water_charge * SEWERAGE_RATE
            min_sewer = (
                SEWERAGE_MINIMUM_DOMESTIC
                if connection.category == ConsumerCategory.DOMESTIC
                else SEWERAGE_MINIMUM_COMMERCIAL
            )
            sewerage_charge = quantize_money(max(raw_sewer, min_sewer))

        # 4. Borewell Surcharge [BR-22]
        borewell_charge = Decimal("0.00")
        if connection.borewell_present:
            base_borewell = BOREWELL_SURCHARGE.get(connection.category, Decimal("100.00"))
            if connection.category == ConsumerCategory.DOMESTIC:
                borewell_charge = quantize_money(base_borewell * Decimal(connection.flat_count))
            else:
                borewell_charge = quantize_money(base_borewell)

        # 5. Meter Maintenance Rent [BR-24]
        meter_rent = PIPE_SIZE_METER_RENT.get(connection.pipe_size_mm, Decimal("25.00"))

        # 6. Rainwater Harvesting (RWH) Incentive / Surcharge [BR-23]
        # Mandatory if pipe >= 25mm or INDUSTRIAL or BULK
        is_mandatory_rwh = (
            connection.pipe_size_mm >= 25
            or connection.category in (ConsumerCategory.INDUSTRIAL, ConsumerCategory.BULK)
        )
        rwh_surcharge = Decimal("0.00")
        rwh_rebate = Decimal("0.00")

        if is_mandatory_rwh and not connection.rainwater_harvesting:
            # 25% penalty surcharge on water charge
            rwh_surcharge = quantize_money(water_charge * RWH_PENALTY_SURCHARGE)
        elif connection.rainwater_harvesting:
            # 5% green incentive rebate
            rwh_rebate = quantize_money(water_charge * RWH_REBATE_PERCENTAGE)

        # 7. Conservation Cess: 4% of (Water Charge + Sewerage Charge) [BR-25]
        cess = quantize_money((water_charge + sewerage_charge) * CONSERVATION_CESS_RATE)

        # 8. Aggregated Penalties and Adjustments
        total_penalties = quantize_money(anomaly_penalties + rwh_surcharge)
        total_adjustments_rebates = quantize_money(rwh_rebate + other_adjustments)

        # 9. Current Period Charges
        current_charges = quantize_money(
            water_charge
            + sewerage_charge
            + borewell_charge
            + meter_rent
            + cess
            + total_penalties
            - total_adjustments_rebates
        )

        return TariffResult(
            billed_consumption_kl=quantize_money(consumption_kl),
            water_charge=water_charge,
            sewerage_charge=sewerage_charge,
            meter_rent=meter_rent,
            cess=cess,
            penalties_surcharges=total_penalties,
            adjustments_rebates=total_adjustments_rebates,
            current_charges=current_charges,
        )

