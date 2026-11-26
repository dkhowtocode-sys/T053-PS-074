"""Payment processing and FIFO allocation engine [BR-29]."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import List, Tuple
from ..domain.models import Payment, PaymentAllocation, quantize_money


@dataclass
class OutstandingBalanceState:
    """Snapshot of unpaid dues before payment application."""
    unpaid_penalties: Decimal = Decimal("0.00")
    unpaid_interest: Decimal = Decimal("0.00")
    unpaid_arrears: Decimal = Decimal("0.00")
    unpaid_current: Decimal = Decimal("0.00")


class PaymentAllocator:
    """
    Allocates payments according to strict statutory utility FIFO hierarchy:
    1. Penalties & Fines
    2. Overdue Interest
    3. Aging Arrears (oldest first)
    4. Current Charges
    5. Surplus stored as advance credit
    """

    @classmethod
    def allocate(
        cls,
        payment: Payment,
        state: OutstandingBalanceState,
        collection_id: str,
    ) -> Tuple[PaymentAllocation, OutstandingBalanceState]:
        rem = payment.amount

        # 1. Penalties
        alloc_penalties = min(rem, state.unpaid_penalties)
        rem -= alloc_penalties
        new_penalties = state.unpaid_penalties - alloc_penalties

        # 2. Interest
        alloc_interest = min(rem, state.unpaid_interest)
        rem -= alloc_interest
        new_interest = state.unpaid_interest - alloc_interest

        # 3. Arrears
        alloc_arrears = min(rem, state.unpaid_arrears)
        rem -= alloc_arrears
        new_arrears = state.unpaid_arrears - alloc_arrears

        # 4. Current
        alloc_current = min(rem, state.unpaid_current)
        rem -= alloc_current
        new_current = state.unpaid_current - alloc_current

        # 5. Surplus Advance Credit
        advance_credit = rem

        allocation = PaymentAllocation(
            collection_id=collection_id,
            payment_id=payment.payment_id,
            connection_id=payment.connection_id,
            payment_date=payment.payment_date,
            amount=payment.amount,
            allocated_penalties=alloc_penalties,
            allocated_interest=alloc_interest,
            allocated_arrears=alloc_arrears,
            allocated_current=alloc_current,
            advance_credit=advance_credit,
        )

        remaining_state = OutstandingBalanceState(
            unpaid_penalties=new_penalties,
            unpaid_interest=new_interest,
            unpaid_arrears=new_arrears,
            unpaid_current=new_current,
        )

        return allocation, remaining_state

