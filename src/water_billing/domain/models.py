"""Domain models and value objects for the billing engine."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from .enums import (
    ConsumerCategory,
    AnomalyType,
    SupplyStatus,
    PaymentMode,
    EnforcementActionType,
    CommandAction,
    ConsumptionType,
)


def quantize_money(amount: Decimal | float | int | str) -> Decimal:
    """Helper to strictly round financial values to 2 decimal places."""
    if not isinstance(amount, Decimal):
        amount = Decimal(str(amount))
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def quantize_volume(volume: Decimal | float | int | str) -> Decimal:
    """Helper to strictly round volume values to 2 decimal places."""
    if not isinstance(volume, Decimal):
        volume = Decimal(str(volume))
    return volume.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass
class Connection:
    """Consumer water connection aggregate root [BR-01..BR-05]."""
    connection_id: str
    consumer_name: str
    category: ConsumerCategory
    pipe_size_mm: int
    sewerage_available: bool
    borewell_present: bool
    rainwater_harvesting: bool
    flat_count: int = 1
    contract_demand_kl: Decimal = field(default_factory=lambda: Decimal("0.00"))
    registration_date: date = field(default_factory=date.today)
    status: SupplyStatus = SupplyStatus.ACTIVE

    def __post_init__(self):
        if self.flat_count < 1:
            raise ValueError(f"flat_count must be >= 1, got {self.flat_count}")
        if self.pipe_size_mm not in (15, 20, 25, 40, 50):
            raise ValueError(f"Invalid pipe_size_mm: {self.pipe_size_mm}. Allowed: [15, 20, 25, 40, 50]")
        if self.category == ConsumerCategory.BULK and self.contract_demand_kl <= Decimal("0.00"):
            raise ValueError("BULK category connections must have contract_demand_kl > 0")
        self.contract_demand_kl = quantize_volume(self.contract_demand_kl)


@dataclass
class MeterReading:
    """Timestamped meter reading [BR-06..BR-10]."""
    connection_id: str
    billing_period: str  # YYYY-MM
    reading_date: date
    current_reading: Decimal
    anomaly_type: AnomalyType = AnomalyType.NORMAL
    remarks: Optional[str] = None
    reading_id: Optional[int] = None

    def __post_init__(self):
        self.current_reading = quantize_volume(self.current_reading)
        if self.current_reading < Decimal("0.00"):
            raise ValueError(f"Current reading cannot be negative: {self.current_reading}")


@dataclass
class TariffResult:
    """Detailed itemization of calculated charges from Tariff Engine [BR-19..BR-25]."""
    billed_consumption_kl: Decimal
    water_charge: Decimal
    sewerage_charge: Decimal
    meter_rent: Decimal
    cess: Decimal
    penalties_surcharges: Decimal
    adjustments_rebates: Decimal
    current_charges: Decimal


@dataclass
class Bill:
    """Monthly consolidated consumer bill [BR-26..BR-28]."""
    bill_id: str
    connection_id: str
    billing_period: str  # YYYY-MM
    bill_date: date
    due_date: date
    previous_reading: Decimal
    current_reading: Decimal
    billed_consumption_kl: Decimal
    consumption_type: ConsumptionType
    water_charge: Decimal
    sewerage_charge: Decimal
    meter_rent: Decimal
    cess: Decimal
    penalties_surcharges: Decimal
    adjustments_rebates: Decimal
    current_charges: Decimal
    arrears: Decimal
    interest: Decimal
    advance_payment: Decimal
    total_payable: Decimal
    payment_status: str = "UNPAID"

    def __post_init__(self):
        self.previous_reading = quantize_volume(self.previous_reading)
        self.current_reading = quantize_volume(self.current_reading)
        self.billed_consumption_kl = quantize_volume(self.billed_consumption_kl)
        self.water_charge = quantize_money(self.water_charge)
        self.sewerage_charge = quantize_money(self.sewerage_charge)
        self.meter_rent = quantize_money(self.meter_rent)
        self.cess = quantize_money(self.cess)
        self.penalties_surcharges = quantize_money(self.penalties_surcharges)
        self.adjustments_rebates = quantize_money(self.adjustments_rebates)
        self.current_charges = quantize_money(self.current_charges)
        self.arrears = quantize_money(self.arrears)
        self.interest = quantize_money(self.interest)
        self.advance_payment = quantize_money(self.advance_payment)
        self.total_payable = quantize_money(self.total_payable)


@dataclass
class AnomalyRecord:
    """Meter anomaly log entry [BR-13..BR-18]."""
    anomaly_id: str
    connection_id: str
    billing_period: str
    detected_date: date
    anomaly_type: AnomalyType
    raw_reading: Optional[Decimal]
    estimated_consumption_kl: Decimal
    resolution_action: str
    status: str = "OPEN"

    def __post_init__(self):
        if self.raw_reading is not None:
            self.raw_reading = quantize_volume(self.raw_reading)
        self.estimated_consumption_kl = quantize_volume(self.estimated_consumption_kl)


@dataclass
class Payment:
    """Consumer payment transaction."""
    payment_id: str
    connection_id: str
    payment_date: date
    amount: Decimal
    payment_mode: PaymentMode

    def __post_init__(self):
        self.amount = quantize_money(self.amount)
        if self.amount <= Decimal("0.00"):
            raise ValueError(f"Payment amount must be positive, got {self.amount}")


@dataclass
class PaymentAllocation:
    """Itemized breakdown of FIFO payment distribution [BR-29]."""
    collection_id: str
    payment_id: str
    connection_id: str
    payment_date: date
    amount: Decimal
    allocated_penalties: Decimal
    allocated_interest: Decimal
    allocated_arrears: Decimal
    allocated_current: Decimal
    advance_credit: Decimal

    def __post_init__(self):
        self.amount = quantize_money(self.amount)
        self.allocated_penalties = quantize_money(self.allocated_penalties)
        self.allocated_interest = quantize_money(self.allocated_interest)
        self.allocated_arrears = quantize_money(self.allocated_arrears)
        self.allocated_current = quantize_money(self.allocated_current)
        self.advance_credit = quantize_money(self.advance_credit)


@dataclass
class ArrearsAgingRecord:
    """Arrears aging report entry [BR-30..BR-32]."""
    connection_id: str
    as_of_date: date
    current_month_due: Decimal
    arrears_30_days: Decimal
    arrears_60_days: Decimal
    arrears_90_plus_days: Decimal
    total_arrears: Decimal
    interest_accrued: Decimal
    net_balance: Decimal

    def __post_init__(self):
        self.current_month_due = quantize_money(self.current_month_due)
        self.arrears_30_days = quantize_money(self.arrears_30_days)
        self.arrears_60_days = quantize_money(self.arrears_60_days)
        self.arrears_90_plus_days = quantize_money(self.arrears_90_plus_days)
        self.total_arrears = quantize_money(self.total_arrears)
        self.interest_accrued = quantize_money(self.interest_accrued)
        self.net_balance = quantize_money(self.net_balance)


@dataclass
class EnforcementRecord:
    """Supply enforcement log entry [BR-33..BR-36]."""
    enforcement_id: str
    connection_id: str
    action_date: date
    action_type: EnforcementActionType
    trigger_reason: str
    arrears_amount: Decimal
    enforcement_status: SupplyStatus
    remarks: str = ""

    def __post_init__(self):
        self.arrears_amount = quantize_money(self.arrears_amount)


@dataclass
class AuditEntry:
    """Immutable audit trail log entry [BR-38]."""
    log_id: str
    timestamp: datetime
    connection_id: str
    event_type: str
    authorized_by: str
    description: str
    debit_amount: Decimal = Decimal("0.00")
    credit_amount: Decimal = Decimal("0.00")
    balance_after: Decimal = Decimal("0.00")

    def __post_init__(self):
        self.debit_amount = quantize_money(self.debit_amount)
        self.credit_amount = quantize_money(self.credit_amount)
        self.balance_after = quantize_money(self.balance_after)


@dataclass
class CommandRecord:
    """Administrative command ingestion record [BR-37]."""
    command_id: str
    command_date: date
    connection_id: str
    action: CommandAction
    parameter_1: str = ""
    parameter_2: str = ""
    remarks: str = ""

