"""Supply enforcement engine [BR-33..BR-36]."""

from datetime import date
from decimal import Decimal
from typing import List, Optional

from ..domain.enums import ConsumerCategory, EnforcementActionType, SupplyStatus
from ..domain.models import Connection, EnforcementRecord, quantize_money


RECONNECTION_FEE_DOMESTIC = Decimal("500.00")
RECONNECTION_FEE_COMMERCIAL = Decimal("1500.00")

RESTRICTION_ARREARS_THRESHOLD = Decimal("2000.00")
DISCONNECTION_ARREARS_THRESHOLD = Decimal("5000.00")


class EnforcementManager:
    """Evaluates compliance, issues notices, disconnections, and reconnections."""

    @classmethod
    def evaluate(
        cls,
        connection: Connection,
        as_of_date: date,
        total_arrears: Decimal,
        consecutive_unpaid_months: int,
        tampering_detected: bool = False,
        is_paid_in_full: bool = False,
        reconnection_fee_paid: bool = False,
    ) -> Optional[EnforcementRecord]:
        """
        Evaluates current financial and physical compliance state.
        Returns an EnforcementRecord if an enforcement action or notice is generated.
        """
        conn_id = connection.connection_id
        current_status = connection.status

        # 1. Check for Reconnection eligibility if currently DISCONNECTED
        if current_status == SupplyStatus.DISCONNECTED:
            if (is_paid_in_full and reconnection_fee_paid) or total_arrears <= Decimal("0.00"):
                connection.status = SupplyStatus.ACTIVE
                return EnforcementRecord(
                    enforcement_id=f"ENF-REC-{as_of_date.strftime('%Y%m')}-{conn_id}",
                    connection_id=conn_id,
                    action_date=as_of_date,
                    action_type=EnforcementActionType.RECONNECTION,
                    trigger_reason="Outstanding dues and reconnection fee cleared in full.",
                    arrears_amount=Decimal("0.00"),
                    enforcement_status=SupplyStatus.ACTIVE,
                    remarks="Supply fully restored.",
                )

        # 2. Check for Disconnection trigger [BR-35]
        # Triggered if arrears >= ₹5,000 OR tampering detected OR in restricted state with continued default
        disconnection_needed = (
            tampering_detected
            or total_arrears >= DISCONNECTION_ARREARS_THRESHOLD
            or (current_status == SupplyStatus.RESTRICTED and consecutive_unpaid_months >= 3)
        )

        if disconnection_needed and current_status != SupplyStatus.DISCONNECTED:
            reason = "Tampering detected." if tampering_detected else (
                f"Severe arrears balance: ₹{total_arrears:.2f}"
                if total_arrears >= DISCONNECTION_ARREARS_THRESHOLD
                else "Failure to resolve restriction notice within statutory period."
            )
            connection.status = SupplyStatus.DISCONNECTED
            return EnforcementRecord(
                enforcement_id=f"ENF-DISC-{as_of_date.strftime('%Y%m')}-{conn_id}",
                connection_id=conn_id,
                action_date=as_of_date,
                action_type=EnforcementActionType.DISCONNECTION,
                trigger_reason=reason,
                arrears_amount=total_arrears,
                enforcement_status=SupplyStatus.DISCONNECTED,
                remarks="Physical water supply severed at main tap.",
            )

        # 3. Check for Restriction Notice trigger [BR-34]
        # Triggered if arrears >= ₹2,000 OR unpaid for >= 2 cycles
        restriction_needed = (
            total_arrears >= RESTRICTION_ARREARS_THRESHOLD
            or consecutive_unpaid_months >= 2
        )

        if restriction_needed and current_status == SupplyStatus.ACTIVE:
            connection.status = SupplyStatus.RESTRICTED
            reason = (
                f"Arrears exceeding threshold: ₹{total_arrears:.2f}"
                if total_arrears >= RESTRICTION_ARREARS_THRESHOLD
                else f"Consecutive unpaid billing cycles: {consecutive_unpaid_months}"
            )
            return EnforcementRecord(
                enforcement_id=f"ENF-REST-{as_of_date.strftime('%Y%m')}-{conn_id}",
                connection_id=conn_id,
                action_date=as_of_date,
                action_type=EnforcementActionType.RESTRICTION_NOTICE,
                trigger_reason=reason,
                arrears_amount=total_arrears,
                enforcement_status=SupplyStatus.RESTRICTED,
                remarks="15-day statutory flow restriction notice issued.",
            )

        # 4. If consumer was RESTRICTED but paid down below threshold, restore ACTIVE
        if current_status == SupplyStatus.RESTRICTED and total_arrears < RESTRICTION_ARREARS_THRESHOLD and consecutive_unpaid_months < 2:
            connection.status = SupplyStatus.ACTIVE
            return EnforcementRecord(
                enforcement_id=f"ENF-RESTORE-{as_of_date.strftime('%Y%m')}-{conn_id}",
                connection_id=conn_id,
                action_date=as_of_date,
                action_type=EnforcementActionType.RECONNECTION,
                trigger_reason="Arrears cured below restriction threshold.",
                arrears_amount=total_arrears,
                enforcement_status=SupplyStatus.ACTIVE,
                remarks="Supply returned to normal active status.",
            )

        return None

