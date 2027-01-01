"""Compare two verified revisions of the same synthetic reconciliation fixture."""

from dataclasses import asdict, dataclass, field
from typing import Literal

from careos.modules.billing.synthetic_batch import (
    BatchReport,
    Category,
    DiscrepancySummary,
    RowGroup,
    Totals,
    _canonical,
    verify_batch_report_json,
)
from careos.modules.billing.synthetic_reconciliation import ChargeReview, DepositReview

Balance = ChargeReview | DepositReview


@dataclass(frozen=True, slots=True)
class GroupChange:
    category: Category
    reference: str
    previous: RowGroup | None
    current: RowGroup | None
    source_changed: bool
    disposition_changed: bool
    findings_changed: bool


@dataclass(frozen=True, slots=True)
class BalanceChange:
    category: Literal["charge", "deposit"]
    reference: str
    previous: Balance | None
    current: Balance | None


@dataclass(frozen=True, slots=True)
class BatchComparison:
    fixture_reference: str
    previous_report_sha256: str
    current_report_sha256: str
    previous_input_sha256: str
    current_input_sha256: str
    previous_totals: Totals
    current_totals: Totals
    previous_charge_discrepancies: DiscrepancySummary
    current_charge_discrepancies: DiscrepancySummary
    previous_deposit_discrepancies: DiscrepancySummary
    current_deposit_discrepancies: DiscrepancySummary
    previous_has_findings: bool
    current_has_findings: bool
    group_changes: tuple[GroupChange, ...]
    balance_changes: tuple[BalanceChange, ...]
    schema_version: str = field(default="careos.synthetic-comparison.v1", init=False)
    synthetic_only: bool = field(default=True, init=False)
    payment_authorized: bool = field(default=False, init=False)
    payer_rules_validated: bool = field(default=False, init=False)

    def to_json(self) -> str:
        return _canonical(asdict(self)).decode("ascii")


def _group_changes(previous: BatchReport, current: BatchReport) -> tuple[GroupChange, ...]:
    old = {(row.category, row.reference): row for row in previous.rows}
    new = {(row.category, row.reference): row for row in current.rows}
    changes = []
    for category, reference in sorted(old.keys() | new.keys()):
        before = old.get((category, reference))
        after = new.get((category, reference))
        if before == after:
            continue
        changes.append(
            GroupChange(
                category,
                reference,
                before,
                after,
                (before.variants if before else ()) != (after.variants if after else ()),
                (before.disposition if before else None) != (after.disposition if after else None),
                (before.finding_codes if before else ()) != (after.finding_codes if after else ()),
            )
        )
    return tuple(changes)


def _balance_changes(
    previous: tuple[Balance, ...],
    current: tuple[Balance, ...],
    category: Literal["charge", "deposit"],
) -> tuple[BalanceChange, ...]:
    old = {row.reference: row for row in previous}
    new = {row.reference: row for row in current}
    return tuple(
        BalanceChange(category, reference, old.get(reference), new.get(reference))
        for reference in sorted(old.keys() | new.keys())
        if old.get(reference) != new.get(reference)
    )


def compare_batch_reports(previous: BatchReport, current: BatchReport) -> BatchComparison:
    """Compare full included balances and source/disposition changes.

    A removed or excluded balance is represented as absent, never as zero or a
    settled obligation. A matching fixture label is a caller convention, not
    proof of continuity, identity, authorisation or a verified correction.
    """
    if previous.fixture_reference != current.fixture_reference:
        raise ValueError("Compare revisions of the same synthetic fixture only")
    for report in (previous, current):
        if not verify_batch_report_json(report.to_json()):
            raise ValueError("Cannot compare inconsistent synthetic evidence")
    return BatchComparison(
        previous.fixture_reference,
        previous.report_sha256,
        current.report_sha256,
        previous.input_sha256,
        current.input_sha256,
        previous.totals,
        current.totals,
        previous.charge_discrepancies,
        current.charge_discrepancies,
        previous.deposit_discrepancies,
        current.deposit_discrepancies,
        previous.has_findings,
        current.has_findings,
        _group_changes(previous, current),
        (
            *_balance_changes(previous.review.charges, current.review.charges, "charge"),
            *_balance_changes(previous.review.deposits, current.review.deposits, "deposit"),
        ),
    )
