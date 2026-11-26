"""Domain enumerations for the Water and Sewerage Billing Engine."""

from enum import Enum


class ConsumerCategory(str, Enum):
    """Consumer categories under BR-02."""
    DOMESTIC = "DOMESTIC"
    NON_DOMESTIC = "NON_DOMESTIC"
    INDUSTRIAL = "INDUSTRIAL"
    BULK = "BULK"


class AnomalyType(str, Enum):
    """Meter anomaly classifications under BR-13 through BR-18."""
    NORMAL = "NORMAL"
    DOOR_LOCKED = "DOOR_LOCKED"
    STUCK = "STUCK"
    REVERSED = "REVERSED"
    TAMPER_SEAL_BROKEN = "TAMPER_SEAL_BROKEN"
    BURST = "BURST"
    METER_REPLACED = "METER_REPLACED"


class SupplyStatus(str, Enum):
    """Supply operational status under BR-33."""
    ACTIVE = "ACTIVE"
    RESTRICTED = "RESTRICTED"
    DISCONNECTED = "DISCONNECTED"


class PaymentMode(str, Enum):
    """Accepted payment channels."""
    CASH = "CASH"
    CHEQUE = "CHEQUE"
    ONLINE = "ONLINE"
    UPI = "UPI"
    BANK_TRANSFER = "BANK_TRANSFER"


class EnforcementActionType(str, Enum):
    """Enforcement action classifications under BR-34 through BR-36."""
    RESTRICTION_NOTICE = "RESTRICTION_NOTICE"
    FLOW_RESTRICTION = "FLOW_RESTRICTION"
    DISCONNECTION_NOTICE = "DISCONNECTION_NOTICE"
    DISCONNECTION = "DISCONNECTION"
    RECONNECTION = "RECONNECTION"


class CommandAction(str, Enum):
    """Administrative action command types under BR-37."""
    INSPECT_METER = "INSPECT_METER"
    REPLACE_METER = "REPLACE_METER"
    WAIVE_PENALTY = "WAIVE_PENALTY"
    ADJUST_BILL = "ADJUST_BILL"
    FORCE_DISCONNECT = "FORCE_DISCONNECT"
    FORCE_RECONNECT = "FORCE_RECONNECT"


class ConsumptionType(str, Enum):
    """Classification of billed consumption."""
    ACTUAL = "ACTUAL"
    ESTIMATED = "ESTIMATED"
    PUNITIVE = "PUNITIVE"
    RECONCILED = "RECONCILED"
    BURST_RELIEF = "BURST_RELIEF"

