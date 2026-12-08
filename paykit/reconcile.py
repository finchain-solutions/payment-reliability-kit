"""Reconciliation: compare what our ledger says with the PSP settlement report."""
import csv
from dataclasses import dataclass, field

from .ledger import Ledger
from .money import format_minor, to_minor


@dataclass
class ReconciliationReport:
    matched: list = field(default_factory=list)
    amount_mismatch: list = field(default_factory=list)  # (payment id, ours, theirs)
    missing_in_psp: list = field(default_factory=list)    # we captured it, PSP did not settle it
    missing_in_ledger: list = field(default_factory=list)  # PSP settled it, we have no record

    @property
    def ok(self) -> bool:
        return not (self.amount_mismatch or self.missing_in_psp or self.missing_in_ledger)

    def summary(self) -> str:
        lines = [f"Matched: {len(self.matched)}"]
        for pid, ours, theirs in self.amount_mismatch:
            lines.append(f"MISMATCH  {pid}: ledger {ours} != PSP {theirs}")
        for pid, ours in self.missing_in_psp:
            lines.append(f"MISSING AT PSP  {pid}: {ours}")
        for pid, theirs in self.missing_in_ledger:
            lines.append(f"MISSING IN LEDGER  {pid}: {theirs}")
        lines.append("Result: OK" if self.ok else "Result: needs attention")
        return "\n".join(lines)


def load_settlement_csv(path) -> dict:
    """Read a PSP report with columns payment_id, amount, currency."""
    rows = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            currency = row["currency"].strip().upper()
            rows[row["payment_id"].strip()] = (to_minor(row["amount"], currency), currency)
    return rows


def reconcile(ledger: Ledger, settlement: dict, account: str = "psp_receivable") -> ReconciliationReport:
    """settlement: {payment_id: (amount in minor units, currency)}."""
    ours = ledger.net_by_reference(account)
    report = ReconciliationReport()
    for pid in sorted(ours.keys() | settlement.keys()):
        mine, theirs = ours.get(pid), settlement.get(pid)
        if theirs is None:
            report.missing_in_psp.append((pid, format_minor(*mine)))
        elif mine is None:
            report.missing_in_ledger.append((pid, format_minor(*theirs)))
        elif mine != theirs:
            report.amount_mismatch.append((pid, format_minor(*mine), format_minor(*theirs)))
        else:
            report.matched.append(pid)
    return report
