"""Offline fixture checks runnable with unittest, without the application or database."""

import hashlib
import json
import random
import time
import unittest
from dataclasses import replace
from itertools import permutations

from careos.modules.billing.synthetic_batch import build_batch_report
from careos.modules.billing.synthetic_batch_demo import evidence_json
from careos.modules.billing.synthetic_reconciliation import Allocation, Charge, Deposit, reconcile


def _payment(reference: str = "SYN-P", cents: int = 80) -> Allocation:
    return Allocation(reference, "SYN-C", "SYN-D", "payment", cents)


def _reversal(reference: str, deposit: str = "SYN-RD", cents: int = 80) -> Allocation:
    return Allocation(reference, "SYN-C", deposit, "reversal", cents, "SYN-P")


class SyntheticBatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.charges = (Charge("SYN-C", 100),)
        self.deposits = (Deposit("SYN-D", 80), Deposit("SYN-RD", -80))

    def report(self, *rows: Allocation):
        return build_batch_report("SYN-BATCH", self.charges, self.deposits, rows)

    def test_competitor_with_missing_deposit_quarantines_both(self) -> None:
        rows = (_payment(), _reversal("SYN-R1"), _reversal("SYN-R2", "SYN-MISSING"))
        for order in permutations(rows):
            report = self.report(*order)
            self.assertEqual(report.review.excluded_allocation_references, ("SYN-R1", "SYN-R2"))
            self.assertEqual(report.totals.net_payment_cents, 80)
            self.assertEqual(dict(report.finding_counts)["competing_reversals"], 2)

    def test_conflicting_reversal_variant_quarantines_valid_competitor(self) -> None:
        report = self.report(
            _payment(),
            _reversal("SYN-R1"),
            _reversal("SYN-R2"),
            _reversal("SYN-R2", cents=40),
        )
        self.assertEqual(report.review.excluded_allocation_references, ("SYN-R1", "SYN-R2"))
        self.assertEqual(report.counts.excluded_rows, 3)
        self.assertEqual(report.totals.full_reversal_cents, 0)

    def test_duplicate_reversal_is_one_contender_but_review_blocked(self) -> None:
        row = _reversal("SYN-R1")
        report = self.report(_payment(), row, row)
        self.assertEqual(report.totals.full_reversal_cents, 80)
        self.assertEqual(report.counts.duplicate_rows, 1)
        self.assertNotIn("competing_reversals", dict(report.finding_counts))
        self.assertFalse(report.review.arithmetic_balanced)

    def test_provenance_detects_changes_even_when_review_totals_match(self) -> None:
        rows = (_payment(), _reversal("SYN-R1"))
        original = self.report(*rows)
        duplicate = self.report(*rows, rows[0])
        self.assertEqual(original.totals, duplicate.totals)
        self.assertNotEqual(original.input_sha256, duplicate.input_sha256)
        self.assertNotEqual(original.report_sha256, duplicate.report_sha256)
        changed = self.report(*rows, _reversal("SYN-R2", cents=1))
        self.assertNotEqual(changed.input_sha256, duplicate.input_sha256)

    def test_digests_are_order_independent_and_fixture_label_is_separate(self) -> None:
        rows = (_payment(), _reversal("SYN-R1"), _reversal("SYN-R2", cents=10))
        original = self.report(*rows)
        for order in permutations(rows):
            shuffled = build_batch_report(
                "SYN-BATCH", self.charges, tuple(reversed(self.deposits)), order
            )
            self.assertEqual(original.to_json(), shuffled.to_json())
            self.assertEqual(original.report_sha256, shuffled.report_sha256)
        renamed = build_batch_report("SYN-OTHER", self.charges, self.deposits, rows)
        self.assertEqual(renamed.input_sha256, original.input_sha256)
        self.assertNotEqual(renamed.report_sha256, original.report_sha256)

    def test_groups_preserve_conflicts_duplicates_and_category_identity(self) -> None:
        report = build_batch_report(
            "SYN-BATCH",
            (Charge("SYN-SAME", 100), Charge("SYN-SAME", 100)),
            (Deposit("SYN-SAME", 80), Deposit("SYN-SAME", 20)),
            (Allocation("SYN-SAME", "SYN-SAME", "SYN-SAME", "payment", 80),),
        )
        charge, deposit, allocation = report.rows
        self.assertEqual(charge.disposition, "deduplicated")
        self.assertEqual(charge.finding_codes, ("duplicate_charge", "nonzero_charge_residual"))
        self.assertEqual(deposit.finding_codes, ("conflicting_deposit",))
        self.assertEqual(allocation.finding_codes, ("unknown_or_conflicting_deposit",))
        self.assertEqual(len(deposit.variants), 2)
        self.assertEqual(report.counts.input_rows, 5)
        self.assertEqual(report.counts.included_rows, 1)
        self.assertEqual(report.counts.duplicate_rows, 1)
        self.assertEqual(report.counts.excluded_rows, 3)

    def test_conservation_even_when_signed_differences_cancel(self) -> None:
        report = build_batch_report(
            "SYN-BATCH",
            (Charge("SYN-C", 100),),
            (Deposit("SYN-D", 90), Deposit("SYN-OTHER", -10)),
            (_payment(), Allocation("SYN-A", "SYN-C", "SYN-D", "adjustment", 20)),
        )
        self.assertEqual(report.totals.cash_difference_cents, 0)
        self.assertEqual(report.totals.charge_residual_cents, 0)
        self.assertEqual(dict(report.finding_counts), {"cash_allocation_difference": 2})
        self.assertFalse(report.review.arithmetic_balanced)

    def test_report_does_not_accept_authorization_override(self) -> None:
        report = self.report(_payment())
        for result in (report, report.review):
            for name in ("synthetic_only", "payment_authorized", "payer_rules_validated"):
                with self.assertRaises(ValueError):
                    replace(result, **{name: not getattr(result, name)})
        payload = json.loads(report.to_json())
        self.assertTrue(payload["synthetic_only"])
        self.assertFalse(payload["payment_authorized"])
        self.assertFalse(payload["review"]["payer_rules_validated"])

    def test_example_suite_is_reproducible_and_each_report_digest_verifies(self) -> None:
        output = evidence_json()
        self.assertEqual(output, evidence_json())
        suite = json.loads(output)
        self.assertEqual(suite["fixture_count"], 3)
        self.assertFalse(suite["payment_authorized"])
        for entry in suite["fixtures"]:
            encoded = json.dumps(entry["report"], sort_keys=True, separators=(",", ":"))
            self.assertEqual(entry["report_sha256"], hashlib.sha256(encoded.encode()).hexdigest())
        self.assertEqual(suite["fixtures"][0]["report"]["finding_counts"], [])
        self.assertTrue(suite["fixtures"][1]["report"]["finding_counts"])
        self.assertTrue(suite["fixtures"][2]["report"]["finding_counts"])

    def test_bad_input_types_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            reconcile((Deposit("SYN-D", 100),), self.deposits, ())  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            reconcile(list(self.charges), self.deposits, ())  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            build_batch_report("real-batch", self.charges, self.deposits, ())

    def test_maximum_rows_with_random_shuffle_and_exact_totals(self) -> None:
        # 1,666 complete triads plus two duplicate rows = exactly 5,000 input rows.
        charges = [Charge(f"SYN-C{i}", 99_999_999_999) for i in range(1666)]
        deposits = [Deposit(f"SYN-D{i}", 99_999_999_999) for i in range(1666)]
        payments = [
            Allocation(f"SYN-P{i}", c.reference, d.reference, "payment", c.cents)
            for i, (c, d) in enumerate(zip(charges, deposits, strict=True))
        ]
        payments.extend(payments[:2])
        started = time.perf_counter()
        report = build_batch_report("SYN-MAX", tuple(charges), tuple(deposits), tuple(payments))
        rng = random.Random(42)
        for rows in (charges, deposits, payments):
            rng.shuffle(rows)
        shuffled = build_batch_report("SYN-MAX", tuple(charges), tuple(deposits), tuple(payments))
        self.assertEqual(report.report_sha256, shuffled.report_sha256)
        self.assertEqual(report.counts.input_rows, 5000)
        self.assertEqual(report.counts.included_rows, 4998)
        self.assertEqual(report.counts.duplicate_rows, 2)
        self.assertEqual(report.totals.net_payment_cents, 1666 * 99_999_999_999)
        self.assertEqual(report.totals.charge_residual_cents, 0)
        self.assertEqual(report.totals.cash_difference_cents, 0)
        # A generous regression guard, not a production latency SLA.
        self.assertLess(time.perf_counter() - started, 10.0)
        with self.assertRaises(ValueError):
            build_batch_report(
                "SYN-MAX", tuple(charges), tuple(deposits), (*payments, payments[0])
            )

    def test_large_competing_reversal_group_is_entirely_excluded(self) -> None:
        rows = (_payment(), *(_reversal(f"SYN-R{i}") for i in range(4996)))
        started = time.perf_counter()
        report = self.report(*rows)
        self.assertEqual(report.counts.input_rows, 5000)
        self.assertEqual(report.counts.excluded_rows, 4996)
        self.assertEqual(dict(report.finding_counts)["competing_reversals"], 4996)
        self.assertEqual(report.totals.full_reversal_cents, 0)
        self.assertLess(time.perf_counter() - started, 5.0)


if __name__ == "__main__":
    unittest.main()
