"""Reconstruct v2 evidence and reject inconsistent archived reports."""

import json
import unittest
from collections.abc import Callable

from careos.modules.billing.synthetic_batch import (
    MAX_REPORT_BYTES,
    BatchReport,
    build_batch_report,
    verify_batch_report_json,
)
from careos.modules.billing.synthetic_batch_demo import example_reports
from careos.modules.billing.synthetic_reconciliation import Allocation, Charge, Deposit


def _canonical(payload: object) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


class SyntheticReportIntegrityTests(unittest.TestCase):
    def test_v1_input_fingerprints_are_preserved(self) -> None:
        # Fixed outputs captured from the v1 report generator at 35335d8.
        expected = (
            "0f8b5f0318b7060f8550c14948c456f63de64b38baa28941fd4e8f391cb8953f",
            "b1cd28546f309871b27c67427eb74a787c41575f56b4a0ae90024af27080a2e9",
            "403509c8fa03d82e63982416c3cce021412b4070e837fe046958dba975c081f8",
        )
        self.assertEqual(tuple(r.input_sha256 for r in example_reports()), expected)

    def test_reconstruct_all_examples_and_bind_expected_report_digest(self) -> None:
        for report in example_reports():
            self.assertTrue(verify_batch_report_json(report.to_json()))
            self.assertTrue(
                verify_batch_report_json(report.to_json(), expected_sha256=report.report_sha256)
            )
            self.assertFalse(verify_batch_report_json(report.to_json(), expected_sha256="0" * 64))

    def test_offsetting_charge_and_cash_discrepancies_are_visible(self) -> None:
        report = build_batch_report(
            "SYN-OFFSET",
            (Charge("SYN-C1", 100), Charge("SYN-C2", 100)),
            (Deposit("SYN-D1", 100), Deposit("SYN-D2", 100)),
            (
                Allocation("SYN-P1", "SYN-C1", "SYN-D1", "payment", 80),
                Allocation("SYN-P2", "SYN-C2", "SYN-D2", "payment", 120),
            ),
        )
        self.assertEqual(report.totals.charge_residual_cents, 0)
        self.assertEqual(report.totals.cash_difference_cents, 0)
        for summary in (report.charge_discrepancies, report.deposit_discrepancies):
            self.assertEqual(summary.positive_cents, 20)
            self.assertEqual(summary.negative_magnitude_cents, 20)
            self.assertEqual(summary.absolute_cents, 40)
            self.assertEqual(summary.affected_records, 2)
        self.assertTrue(report.has_findings)
        self.assertTrue(verify_batch_report_json(report.to_json()))

    def test_excluded_variant_retains_its_source_relationships(self) -> None:
        report = example_reports()[2]
        group = next(row for row in report.rows if row.reference == "SYN-R2")
        self.assertEqual(group.disposition, "excluded")
        row = group.variants[0].row
        self.assertIsInstance(row, Allocation)
        self.assertEqual(
            row, Allocation("SYN-R2", "SYN-C1", "SYN-UNKNOWN", "reversal", 8000, "SYN-P1")
        )
        self.assertTrue(verify_batch_report_json(report.to_json()))

    def test_changed_evidence_is_rejected_even_with_recomputed_hash(self) -> None:
        report = example_reports()[1]
        mutations: tuple[Callable[[dict], None], ...] = (
            lambda p: p["totals"].update(net_payment_cents=0),
            lambda p: p["counts"].update(excluded_rows=0, duplicate_rows=0),
            lambda p: p.update(payment_authorized=True),
            lambda p: p.update(has_findings=False),
            lambda p: p["rows"][0]["variants"][0]["row"].update(cents=999),
            lambda p: p["rows"][0]["variants"][0].update(occurrences=2),
            lambda p: p["rows"][0]["variants"][0].update(sha256="0" * 64),
            lambda p: p["rows"][0].update(disposition="excluded"),
            lambda p: p["review"].update(payer_rules_validated=True),
            lambda p: p["deposit_discrepancies"].update(absolute_cents=1),
            lambda p: p.update(additional_field=True),
        )
        for index, mutate in enumerate(mutations):
            with self.subTest(index=index):
                payload = json.loads(report.to_json())
                mutate(payload)
                self.assertFalse(verify_batch_report_json(_canonical(payload)))

    def test_malformed_or_noncanonical_data_fails_closed(self) -> None:
        canonical = example_reports()[0].to_json()
        for value in (
            "",
            "[]",
            "{" * 2000,
            " " + canonical,
            canonical.replace(
                '"synthetic_only":true', '"synthetic_only":true,"synthetic_only":true'
            ),
            " " * (MAX_REPORT_BYTES + 1),
            canonical.replace('"occurrences":1', '"occurrences":true'),
            canonical.replace('"occurrences":1', '"occurrences":5001'),
            canonical.replace('"occurrences":1', '"occurrences":0'),
        ):
            self.assertFalse(verify_batch_report_json(value))

    def test_maximum_legal_fixture_can_be_reconstructed(self) -> None:
        # Long references, conflicting and duplicate groups and a wide population.
        charges = tuple(Charge(f"SYN-C{i:04d}" + "c" * 70, 1) for i in range(1666))
        deposits = tuple(Deposit(f"SYN-D{i:04d}" + "d" * 70, 1) for i in range(1666))
        payments = tuple(
            Allocation(f"SYN-P{i:04d}" + "p" * 70, c.reference, d.reference, "payment", 1)
            for i, (c, d) in enumerate(zip(charges, deposits, strict=True))
        )
        report: BatchReport = build_batch_report(
            "SYN-MAX", charges, deposits, (*payments, payments[0], payments[1])
        )
        self.assertEqual(report.counts.input_rows, 5000)
        self.assertLess(len(report.to_json()), MAX_REPORT_BYTES)
        self.assertTrue(verify_batch_report_json(report.to_json()))


if __name__ == "__main__":
    unittest.main()
