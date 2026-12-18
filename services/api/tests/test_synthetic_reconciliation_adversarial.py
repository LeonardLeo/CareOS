"""Adversarial, offline reconciliation regression cases.

These cases deliberately use synthetic identifiers and no application/database services.
"""

import unittest
from itertools import permutations

from careos.modules.billing.synthetic_batch import build_batch_report
from careos.modules.billing.synthetic_reconciliation import (
    Allocation,
    Charge,
    Deposit,
    reconcile,
)


class AdversarialReconciliationTests(unittest.TestCase):
    def test_competing_reversals_with_conflicting_original_are_quarantined(self) -> None:
        charges = (Charge("SYN-C1", 100),)
        deposits = (
            Deposit("SYN-D1", 80),
            Deposit("SYN-D2", -80),
            Deposit("SYN-D3", -80),
        )
        payment = Allocation("SYN-P1", "SYN-C1", "SYN-D1", "payment", 80)
        first = Allocation("SYN-R1", "SYN-C1", "SYN-D2", "reversal", 80, "SYN-P1")
        second = Allocation("SYN-R2", "SYN-C1", "SYN-D3", "reversal", 80, "SYN-P1")
        for order in permutations((payment, first, second)):
            report = build_batch_report("SYN-CASE", charges, deposits, order)
            self.assertEqual(
                report.review.excluded_allocation_references, ("SYN-R1", "SYN-R2")
            )
            self.assertEqual(report.totals.full_reversal_cents, 0)
            self.assertEqual(dict(report.finding_counts)["competing_reversals"], 2)
            self.assertFalse(report.review.arithmetic_balanced)

    def test_conflicting_original_payment_cannot_support_reversal(self) -> None:
        charges = (Charge("SYN-C1", 100),)
        deposits = (Deposit("SYN-D1", 80), Deposit("SYN-D2", -80))
        original = Allocation("SYN-P1", "SYN-C1", "SYN-D1", "payment", 80)
        conflicting = Allocation("SYN-P1", "SYN-C1", "SYN-D1", "payment", 79)
        reversal = Allocation("SYN-R1", "SYN-C1", "SYN-D2", "reversal", 80, "SYN-P1")
        report = build_batch_report(
            "SYN-CASE", charges, deposits, (original, conflicting, reversal)
        )
        self.assertEqual(
            report.review.excluded_allocation_references, ("SYN-P1", "SYN-R1")
        )
        self.assertEqual(report.totals.net_payment_cents, 0)
        self.assertIn("invalid_full_reversal", dict(report.finding_counts))

    def test_reversal_cannot_refer_to_adjustment_or_other_reversal(self) -> None:
        charges = (Charge("SYN-C1", 100),)
        deposits = (Deposit("SYN-D1", 0),)
        adjustment = Allocation("SYN-A1", "SYN-C1", "SYN-D1", "adjustment", 20)
        bad = Allocation("SYN-R1", "SYN-C1", "SYN-D1", "reversal", 20, "SYN-A1")
        chained = Allocation("SYN-R2", "SYN-C1", "SYN-D1", "reversal", 20, "SYN-R1")
        report = build_batch_report("SYN-CASE", charges, deposits, (adjustment, bad, chained))
        self.assertEqual(
            report.review.excluded_allocation_references, ("SYN-R1", "SYN-R2")
        )
        self.assertEqual(report.totals.full_reversal_cents, 0)

    def test_cross_category_same_reference_keeps_distinct_provenance(self) -> None:
        charges = (Charge("SYN-SAME", 100),)
        deposits = (Deposit("SYN-SAME", 80),)
        allocations = (
            Allocation("SYN-SAME", "SYN-SAME", "SYN-SAME", "payment", 80),
            Allocation("SYN-A1", "SYN-SAME", "SYN-SAME", "adjustment", 20),
        )
        report = build_batch_report("SYN-CASE", charges, deposits, allocations)
        self.assertEqual(report.counts.included_rows, 4)
        self.assertEqual(report.finding_counts, ())
        self.assertEqual(len({(r.category, r.reference) for r in report.rows}), 4)
        self.assertEqual(report.totals.charge_residual_cents, 0)
        self.assertEqual(report.totals.cash_difference_cents, 0)

    def test_input_digest_tracks_excluded_variant_and_multiplicity(self) -> None:
        charges = (Charge("SYN-C1", 100),)
        deposits = (Deposit("SYN-D1", 80),)
        payment = Allocation("SYN-P1", "SYN-C1", "SYN-D1", "payment", 80)
        invalid = Allocation("SYN-BAD", "SYN-C1", "SYN-MISSING", "payment", 7)
        first = build_batch_report("SYN-CASE", charges, deposits, (payment, invalid))
        repeated = build_batch_report(
            "SYN-CASE", charges, deposits, (invalid, payment, invalid)
        )
        self.assertEqual(first.totals, repeated.totals)
        self.assertNotEqual(first.input_sha256, repeated.input_sha256)
        self.assertNotEqual(first.report_sha256, repeated.report_sha256)
        self.assertFalse(first.review.arithmetic_balanced)
        self.assertFalse(repeated.review.arithmetic_balanced)

    def test_rejects_boolean_money_and_malformed_identifiers(self) -> None:
        with self.assertRaises(ValueError):
            Charge("SYN-C1", True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            Deposit("SYN-D1", False)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            Charge("SYN-C 1", 100)
        with self.assertRaises(ValueError):
            Charge("SYN-C1", 1_000_000_000_000)
        with self.assertRaises(ValueError):
            reconcile((Charge("SYN-C1", 100),), (), ())


if __name__ == "__main__":
    unittest.main()
