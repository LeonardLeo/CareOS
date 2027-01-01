"""Offline fixture revision comparison tests."""

import hashlib
import json
import unittest
from dataclasses import replace

from careos.modules.billing.synthetic_batch import build_batch_report
from careos.modules.billing.synthetic_batch_demo import evidence_json
from careos.modules.billing.synthetic_comparison import compare_batch_reports
from careos.modules.billing.synthetic_reconciliation import Allocation, Charge, Deposit


class SyntheticComparisonTests(unittest.TestCase):
    def setUp(self) -> None:
        self.charges = (Charge("SYN-C1", 100),)
        self.deposits = (Deposit("SYN-D1", 80),)
        self.payment = Allocation("SYN-P1", "SYN-C1", "SYN-D1", "payment", 80)
        self.adjustment = Allocation("SYN-A1", "SYN-C1", "SYN-D1", "adjustment", 20)

    def report(self, *allocations: Allocation):
        return build_batch_report("SYN-CASE", self.charges, self.deposits, allocations)

    def test_reordered_identical_revision_has_no_changes(self) -> None:
        first = self.report(self.payment, self.adjustment)
        second = self.report(self.adjustment, self.payment)
        comparison = compare_batch_reports(first, second)
        self.assertEqual(comparison.previous_report_sha256, comparison.current_report_sha256)
        self.assertEqual(comparison.group_changes, ())
        self.assertEqual(comparison.balance_changes, ())
        self.assertFalse(comparison.payment_authorized)

    def test_removing_duplicate_changes_source_without_changing_balance(self) -> None:
        before = self.report(self.payment, self.payment, self.adjustment)
        after = self.report(self.payment, self.adjustment)
        comparison = compare_batch_reports(before, after)
        self.assertEqual(comparison.previous_totals, comparison.current_totals)
        self.assertEqual(comparison.balance_changes, ())
        self.assertTrue(comparison.previous_has_findings)
        self.assertFalse(comparison.current_has_findings)
        (change,) = comparison.group_changes
        self.assertTrue(change.source_changed)
        self.assertTrue(change.disposition_changed)
        self.assertTrue(change.findings_changed)

    def test_excluded_charge_has_no_current_balance_not_zero(self) -> None:
        before = self.report(self.payment, self.adjustment)
        after = build_batch_report(
            "SYN-CASE",
            (*self.charges, Charge("SYN-C1", 99)),
            self.deposits,
            (self.payment, self.adjustment),
        )
        comparison = compare_batch_reports(before, after)
        charge_change = next(c for c in comparison.balance_changes if c.category == "charge")
        self.assertIsNotNone(charge_change.previous)
        self.assertIsNone(charge_change.current)
        payment_change = next(c for c in comparison.group_changes if c.reference == "SYN-P1")
        self.assertFalse(payment_change.source_changed)
        self.assertTrue(payment_change.disposition_changed)
        self.assertTrue(payment_change.findings_changed)
        self.assertTrue(comparison.current_has_findings)

    def test_same_finding_with_changed_balance_is_reported(self) -> None:
        before = self.report(replace(self.payment, cents=60))
        after = self.report(replace(self.payment, cents=50))
        comparison = compare_batch_reports(before, after)
        self.assertEqual(len(comparison.balance_changes), 2)
        self.assertEqual([c.reference for c in comparison.group_changes], ["SYN-P1"])

    def test_generated_revision_example_has_reproducible_digest_links(self) -> None:
        suite = json.loads(evidence_json())
        revision = suite["revision_example"]
        comparison = revision["comparison"]
        for key in ("previous", "current"):
            canonical = json.dumps(revision[key], sort_keys=True, separators=(",", ":"))
            self.assertEqual(
                hashlib.sha256(canonical.encode("ascii")).hexdigest(),
                comparison[f"{key}_report_sha256"],
            )
        self.assertTrue(comparison["previous_has_findings"])
        self.assertFalse(comparison["current_has_findings"])
        self.assertEqual(comparison["balance_changes"], [])
        self.assertFalse(comparison["payment_authorized"])

    def test_reject_cross_fixture_or_inconsistent_evidence(self) -> None:
        report = self.report(self.payment)
        with self.assertRaises(ValueError):
            compare_batch_reports(report, replace(report, fixture_reference="SYN-OTHER"))
        with self.assertRaises(ValueError):
            compare_batch_reports(report, replace(report, has_findings=False))


if __name__ == "__main__":
    unittest.main()
