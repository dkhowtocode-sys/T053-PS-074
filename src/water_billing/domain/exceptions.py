"""Domain exception classes."""


class WaterBillingError(Exception):
    """Base exception for all Water and Sewerage Billing Engine errors."""
    pass


class ValidationError(WaterBillingError):
    """Raised when data fails schema or domain validation."""
    pass


class ConnectionNotFoundError(WaterBillingError):
    """Raised when an operation targets a non-existent connection."""
    pass


class DuplicateReadingError(WaterBillingError):
    """Raised when a reading is already recorded for the same connection and period."""
    pass


class AnomalyResolutionError(WaterBillingError):
    """Raised when anomaly resolution fails."""
    pass


class TariffCalculationError(WaterBillingError):
    """Raised when tariff evaluation fails."""
    pass


class AccountLedgerError(WaterBillingError):
    """Raised when ledger or payment allocation fails."""
    pass


class EnforcementError(WaterBillingError):
    """Raised when supply enforcement operation violates state machine."""
    pass


class CommandProcessingError(WaterBillingError):
    """Raised when executing an administrative command fails."""
    pass

