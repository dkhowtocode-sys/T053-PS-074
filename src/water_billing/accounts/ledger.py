"""Accounts ledger, arrears aging, and delayed interest engine [BR-30..BR-32]."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from ..domain.models import ArrearsAgingRecord, Bill, Payment, PaymentAllocation, quantize_money
from ..infrastructure.database import DatabaseManager


INTEREST_RATE_MONTHLY = Decimal("0.015")  # 1.5% per month [BR-31]


@dataclass
class BillLedgerItem:
    bill_id: str
    billing_period: str
    bill_date: date
    due_date: date
    current_charges: Decimal
    unpaid_balance: Decimal
    accrued_interest: Decimal = Decimal("0.00")
    status: str = "UNPAID"


class AccountLedger:
    """Maintains financial balances, arrears aging buckets, and interest per connection."""

    def __init__(self, connection_id: str):
        self.connection_id = connection_id
        self.bills: List[BillLedgerItem] = []
        self.advance_credit: Decimal = Decimal("0.00")
        self.unpaid_penalties: Decimal = Decimal("0.00")
        self.unpaid_interest: Decimal = Decimal("0.00")

    def record_bill(self, bill: Bill) -> None:
        """Adds a newly generated bill to customer ledger."""
        item = BillLedgerItem(
            bill_id=bill.bill_id,
            billing_period=bill.billing_period,
            bill_date=bill.bill_date,
            due_date=bill.due_date,
            current_charges=bill.current_charges,
            unpaid_balance=bill.total_payable,
        )
        self.bills.append(item)
        if bill.penalties_surcharges > Decimal("0.00"):
            self.unpaid_penalties += bill.penalties_surcharges

    def apply_advance_offset(self, bill_amount: Decimal) -> Tuple[Decimal, Decimal]:
        """Offsets advance credit against current bill [BR-32]."""
        offset = min(self.advance_credit, bill_amount)
        self.advance_credit -= offset
        net_payable = bill_amount - offset
        return offset, net_payable

    def apply_payment(self, amount: Decimal) -> Decimal:
        """
        Applies a payment amount against oldest unpaid bills and penalties.
        Returns any surplus credit.
        """
        rem = quantize_money(amount)

        # 1. Clear penalties
        if self.unpaid_penalties > Decimal("0.00"):
            p_alloc = min(rem, self.unpaid_penalties)
            self.unpaid_penalties -= p_alloc
            rem -= p_alloc

        # 2. Clear interest
        if self.unpaid_interest > Decimal("0.00"):
            i_alloc = min(rem, self.unpaid_interest)
            self.unpaid_interest -= i_alloc
            rem -= i_alloc

        # 3. Clear oldest bills FIFO
        for b in sorted(self.bills, key=lambda x: x.billing_period):
            if rem <= Decimal("0.00"):
                break
            if b.unpaid_balance > Decimal("0.00"):
                alloc = min(rem, b.unpaid_balance)
                b.unpaid_balance -= alloc
                rem -= alloc
                if b.unpaid_balance <= Decimal("0.00"):
                    b.status = "PAID"

        # 4. Surplus becomes advance credit
        if rem > Decimal("0.00"):
            self.advance_credit += rem

        return rem

    def calculate_interest(self, as_of_date: date) -> Decimal:
        """
        Computes 1.5% interest on overdue balances past due_date [BR-31].
        """
        monthly_interest = Decimal("0.00")
        for b in self.bills:
            if b.unpaid_balance > Decimal("0.00") and as_of_date > b.due_date:
                # 1.5% on overdue principal
                interest = quantize_money(b.unpaid_balance * INTEREST_RATE_MONTHLY)
                monthly_interest += interest
                b.accrued_interest += interest

        self.unpaid_interest += monthly_interest
        return quantize_money(monthly_interest)

    def get_aging(self, as_of_date: date, current_period: str) -> ArrearsAgingRecord:
        """
        Partitions unpaid balance into aging buckets [BR-30]:
        - current: active billing cycle
        - arrears_30: 31-60 days
        - arrears_60: 61-90 days
        - arrears_90_plus: >90 days
        """
        current_month_due = Decimal("0.00")
        arr_30 = Decimal("0.00")
        arr_60 = Decimal("0.00")
        arr_90 = Decimal("0.00")

        for b in self.bills:
            if b.unpaid_balance <= Decimal("0.00"):
                continue

            # If it's the current billing cycle
            if b.billing_period == current_period:
                current_month_due += b.unpaid_balance
            else:
                days_overdue = (as_of_date - b.due_date).days
                if days_overdue <= 30:
                    arr_30 += b.unpaid_balance
                elif days_overdue <= 60:
                    arr_60 += b.unpaid_balance
                else:
                    arr_90 += b.unpaid_balance

        total_arrears = quantize_money(arr_30 + arr_60 + arr_90)
        net_balance = quantize_money(current_month_due + total_arrears + self.unpaid_interest - self.advance_credit)

        return ArrearsAgingRecord(
            connection_id=self.connection_id,
            as_of_date=as_of_date,
            current_month_due=quantize_money(current_month_due),
            arrears_30_days=quantize_money(arr_30),
            arrears_60_days=quantize_money(arr_60),
            arrears_90_plus_days=quantize_money(arr_90),
            total_arrears=total_arrears,
            interest_accrued=quantize_money(self.unpaid_interest),
            net_balance=quantize_money(max(Decimal("0.00"), net_balance)),
        )

    def get_total_arrears(self, current_period: str) -> Decimal:
        """Returns sum of all unpaid balances prior to current period."""
        total = Decimal("0.00")
        for b in self.bills:
            if b.billing_period < current_period and b.unpaid_balance > Decimal("0.00"):
                total += b.unpaid_balance
        return quantize_money(total)

    def get_consecutive_unpaid_months(self, current_period: str) -> int:
        """Count consecutive past billing periods that remain unpaid."""
        unpaid_count = 0
        past_bills = sorted(
            [b for b in self.bills if b.billing_period < current_period],
            key=lambda x: x.billing_period,
            reverse=True,
        )
        for b in past_bills:
            if b.unpaid_balance > Decimal("0.00"):
                unpaid_count += 1
            else:
                break
        return unpaid_count
