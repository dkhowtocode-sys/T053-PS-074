"""Unit tests for Payments and Accounts Engine [BR-29..BR-32]."""

import unittest
from datetime import date
from decimal import Decimal

from water_billing.domain.enums import PaymentMode
from water_billing.domain.models import Payment
from water_billing.payments.allocator import PaymentAllocator, OutstandingBalanceState
from water_billing.accounts.ledger import AccountLedger, BillLedgerItem


class TestPaymentsAndAccounts(unittest.TestCase):
    def test_br29_strict_fifo_payment_hierarchy(self):
        """BR-29: Payment priority: Penalties -> Interest -> Arrears -> Current -> Advance."""
        # Consumer owes: 500 penalty, 200 interest, 1000 arrears, 800 current = 2500 total
        state = OutstandingBalanceState(
            unpaid_penalties=Decimal("500.00"),
            unpaid_interest=Decimal("200.00"),
            unpaid_arrears=Decimal("1000.00"),
            unpaid_current=Decimal("800.00"),
        )
        # Payment of 1200
        pay = Payment(
            payment_id="PAY-T01",
            connection_id="CONN-PAY",
            payment_date=date(2026, 2, 10),
            amount=Decimal("1200.00"),
            payment_mode=PaymentMode.ONLINE,
        )
        allocation, remaining = PaymentAllocator.allocate(pay, state, "COL-001")

        # 500 to penalties (rem 700)
        self.assertEqual(allocation.allocated_penalties, Decimal("500.00"))
        # 200 to interest (rem 500)
        self.assertEqual(allocation.allocated_interest, Decimal("200.00"))
        # 500 to arrears (rem 0)
        self.assertEqual(allocation.allocated_arrears, Decimal("500.00"))
        # 0 to current
        self.assertEqual(allocation.allocated_current, Decimal("0.00"))
        # 0 advance
        self.assertEqual(allocation.advance_credit, Decimal("0.00"))

        # Remaining state:
        self.assertEqual(remaining.unpaid_penalties, Decimal("0.00"))
        self.assertEqual(remaining.unpaid_interest, Decimal("0.00"))
        self.assertEqual(remaining.unpaid_arrears, Decimal("500.00"))
        self.assertEqual(remaining.unpaid_current, Decimal("800.00"))

    def test_br29_surplus_stored_as_advance_credit(self):
        """BR-29: Excess payment surplus stored as advance credit."""
        state = OutstandingBalanceState(
            unpaid_penalties=Decimal("0.00"),
            unpaid_interest=Decimal("0.00"),
            unpaid_arrears=Decimal("100.00"),
            unpaid_current=Decimal("200.00"),
        )
        # Total due = 300, payment = 500
        pay = Payment(
            payment_id="PAY-T02",
            connection_id="CONN-PAY",
            payment_date=date(2026, 2, 10),
            amount=Decimal("500.00"),
            payment_mode=PaymentMode.UPI,
        )
        allocation, remaining = PaymentAllocator.allocate(pay, state, "COL-002")
        self.assertEqual(allocation.allocated_arrears, Decimal("100.00"))
        self.assertEqual(allocation.allocated_current, Decimal("200.00"))
        self.assertEqual(allocation.advance_credit, Decimal("200.00"))

    def test_br30_arrears_aging_buckets(self):
        """BR-30: Segregation into current, 30, 60, and 90+ day aging buckets."""
        ledger = AccountLedger("CONN-AGE")
        # Bill 1: 95 days ago
        ledger.bills.append(BillLedgerItem(
            bill_id="B1",
            billing_period="2025-10",
            bill_date=date(2025, 10, 1),
            due_date=date(2025, 10, 16),
            current_charges=Decimal("1000.00"),
            unpaid_balance=Decimal("1000.00"),
        ))
        # Bill 2: 45 days ago
        ledger.bills.append(BillLedgerItem(
            bill_id="B2",
            billing_period="2025-12",
            bill_date=date(2025, 12, 1),
            due_date=date(2025, 12, 16),
            current_charges=Decimal("500.00"),
            unpaid_balance=Decimal("500.00"),
        ))
        # Bill 3: Current active cycle
        ledger.bills.append(BillLedgerItem(
            bill_id="B3",
            billing_period="2026-01",
            bill_date=date(2026, 1, 15),
            due_date=date(2026, 1, 30),
            current_charges=Decimal("300.00"),
            unpaid_balance=Decimal("300.00"),
        ))

        as_of = date(2026, 1, 31)
        aging = ledger.get_aging(as_of, current_period="2026-01")
        self.assertEqual(aging.current_month_due, Decimal("300.00"))
        self.assertEqual(aging.arrears_60_days, Decimal("500.00"))
        self.assertEqual(aging.arrears_90_plus_days, Decimal("1000.00"))
        self.assertEqual(aging.total_arrears, Decimal("1500.00"))

    def test_br31_delayed_payment_interest_accrual(self):
        """BR-31: 1.5% interest on overdue balances past due date."""
        ledger = AccountLedger("CONN-INT")
        ledger.bills.append(BillLedgerItem(
            bill_id="B-INT",
            billing_period="2025-12",
            bill_date=date(2025, 12, 1),
            due_date=date(2025, 12, 16),
            current_charges=Decimal("1000.00"),
            unpaid_balance=Decimal("1000.00"),
        ))
        # As of Jan 31, 2026 (> due_date of Dec 16)
        interest = ledger.calculate_interest(date(2026, 1, 31))
        # 1.5% of 1000.00 = 15.00
        self.assertEqual(interest, Decimal("15.00"))


if __name__ == "__main__":
    unittest.main()

