"""Source replay and ordered archive regression tests, without database access."""

import hashlib
import json
import time
import unittest
from dataclasses import replace

from careos.modules.billing.synthetic_batch import build_batch_report, verify_batch_report_json
from careos.modules.billing.synthetic_batch_demo import evidence_json
from careos.modules.billing.synthetic_evidence import (
    MAX_MANIFEST_BYTES,
    MAX_REVISIONS,
    build_revision_manifest,
    verify_against_source,
    verify_revision_archive_json,
    verify_revision_manifest,
)
from careos.modules.billing.synthetic_reconciliation import Allocation, Charge, Deposit, reconcile


class SourceEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.charges = (Charge("SYN-C", 100), Charge("SYN-C2", 0))
        self.deposits = (Deposit("SYN-D", 100),)
        self.payment = Allocation("SYN-P", "SYN-C", "SYN-D", "payment", 100)
        self.rows = (self.payment, self.payment)
        self.report = build_batch_report("SYN-F", self.charges, self.deposits, self.rows)

    def verify(self, **changes: object) -> bool:
        params = {
            "report_json": self.report.to_json(),
            "fixture_reference": "SYN-F",
            "charges": self.charges,
            "deposits": self.deposits,
            "allocations": self.rows,
            "expected_sha256": self.report.report_sha256,
        }
        params.update(changes)
        return verify_against_source(**params)  # type: ignore[arg-type]

    def test_source_replay_accepts_permutation_not_multiplicity_change(self) -> None:
        self.assertTrue(self.verify(charges=tuple(reversed(self.charges))))
        self.assertFalse(self.verify(allocations=(self.payment,)))

    def test_self_consistent_substitution_fails_source_binding(self) -> None:
        alternate = build_batch_report("SYN-F", self.charges, self.deposits, (self.payment,))
        self.assertTrue(verify_batch_report_json(alternate.to_json()))
        self.assertFalse(
            self.verify(report_json=alternate.to_json(), expected_sha256=alternate.report_sha256)
        )

    def test_changed_excluded_source_detected(self) -> None:
        unknown = replace(self.payment, reference="SYN-X", deposit_reference="SYN-MISSING")
        report = build_batch_report("SYN-F", self.charges, self.deposits, (*self.rows, unknown))
        self.assertTrue(
            self.verify(
                report_json=report.to_json(),
                expected_sha256=report.report_sha256,
                allocations=(*self.rows, unknown),
            )
        )
        self.assertFalse(
            self.verify(
                report_json=report.to_json(),
                expected_sha256=report.report_sha256,
                allocations=(*self.rows, replace(unknown, cents=99)),
            )
        )

    def test_string_subclasses_do_not_override_identity_or_digest(self) -> None:
        class ForgedString(str):
            def __eq__(self, other: object) -> bool:
                return True

            def __ne__(self, other: object) -> bool:
                return False

        forged = ForgedString("0" * 64)
        self.assertFalse(verify_batch_report_json(self.report.to_json(), expected_sha256=forged))
        self.assertFalse(self.verify(expected_sha256=forged))
        with self.assertRaises(ValueError):
            Charge(ForgedString("SYN-C"), 100)

    def test_nonconstructor_rows_are_rejected_at_arithmetic_boundary(self) -> None:
        bad_charge = Charge("SYN-C", 100)
        bad_payment = replace(self.payment)
        object.__setattr__(bad_charge, "cents", True)
        object.__setattr__(bad_payment, "kind", "unknown")
        for charges, rows in (
            ((bad_charge,), self.rows),
            (self.charges, (bad_payment,)),
            ((object.__new__(Charge),), self.rows),
        ):
            with self.subTest(charges=len(charges)), self.assertRaises(ValueError):
                reconcile(charges, self.deposits, rows)
            self.assertFalse(self.verify(charges=charges, allocations=rows))

    def test_bad_anchor_source_and_document_rejected(self) -> None:
        for changes in (
            {"expected_sha256": ""},
            {"expected_sha256": None},
            {"expected_sha256": self.report.report_sha256.upper()},
            {"fixture_reference": "SYN-OTHER"},
            {"charges": list(self.charges)},
            {"report_json": self.report.to_json() + "\n"},
            {"report_json": "é"},
        ):
            with self.subTest(changes=changes):
                self.assertFalse(self.verify(**changes))


class RevisionManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        charges = (Charge("SYN-C", 100),)
        deposits = (Deposit("SYN-D", 100),)
        payment = Allocation("SYN-P", "SYN-C", "SYN-D", "payment", 100)
        self.before = build_batch_report("SYN-F", charges, deposits, (payment, payment))
        self.after = build_batch_report("SYN-F", charges, deposits, (payment,))
        self.third = build_batch_report("SYN-F", charges, deposits, ())
        self.reports = (self.before, self.after, self.third)
        self.manifest = build_revision_manifest(self.reports)

    def verifies(self, reports=None, raw=None, anchor=None) -> bool:
        return verify_revision_manifest(
            self.manifest.to_json() if raw is None else raw,
            self.reports if reports is None else reports,
            expected_sha256=self.manifest.manifest_sha256 if anchor is None else anchor,
        )

    def test_ordered_links_and_deterministic_replay(self) -> None:
        entries = self.manifest.entries
        self.assertEqual(tuple(entry.sequence for entry in entries), (1, 2, 3))
        self.assertIsNone(entries[0].previous_entry_sha256)
        self.assertEqual(entries[1].previous_entry_sha256, entries[0].entry_sha256)
        self.assertEqual(entries[2].previous_entry_sha256, entries[1].entry_sha256)
        self.assertEqual(entries[1].report_sha256, self.after.report_sha256)
        self.assertTrue(self.verifies())
        self.assertEqual(self.manifest, build_revision_manifest(self.reports))

    def test_missing_reordered_substituted_and_extended_history_detected(self) -> None:
        for reports in (
            self.reports[:2],
            tuple(reversed(self.reports)),
            (self.before, self.third, self.after),
            (self.before, self.after, self.after),
            (*self.reports, self.before),
        ):
            with self.subTest(reports=len(reports)):
                self.assertFalse(self.verifies(reports=reports))

    def test_repeat_and_restore_are_preserved(self) -> None:
        manifest = build_revision_manifest((self.before, self.before, self.after, self.before))
        self.assertEqual(
            tuple(entry.same_input_as_previous for entry in manifest.entries),
            (False, True, False, False),
        )
        self.assertEqual(manifest.entries[0].report_sha256, manifest.entries[3].report_sha256)
        self.assertNotEqual(manifest.entries[0].entry_sha256, manifest.entries[3].entry_sha256)

    def test_corrupt_report_and_cross_fixture_rejected(self) -> None:
        for report in (
            replace(self.after, input_sha256="0" * 64),
            replace(self.after, fixture_reference="SYN-OTHER"),
            replace(self.after, has_findings=True),
        ):
            with self.subTest(report=report.fixture_reference):
                with self.assertRaises(ValueError):
                    build_revision_manifest((self.before, report))
                self.assertFalse(self.verifies(reports=(self.before, report)))

    def test_manifest_mutations_even_with_recomputed_digest_fail(self) -> None:
        for field, value in (
            ("payment_authorized", True),
            ("payer_rules_validated", True),
            ("synthetic_only", False),
            ("schema_version", "unknown"),
            ("fixture_reference", "SYN-OTHER"),
        ):
            payload = json.loads(self.manifest.to_json())
            payload[field] = value
            raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
            with self.subTest(field=field):
                self.assertFalse(
                    self.verifies(raw=raw, anchor=hashlib.sha256(raw.encode()).hexdigest())
                )

    def test_demo_archive_is_anchored_and_reproducible(self) -> None:
        suite = json.loads(evidence_json())
        revision = suite["revision_example"]
        archive = revision["archive"]
        manifest = archive["manifest"]
        canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
        self.assertEqual(
            archive["manifest_sha256"], hashlib.sha256(canonical.encode("ascii")).hexdigest()
        )
        for entry, name in zip(manifest["entries"], ("previous", "current"), strict=True):
            raw = json.dumps(revision[name], sort_keys=True, separators=(",", ":"))
            self.assertEqual(entry["report_sha256"], hashlib.sha256(raw.encode()).hexdigest())

    def test_detached_archive_replay_and_corrupted_report(self) -> None:
        raws = tuple(report.to_json() for report in self.reports)
        manifest = self.manifest.to_json()
        anchor = self.manifest.manifest_sha256
        self.assertTrue(verify_revision_archive_json(manifest, raws, expected_sha256=anchor))
        for invalid in (
            raws[:2],
            tuple(reversed(raws)),
            (raws[0], raws[1] + "\n", raws[2]),
            (raws[0], "[]", raws[2]),
            (raws[0], "é", raws[2]),
            (*raws, raws[0]),
        ):
            with self.subTest(length=len(invalid)):
                self.assertFalse(
                    verify_revision_archive_json(manifest, invalid, expected_sha256=anchor)
                )

    def test_invalid_declared_count_fails_before_reconstruction(self) -> None:
        for count in (-1, 0, 5001, True):
            report = replace(self.before, counts=replace(self.before.counts, input_rows=count))
            with self.subTest(count=count), self.assertRaises(ValueError):
                build_revision_manifest((report,))

    def test_bounds_reject_empty_or_excessive_history(self) -> None:
        for reports in ((), (self.before,) * (MAX_REVISIONS + 1), list(self.reports)):
            with self.assertRaises(ValueError):
                build_revision_manifest(reports)
        self.assertFalse(self.verifies(raw=" " * (MAX_MANIFEST_BYTES + 1)))
        self.assertFalse(self.verifies(anchor="bad"))

    def test_maximum_history_rows_and_overflow(self) -> None:
        charges = tuple(Charge(f"SYN-C{i}", 0) for i in range(4999))
        report = build_batch_report("SYN-WIDE", charges, (Deposit("SYN-D", 0),), ())
        start = time.monotonic()
        manifest = build_revision_manifest((report,) * 4)
        self.assertEqual(sum(entry.input_rows for entry in manifest.entries), 20_000)
        self.assertLess(time.monotonic() - start, 20)
        with self.assertRaises(ValueError):
            build_revision_manifest((report,) * 5)


if __name__ == "__main__":
    unittest.main()
