"""Administrative command processor engine [BR-37..BR-38]."""

from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from ..domain.enums import CommandAction, SupplyStatus
from ..domain.models import AuditEntry, CommandRecord, Connection, quantize_money
from ..connections.service import ConnectionService
from ..accounts.ledger import AccountLedger


class CommandProcessor:
    """Processes administrative commands from commands.csv and maintains audit log."""

    def __init__(self, connection_service: ConnectionService):
        self.conn_service = connection_service

    def process_command(
        self,
        cmd: CommandRecord,
        ledger: Optional[AccountLedger] = None,
        log_id: Optional[str] = None,
    ) -> AuditEntry:
        """Executes a single administrative command and returns an AuditEntry."""
        effective_log_id = log_id or f"AUD-{cmd.command_id}"
        now = datetime.combine(cmd.command_date, datetime.min.time())
        conn_id = cmd.connection_id
        action = cmd.action

        debit = Decimal("0.00")
        credit = Decimal("0.00")
        balance_after = Decimal("0.00")

        if action == CommandAction.INSPECT_METER:
            desc = f"Administrative meter inspection dispatched. Notes: {cmd.remarks or 'Routine inspection'}"
            if ledger:
                aging = ledger.get_aging(cmd.command_date, cmd.command_date.strftime("%Y-%m"))
                balance_after = aging.net_balance

        elif action == CommandAction.REPLACE_METER:
            old_final = cmd.parameter_1 or "0.00"
            new_initial = cmd.parameter_2 or "0.00"
            desc = f"Meter replaced. Old final: {old_final} kL, New initial: {new_initial} kL. {cmd.remarks}"
            if ledger:
                aging = ledger.get_aging(cmd.command_date, cmd.command_date.strftime("%Y-%m"))
                balance_after = aging.net_balance

        elif action == CommandAction.WAIVE_PENALTY:
            waive_amt = Decimal(cmd.parameter_1) if cmd.parameter_1 else Decimal("0.00")
            credit = quantize_money(waive_amt)
            if ledger:
                if ledger.unpaid_penalties >= credit:
                    ledger.unpaid_penalties -= credit
                else:
                    rem = credit - ledger.unpaid_penalties
                    ledger.unpaid_penalties = Decimal("0.00")
                    if ledger.unpaid_interest >= rem:
                        ledger.unpaid_interest -= rem
                aging = ledger.get_aging(cmd.command_date, cmd.command_date.strftime("%Y-%m"))
                balance_after = aging.net_balance
            desc = f"Penalty/Interest waiver of ₹{credit:.2f} granted. Reason: {cmd.remarks}"

        elif action == CommandAction.ADJUST_BILL:
            # param_1: amount, param_2: CREDIT or DEBIT
            amt = Decimal(cmd.parameter_1) if cmd.parameter_1 else Decimal("0.00")
            adj_type = (cmd.parameter_2 or "CREDIT").upper()
            if adj_type == "CREDIT":
                credit = quantize_money(amt)
                if ledger:
                    ledger.advance_credit += credit
                    aging = ledger.get_aging(cmd.command_date, cmd.command_date.strftime("%Y-%m"))
                    balance_after = aging.net_balance
                desc = f"Discretionary account credit of ₹{credit:.2f} applied. Reason: {cmd.remarks}"
            else:
                debit = quantize_money(amt)
                if ledger:
                    aging = ledger.get_aging(cmd.command_date, cmd.command_date.strftime("%Y-%m"))
                    balance_after = aging.net_balance + debit
                desc = f"Discretionary account debit of ₹{debit:.2f} applied. Reason: {cmd.remarks}"

        elif action == CommandAction.FORCE_DISCONNECT:
            try:
                self.conn_service.update_status(conn_id, SupplyStatus.DISCONNECTED)
            except Exception:
                pass
            desc = f"Administrative mandatory supply disconnection enforced. Reason: {cmd.remarks}"
            if ledger:
                aging = ledger.get_aging(cmd.command_date, cmd.command_date.strftime("%Y-%m"))
                balance_after = aging.net_balance

        elif action == CommandAction.FORCE_RECONNECT:
            try:
                self.conn_service.update_status(conn_id, SupplyStatus.ACTIVE)
            except Exception:
                pass
            desc = f"Administrative mandatory supply reconnection authorized. Reason: {cmd.remarks}"
            if ledger:
                aging = ledger.get_aging(cmd.command_date, cmd.command_date.strftime("%Y-%m"))
                balance_after = aging.net_balance

        else:
            desc = f"Executed command {action.value}. {cmd.remarks}"

        return AuditEntry(
            log_id=effective_log_id,
            timestamp=now,
            connection_id=conn_id,
            event_type=action.value,
            authorized_by="ADMIN_OPERATOR",
            description=desc,
            debit_amount=debit,
            credit_amount=credit,
            balance_after=balance_after,
        )

