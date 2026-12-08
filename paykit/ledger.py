"""A minimal double-entry ledger.

Every transaction must balance to zero per currency, and posting the same
transaction id twice is a no-op, so retries can never double-book money.
"""
from collections import defaultdict
from dataclasses import dataclass


class LedgerError(Exception):
    """The ledger refused a transaction."""


@dataclass(frozen=True)
class Entry:
    account: str
    amount: int  # minor units: positive = debit, negative = credit
    currency: str


@dataclass(frozen=True)
class Transaction:
    tx_id: str
    reference: str  # usually the payment id
    entries: tuple


class Ledger:
    def __init__(self):
        self._transactions: dict[str, Transaction] = {}
        self._balances: dict[tuple, int] = defaultdict(int)

    def post(self, tx_id: str, reference: str, entries: list) -> Transaction:
        """Post a balanced transaction. Re-posting the same tx_id is idempotent."""
        entries = tuple(entries)
        existing = self._transactions.get(tx_id)
        if existing is not None:
            if existing.entries != entries or existing.reference != reference:
                raise LedgerError(f"{tx_id} was already posted with different entries")
            return existing

        if len(entries) < 2:
            raise LedgerError("A transaction needs at least two entries")
        totals: dict[str, int] = defaultdict(int)
        for entry in entries:
            if not isinstance(entry.amount, int) or entry.amount == 0:
                raise LedgerError("Entry amounts must be non-zero integers in minor units")
            totals[entry.currency] += entry.amount
        unbalanced = {cur: total for cur, total in totals.items() if total != 0}
        if unbalanced:
            raise LedgerError(f"{tx_id} does not balance: {unbalanced}")

        tx = Transaction(tx_id, reference, entries)
        self._transactions[tx_id] = tx
        for entry in entries:
            self._balances[(entry.account, entry.currency)] += entry.amount
        return tx

    def balance(self, account: str, currency: str) -> int:
        return self._balances.get((account, currency), 0)

    def transactions(self) -> list:
        return list(self._transactions.values())

    def net_by_reference(self, account: str) -> dict:
        """Net movement on one account per reference: {reference: (amount, currency)}.

        References whose movements cancel out (for example a captured and
        fully refunded payment) are left out.
        """
        net: dict[tuple, int] = defaultdict(int)
        for tx in self._transactions.values():
            for entry in tx.entries:
                if entry.account == account:
                    net[(tx.reference, entry.currency)] += entry.amount
        return {ref: (amount, cur) for (ref, cur), amount in net.items() if amount != 0}

    def is_balanced(self) -> bool:
        """Sum of all balances per currency must be zero (trial balance)."""
        totals: dict[str, int] = defaultdict(int)
        for (_, currency), amount in self._balances.items():
            totals[currency] += amount
        return all(total == 0 for total in totals.values())
