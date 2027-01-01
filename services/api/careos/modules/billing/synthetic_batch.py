"""Deterministic, offline reports for the synthetic reconciliation lab.

Fingerprints identify fixture content, not real-world source authenticity.
Never supply patient, remittance, bank, payroll or other operational records.
"""

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from typing import Literal

from careos.modules.billing.synthetic_reconciliation import (
    MAX_ROWS,
    Allocation,
    Charge,
    Deposit,
    Review,
    _reference,
    reconcile,
)

# Keep the input fingerprint contract stable across report presentation revisions.
INPUT_VERSION = "careos.synthetic-reconciliation.v1"
REPORT_VERSION = "careos.synthetic-reconciliation.v2"
MAX_REPORT_BYTES = 8 * 1024 * 1024
Row = Charge | Deposit | Allocation
Category = Literal["charge", "deposit", "allocation"]
Disposition = Literal["included", "deduplicated", "excluded"]


def _canonical(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _is_sha256(value: object) -> bool:
    if type(value) is not str:
        return False
    return len(value) == 64 and all(char in "0123456789abcdef" for char in value)


@dataclass(frozen=True, slots=True)
class RowVariant:
    sha256: str
    occurrences: int
    row: Row


@dataclass(frozen=True, slots=True)
class RowGroup:
    category: Category
    reference: str
    variants: tuple[RowVariant, ...]
    disposition: Disposition
    input_rows: int
    included_rows: int
    duplicate_rows: int
    excluded_rows: int
    finding_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RowCounts:
    input_rows: int
    included_rows: int
    duplicate_rows: int
    excluded_rows: int


@dataclass(frozen=True, slots=True)
class Totals:
    included_charge_cents: int
    reported_deposit_cents: int
    gross_payment_cents: int
    full_reversal_cents: int
    reported_adjustment_cents: int
    net_payment_cents: int
    charge_residual_cents: int
    cash_difference_cents: int


@dataclass(frozen=True, slots=True)
class DiscrepancySummary:
    """Signed differences cannot cancel their individual magnitude."""

    positive_cents: int
    negative_magnitude_cents: int
    absolute_cents: int
    affected_records: int


def _discrepancy(values: tuple[int, ...]) -> DiscrepancySummary:
    positive = sum(value for value in values if value > 0)
    negative = -sum(value for value in values if value < 0)
    return DiscrepancySummary(
        positive, negative, positive + negative, sum(value != 0 for value in values)
    )


@dataclass(frozen=True, slots=True)
class BatchReport:
    fixture_reference: str
    input_sha256: str
    rows: tuple[RowGroup, ...]
    counts: RowCounts
    totals: Totals
    finding_counts: tuple[tuple[str, int], ...]
    review: Review
    charge_discrepancies: DiscrepancySummary
    deposit_discrepancies: DiscrepancySummary
    has_findings: bool
    schema_version: str = field(default=REPORT_VERSION, init=False)
    synthetic_only: bool = field(default=True, init=False)
    payment_authorized: bool = field(default=False, init=False)
    payer_rules_validated: bool = field(default=False, init=False)

    def to_json(self) -> str:
        """Stable JSON; intentionally excludes timestamps, paths and environment data."""
        return _canonical(asdict(self)).decode("ascii")

    @property
    def report_sha256(self) -> str:
        return hashlib.sha256(self.to_json().encode("ascii")).hexdigest()


def _groups(
    category: Category,
    rows: tuple[Row, ...],
    included: set[str],
    findings: dict[str, set[str]],
) -> tuple[RowGroup, ...]:
    variants: dict[str, Counter[str]] = defaultdict(Counter)
    contents: dict[str, Row] = {}
    for row in rows:
        digest = _digest({"category": category, "row": asdict(row)})
        if digest in contents and contents[digest] != row:
            raise RuntimeError("Synthetic row fingerprint collision")
        contents[digest] = row
        variants[row.reference][digest] += 1
    result = []
    for reference, group in sorted(variants.items()):
        count = sum(group.values())
        disposition: Disposition
        if reference not in included:
            disposition = "excluded"
        elif count > 1:
            disposition = "deduplicated"
        else:
            disposition = "included"
        accepted = int(reference in included)
        result.append(
            RowGroup(
                category,
                reference,
                tuple(
                    RowVariant(digest, n, contents[digest]) for digest, n in sorted(group.items())
                ),
                disposition,
                count,
                accepted,
                count - accepted if accepted else 0,
                count if not accepted else 0,
                tuple(sorted(findings.get(reference, set()))),
            )
        )
    return tuple(result)


# Codes are scoped to the entity on which reconcile emitted them. Never conflate
# references shared by different row categories.
_CHARGE_CODES = {
    "duplicate_charge",
    "conflicting_charge",
    "nonzero_charge_residual",
    "negative_arithmetic_balance",
}
_DEPOSIT_CODES = {"duplicate_deposit", "conflicting_deposit", "cash_allocation_difference"}
_ALLOCATION_CODES = {
    "duplicate_allocation",
    "conflicting_allocation",
    "unknown_or_conflicting_charge",
    "unknown_or_conflicting_deposit",
    "invalid_full_reversal",
    "competing_reversals",
}


def build_batch_report(
    fixture_reference: str,
    charges: tuple[Charge, ...],
    deposits: tuple[Deposit, ...],
    allocations: tuple[Allocation, ...],
) -> BatchReport:
    """Review one bounded fixture, including all excluded and duplicate input rows."""
    _reference(fixture_reference)
    review = reconcile(charges, deposits, allocations)
    findings: dict[Category, dict[str, set[str]]] = {
        "charge": defaultdict(set),
        "deposit": defaultdict(set),
        "allocation": defaultdict(set),
    }
    for finding in review.findings:
        category: Category
        if finding.code in _CHARGE_CODES:
            category = "charge"
        elif finding.code in _DEPOSIT_CODES:
            category = "deposit"
        elif finding.code in _ALLOCATION_CODES:
            category = "allocation"
        else:
            raise RuntimeError("Unclassified reconciliation finding")
        findings[category][finding.reference].add(finding.code)
    included = {row.reference for row in allocations} - set(review.excluded_allocation_references)
    groups = (
        *_groups("charge", charges, {row.reference for row in review.charges}, findings["charge"]),
        *_groups(
            "deposit", deposits, {row.reference for row in review.deposits}, findings["deposit"]
        ),
        *_groups("allocation", allocations, included, findings["allocation"]),
    )
    counts = RowCounts(
        sum(row.input_rows for row in groups),
        sum(row.included_rows for row in groups),
        sum(row.duplicate_rows for row in groups),
        sum(row.excluded_rows for row in groups),
    )
    # Preserve duplicate multiplicity in the input digest, independent of order.
    input_sha256 = _digest(
        {
            "schema_version": INPUT_VERSION,
            "rows": [
                [
                    row.category,
                    row.reference,
                    [{"sha256": v.sha256, "occurrences": v.occurrences} for v in row.variants],
                ]
                for row in groups
            ],
        }
    )
    accepted = {row.reference: row for row in allocations if row.reference in included}
    cents: Counter[str] = Counter()
    for row in accepted.values():
        cents[row.kind] += row.cents
    totals = Totals(
        sum(row.charged_cents for row in review.charges),
        sum(row.reported_cash_cents for row in review.deposits),
        cents["payment"],
        cents["reversal"],
        cents["adjustment"],
        sum(row.net_payment_cents for row in review.charges),
        sum(row.arithmetic_residual_cents for row in review.charges),
        sum(row.difference_cents for row in review.deposits),
    )
    charge_components = (
        totals.net_payment_cents + totals.reported_adjustment_cents + totals.charge_residual_cents
    )
    if (
        counts.input_rows != len(charges) + len(deposits) + len(allocations)
        or counts.input_rows != counts.included_rows + counts.duplicate_rows + counts.excluded_rows
        or totals.net_payment_cents != totals.gross_payment_cents - totals.full_reversal_cents
        or totals.net_payment_cents != sum(row.allocated_cash_cents for row in review.deposits)
        or totals.reported_adjustment_cents
        != sum(row.reported_adjustment_cents for row in review.charges)
        or totals.included_charge_cents != charge_components
        or totals.reported_deposit_cents != totals.net_payment_cents + totals.cash_difference_cents
    ):
        raise RuntimeError("Synthetic report conservation check failed")
    return BatchReport(
        fixture_reference,
        input_sha256,
        groups,
        counts,
        totals,
        tuple(sorted(Counter(finding.code for finding in review.findings).items())),
        review,
        _discrepancy(tuple(row.arithmetic_residual_cents for row in review.charges)),
        _discrepancy(tuple(row.difference_cents for row in review.deposits)),
        bool(review.findings),
    )


def verify_batch_report_json(report_json: str, *, expected_sha256: str | None = None) -> bool:
    """Rebuild canonical v2 evidence from its synthetic row variants.

    Detects inconsistent evidence, not source authenticity. A fabricated but internally
    consistent report can pass without an independently held expected digest. This
    is a bounded offline check, not an operational import or an approval mechanism.
    """
    if type(report_json) is not str or len(report_json) > MAX_REPORT_BYTES:
        return False
    try:
        encoded = report_json.encode("ascii")
        if expected_sha256 is not None and (
            not _is_sha256(expected_sha256)
            or hashlib.sha256(encoded).hexdigest() != expected_sha256
        ):
            return False
        payload = json.loads(report_json)
        if not isinstance(payload, dict) or payload.get("schema_version") != REPORT_VERSION:
            return False
        groups = payload.get("rows")
        if not isinstance(groups, list) or not 1 <= len(groups) <= MAX_ROWS:
            return False
        charges: list[Charge] = []
        deposits: list[Deposit] = []
        allocations: list[Allocation] = []
        count = 0
        for group in groups:
            variants = group["variants"]
            if not isinstance(variants, list) or not 1 <= len(variants) <= MAX_ROWS - count:
                return False
            for variant in variants:
                n = variant["occurrences"]
                if type(n) is not int or not 1 <= n <= MAX_ROWS - count:
                    return False
                row = variant["row"]
                if not isinstance(row, dict):
                    return False
                if group["category"] == "charge":
                    charges.extend([Charge(**row)] * n)
                elif group["category"] == "deposit":
                    deposits.extend([Deposit(**row)] * n)
                elif group["category"] == "allocation":
                    allocations.extend([Allocation(**row)] * n)
                else:
                    return False
                count += n
        rebuilt = build_batch_report(
            payload["fixture_reference"], tuple(charges), tuple(deposits), tuple(allocations)
        )
        # Exact comparison also rejects duplicate keys, extra fields, changed metadata,
        # noncanonical encoding and unauthorised changes to safety flags.
        return rebuilt.to_json() == report_json
    except (KeyError, TypeError, ValueError, RuntimeError, RecursionError):
        return False
