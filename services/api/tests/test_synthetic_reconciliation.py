"""Financial arithmetic fixtures; no real claims or payer assumptions."""

from itertools import permutations

import pytest

from careos.modules.billing.synthetic_reconciliation import (
    Allocation,
    Charge,
    Deposit,
    reconcile,
)


def _payment(reference="SYN-P1", cents=8000):
    return Allocation(reference, "SYN-C1", "SYN-D1", "payment", cents)


def _review(*allocations):
    return reconcile((Charge("SYN-C1", 10000),), (Deposit("SYN-D1", 8000),), allocations)


def _codes(result):
    return {finding.code for finding in result.findings}


def test_balanced_arithmetic_does_not_authorize_payment() -> None:
    result = _review(
        _payment(),
        Allocation("SYN-A1", "SYN-C1", "SYN-D1", "adjustment", 2000),
    )
    assert result.arithmetic_balanced
    assert result.charges[0].arithmetic_residual_cents == 0
    assert result.deposits[0].difference_cents == 0
    assert result.synthetic_only
    assert not result.payment_authorized
    assert not result.payer_rules_validated


def test_partial_payment_and_unallocated_cash_are_distinct() -> None:
    result = _review(_payment(cents=3000))
    assert result.charges[0].arithmetic_residual_cents == 7000
    assert result.deposits[0].difference_cents == 5000
    assert _codes(result) == {"nonzero_charge_residual", "cash_allocation_difference"}


def test_identical_duplicate_is_counted_once_but_held_for_review() -> None:
    result = _review(_payment(), _payment())
    assert result.charges[0].net_payment_cents == 8000
    assert result.deposits[0].allocated_cash_cents == 8000
    assert "duplicate_allocation" in _codes(result)
    assert not result.arithmetic_balanced


def test_conflicting_duplicate_is_excluded_not_resolved_by_input_order() -> None:
    rows = (_payment(), _payment(cents=4000))
    first = _review(*rows)
    assert first == _review(*reversed(rows))
    assert first.charges[0].net_payment_cents == 0
    assert first.excluded_allocation_references == ("SYN-P1",)
    assert "conflicting_allocation" in _codes(first)


def test_full_reversal_matches_original_and_is_order_independent() -> None:
    rows = (
        _payment(),
        Allocation("SYN-R1", "SYN-C1", "SYN-D2", "reversal", 8000, "SYN-P1"),
        Allocation("SYN-P2", "SYN-C1", "SYN-D3", "payment", 10000),
    )
    charges = (Charge("SYN-C1", 10000),)
    deposits = (Deposit("SYN-D1", 8000), Deposit("SYN-D2", -8000), Deposit("SYN-D3", 10000))
    result = reconcile(charges, deposits, rows)
    assert result.arithmetic_balanced
    assert result.charges[0].net_payment_cents == 10000
    for order in permutations(rows):
        assert reconcile(charges, tuple(reversed(deposits)), order) == result


@pytest.mark.parametrize("original", ["SYN-MISSING", "SYN-P1"])
def test_missing_or_partial_reversal_is_not_applied(original: str) -> None:
    result = _review(
        _payment(),
        Allocation("SYN-R1", "SYN-C1", "SYN-D1", "reversal", 1000, original),
    )
    assert "invalid_full_reversal" in _codes(result)
    assert result.charges[0].net_payment_cents == 8000
    assert result.excluded_allocation_references == ("SYN-R1",)


def test_competing_reversals_are_both_excluded() -> None:
    result = _review(
        _payment(),
        Allocation("SYN-R1", "SYN-C1", "SYN-D1", "reversal", 8000, "SYN-P1"),
        Allocation("SYN-R2", "SYN-C1", "SYN-D1", "reversal", 8000, "SYN-P1"),
    )
    assert result.excluded_allocation_references == ("SYN-R1", "SYN-R2")
    assert result.charges[0].net_payment_cents == 8000


def test_unknown_references_do_not_contribute_to_cash_or_charge_totals() -> None:
    result = _review(
        Allocation("SYN-P1", "SYN-MISSING", "SYN-D1", "payment", 8000),
        Allocation("SYN-P2", "SYN-C1", "SYN-MISSING", "payment", 8000),
    )
    assert result.charges[0].net_payment_cents == 0
    assert result.deposits[0].allocated_cash_cents == 0
    assert result.excluded_allocation_references == ("SYN-P1", "SYN-P2")


def test_conflicting_charge_and_deposit_groups_are_not_used() -> None:
    result = reconcile(
        (Charge("SYN-C1", 10000), Charge("SYN-C1", 9000)),
        (Deposit("SYN-D1", 8000), Deposit("SYN-D1", 7000)),
        (_payment(),),
    )
    assert not result.charges and not result.deposits
    assert result.excluded_allocation_references == ("SYN-P1",)
    assert {"conflicting_charge", "conflicting_deposit"} <= _codes(result)


def test_overpayment_is_visible_not_clamped_to_zero() -> None:
    result = _review(_payment(cents=11000))
    assert result.charges[0].arithmetic_residual_cents == -1000
    assert "negative_arithmetic_balance" in _codes(result)


@pytest.mark.parametrize("amount", [-1, True, 1.2, float("nan"), 10**15])
def test_invalid_amounts_rejected(amount) -> None:
    with pytest.raises(ValueError):
        Charge("SYN-C1", amount)


@pytest.mark.parametrize("reference", ["actual-record", "SYN-../x", "SYN-", "SYN-" + "x" * 80])
def test_only_synthetic_identifiers_accepted(reference: str) -> None:
    with pytest.raises(ValueError):
        Charge(reference, 100)


def test_empty_or_oversized_fixture_refused() -> None:
    with pytest.raises(ValueError):
        reconcile((), (), ())
    with pytest.raises(ValueError):
        reconcile((Charge("SYN-C1", 100),) * 5000, (Deposit("SYN-D1", 100),), ())
