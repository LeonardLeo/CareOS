"""Offline arithmetic review of explicitly synthetic financial fixtures.

No ORM, API, payer rules, payment gateway, clinical records or claim updates.
The result is a discrepancy inventory, not an approved balance or payment.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Literal, Protocol, TypeVar

MAX_ROWS = 5000
MAX_CENTS = 999_999_999_999


def _reference(value: str) -> None:
    if (
        type(value) is not str
        or not 5 <= len(value) <= 80
        or not value.startswith("SYN-")
        or not value.isascii()
        or not all(char.isalnum() or char in "-_" for char in value)
    ):
        raise ValueError("Use only bounded synthetic identifiers beginning SYN-")


def _cents(value: int, *, signed: bool = False) -> None:
    if type(value) is not int or not (-MAX_CENTS if signed else 0) <= value <= MAX_CENTS:
        raise ValueError("Amounts must be bounded integer cents; no floats or implicit rounding")


@dataclass(frozen=True, slots=True)
class Charge:
    reference: str
    cents: int

    def __post_init__(self) -> None:
        _reference(self.reference)
        _cents(self.cents)


@dataclass(frozen=True, slots=True)
class Deposit:
    reference: str
    net_cents: int

    def __post_init__(self) -> None:
        _reference(self.reference)
        _cents(self.net_cents, signed=True)


@dataclass(frozen=True, slots=True)
class Allocation:
    reference: str
    charge_reference: str
    deposit_reference: str
    kind: Literal["payment", "adjustment", "reversal"]
    cents: int
    reverses: str | None = None

    def __post_init__(self) -> None:
        for value in (self.reference, self.charge_reference, self.deposit_reference):
            _reference(value)
        _cents(self.cents)
        if self.cents == 0:
            raise ValueError("Allocation must be positive")
        if type(self.kind) is not str or self.kind not in {"payment", "adjustment", "reversal"}:
            raise ValueError("Unsupported synthetic allocation kind")
        if self.kind == "reversal":
            if self.reverses is None or self.reverses == self.reference:
                raise ValueError("A reversal requires a different original payment reference")
            _reference(self.reverses)
        elif self.reverses is not None:
            raise ValueError("Only a reversal may name an original payment")


@dataclass(frozen=True, order=True, slots=True)
class Finding:
    code: str
    reference: str


@dataclass(frozen=True, slots=True)
class ChargeReview:
    reference: str
    charged_cents: int
    net_payment_cents: int
    reported_adjustment_cents: int
    arithmetic_residual_cents: int


@dataclass(frozen=True, slots=True)
class DepositReview:
    reference: str
    reported_cash_cents: int
    allocated_cash_cents: int
    difference_cents: int


@dataclass(frozen=True, slots=True)
class Review:
    charges: tuple[ChargeReview, ...]
    deposits: tuple[DepositReview, ...]
    findings: tuple[Finding, ...]
    excluded_allocation_references: tuple[str, ...]
    synthetic_only: bool = field(default=True, init=False)
    currency: str = field(default="USD", init=False)
    payment_authorized: bool = field(default=False, init=False)
    payer_rules_validated: bool = field(default=False, init=False)

    @property
    def arithmetic_balanced(self) -> bool:
        return not self.findings


class _Referenced(Protocol):
    @property
    def reference(self) -> str: ...


T = TypeVar("T", bound=_Referenced)


def _unique(rows: tuple[T, ...], category: str, findings: set[Finding]) -> dict[str, T]:
    """Identical duplicates remain review findings; conflicting groups contribute nothing."""
    groups: dict[str, list[T]] = defaultdict(list)
    for row in rows:
        groups[row.reference].append(row)
    result: dict[str, T] = {}
    for reference, group in groups.items():
        if len(group) > 1:
            if any(row != group[0] for row in group[1:]):
                findings.add(Finding(f"conflicting_{category}", reference))
                continue
            findings.add(Finding(f"duplicate_{category}", reference))
        result[reference] = group[0]
    return result


def reconcile(
    charges: tuple[Charge, ...],
    deposits: tuple[Deposit, ...],
    allocations: tuple[Allocation, ...],
) -> Review:
    if not all(type(rows) is tuple for rows in (charges, deposits, allocations)):
        raise ValueError("Use tuples of the declared synthetic row types")
    if not charges or not deposits or len(charges) + len(deposits) + len(allocations) > MAX_ROWS:
        raise ValueError("Provide synthetic charges and deposits within the total row limit")
    for rows, expected in ((charges, Charge), (deposits, Deposit), (allocations, Allocation)):
        if any(type(row) is not expected for row in rows):
            raise ValueError("Use tuples of the declared synthetic row types")
        # Recheck constructor invariants at the arithmetic boundary. Frozen
        # dataclasses can still be populated without calling their constructors.
        for row in rows:
            try:
                row.__post_init__()
            except AttributeError as exc:
                raise ValueError("Incomplete synthetic row") from exc
    findings: set[Finding] = set()
    charge_map = _unique(charges, "charge", findings)
    deposit_map = _unique(deposits, "deposit", findings)
    allocation_map = _unique(allocations, "allocation", findings)
    excluded = {row.reference for row in allocations} - allocation_map.keys()
    valid: dict[str, Allocation] = {}
    for reference, row in allocation_map.items():
        if row.charge_reference not in charge_map:
            findings.add(Finding("unknown_or_conflicting_charge", reference))
            excluded.add(reference)
        if row.deposit_reference not in deposit_map:
            findings.add(Finding("unknown_or_conflicting_deposit", reference))
            excluded.add(reference)
        if reference not in excluded:
            valid[reference] = row

    # A reversal references an original valid payment, not a reversal or adjustment.
    # Reject every competing reversal of one payment, rather than select one by order.
    # Use raw claims to reversal identity, before filtering unusable rows. Otherwise a
    # competing reference with a bad deposit (or conflicting duplicate) disappears and
    # incorrectly permits the remaining contender. Exact duplicates are one contender.
    reversals: dict[str, set[str]] = defaultdict(set)
    for row in allocations:
        if row.kind == "reversal" and row.reverses is not None:
            reversals[row.reverses].add(row.reference)
    for contenders in reversals.values():
        if len(contenders) > 1:
            for reference in contenders:
                findings.add(Finding("competing_reversals", reference))
                excluded.add(reference)
    for reference, row in valid.items():
        if row.kind != "reversal":
            continue
        original = valid.get(row.reverses or "")
        if (
            original is None
            or original.kind != "payment"
            or original.charge_reference != row.charge_reference
            or original.cents != row.cents
        ):
            findings.add(Finding("invalid_full_reversal", reference))
            excluded.add(reference)

    cash: Counter[str] = Counter()
    payments: Counter[str] = Counter()
    adjustments: Counter[str] = Counter()
    for reference, row in valid.items():
        if reference in excluded:
            continue
        if row.kind == "adjustment":
            adjustments[row.charge_reference] += row.cents
        else:
            amount = -row.cents if row.kind == "reversal" else row.cents
            cash[row.deposit_reference] += amount
            payments[row.charge_reference] += amount

    charge_reviews = []
    for reference, charge in sorted(charge_map.items()):
        net = payments[reference]
        adjustment = adjustments[reference]
        residual = charge.cents - net - adjustment
        if residual:
            findings.add(Finding("nonzero_charge_residual", reference))
        if net < 0 or residual < 0:
            findings.add(Finding("negative_arithmetic_balance", reference))
        charge_reviews.append(ChargeReview(reference, charge.cents, net, adjustment, residual))
    deposit_reviews = []
    for reference, deposit in sorted(deposit_map.items()):
        allocated = cash[reference]
        difference = deposit.net_cents - allocated
        if difference:
            findings.add(Finding("cash_allocation_difference", reference))
        deposit_reviews.append(DepositReview(reference, deposit.net_cents, allocated, difference))

    return Review(
        tuple(charge_reviews),
        tuple(deposit_reviews),
        tuple(sorted(findings)),
        tuple(sorted(excluded)),
    )
