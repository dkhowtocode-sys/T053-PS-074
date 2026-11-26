"""Consumption calculation engine [BR-06..BR-12]."""

from decimal import Decimal
from typing import List, Optional
from ..domain.models import MeterReading, Connection, quantize_volume
from ..domain.enums import AnomalyType, ConsumerCategory


class ConsumptionCalculator:
    """Calculates billed consumption, dial rollovers, replacements, and baselines."""

    @staticmethod
    def compute_normal(current: Decimal, previous: Decimal) -> Decimal:
        """Normal consumption: Current - Previous [BR-07]."""
        consumption = current - previous
        return quantize_volume(max(Decimal("0.00"), consumption))

    @staticmethod
    def compute_rollover(current: Decimal, previous: Decimal, max_dial: Decimal = Decimal("100000.00")) -> Decimal:
        """Meter dial rollover consumption [BR-08]."""
        consumption = (max_dial - previous) + current
        return quantize_volume(max(Decimal("0.00"), consumption))

    @staticmethod
    def compute_replacement(
        old_previous: Decimal,
        old_final: Decimal,
        new_initial: Decimal,
        new_current: Decimal,
    ) -> Decimal:
        """Consumption when meter is replaced in-cycle [BR-09]."""
        old_consumption = max(Decimal("0.00"), old_final - old_previous)
        new_consumption = max(Decimal("0.00"), new_current - new_initial)
        return quantize_volume(old_consumption + new_consumption)

    @staticmethod
    def get_category_benchmark(connection: Connection) -> Decimal:
        """Default category benchmark consumption when no history exists [BR-11]."""
        if connection.category == ConsumerCategory.DOMESTIC:
            base = Decimal("15.00") * Decimal(connection.flat_count)
            return quantize_volume(base)
        elif connection.category == ConsumerCategory.NON_DOMESTIC:
            return Decimal("35.00")
        elif connection.category == ConsumerCategory.INDUSTRIAL:
            return Decimal("120.00")
        elif connection.category == ConsumerCategory.BULK:
            return quantize_volume(connection.contract_demand_kl * Decimal("0.80"))
        return Decimal("15.00")

    @classmethod
    def compute_historical_average(
        cls,
        past_readings: List[MeterReading],
        connection: Connection,
        periods_window: int = 3,
    ) -> Decimal:
        """
        Calculates historical average of up to `periods_window` normal readings [BR-11].
        Falls back to category benchmark if insufficient normal readings exist.
        """
        normal_consumptions: List[Decimal] = []
        # Sort chronologically
        sorted_readings = sorted(past_readings, key=lambda r: r.billing_period)
        
        for i in range(1, len(sorted_readings)):
            prev = sorted_readings[i - 1]
            curr = sorted_readings[i]
            if curr.anomaly_type == AnomalyType.NORMAL and curr.current_reading >= prev.current_reading:
                normal_consumptions.append(curr.current_reading - prev.current_reading)

        if not normal_consumptions:
            return cls.get_category_benchmark(connection)

        recent = normal_consumptions[-periods_window:]
        avg = sum(recent) / Decimal(len(recent))
        return quantize_volume(avg)

