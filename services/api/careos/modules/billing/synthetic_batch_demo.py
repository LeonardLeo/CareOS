"""Generate reproducible synthetic-only review evidence; no input file support."""

import argparse
import json
from dataclasses import replace

from careos.modules.billing.synthetic_batch import (
    BatchReport,
    build_batch_report,
    verify_batch_report_json,
)
from careos.modules.billing.synthetic_comparison import compare_batch_reports
from careos.modules.billing.synthetic_evidence import (
    build_revision_manifest,
    verify_revision_archive_json,
)
from careos.modules.billing.synthetic_reconciliation import Allocation, Charge, Deposit


def example_reports() -> tuple[BatchReport, ...]:
    charges = (Charge("SYN-C1", 10000),)
    deposits = (Deposit("SYN-D1", 8000),)
    payment = Allocation("SYN-P1", "SYN-C1", "SYN-D1", "payment", 8000)
    adjustment = Allocation("SYN-A1", "SYN-C1", "SYN-D1", "adjustment", 2000)
    return (
        build_batch_report("SYN-BALANCED", charges, deposits, (payment, adjustment)),
        build_batch_report("SYN-DUPLICATE", charges, deposits, (payment, payment, adjustment)),
        build_batch_report(
            "SYN-COMPETING",
            charges,
            (*deposits, Deposit("SYN-D2", -8000)),
            (
                payment,
                Allocation("SYN-R1", "SYN-C1", "SYN-D2", "reversal", 8000, "SYN-P1"),
                Allocation("SYN-R2", "SYN-C1", "SYN-UNKNOWN", "reversal", 8000, "SYN-P1"),
            ),
        ),
    )


def evidence_json() -> str:
    reports = example_reports()
    for report in reports:
        if not verify_batch_report_json(report.to_json(), expected_sha256=report.report_sha256):
            raise RuntimeError("Synthetic evidence failed reconstruction")
    # Re-label the fixed synthetic examples solely for a same-fixture revision exercise.
    previous = replace(reports[1], fixture_reference="SYN-REVISION-DEMO")
    current = replace(reports[0], fixture_reference="SYN-REVISION-DEMO")
    comparison = compare_batch_reports(previous, current)
    revisions = (previous, current)
    manifest = build_revision_manifest(revisions)
    if not verify_revision_archive_json(
        manifest.to_json(),
        tuple(report.to_json() for report in revisions),
        expected_sha256=manifest.manifest_sha256,
    ):
        raise RuntimeError("Synthetic revision archive failed reconstruction")
    # Reports are separate fixtures, not a single financial ledger. Never sum
    # balances across examples sharing identities.
    return json.dumps(
        {
            "schema_version": "careos.synthetic-fixture-suite.v2",
            "synthetic_only": True,
            "payment_authorized": False,
            "payer_rules_validated": False,
            "fixture_count": len(reports),
            "revision_example": {
                "previous": json.loads(previous.to_json()),
                "current": json.loads(current.to_json()),
                "comparison": json.loads(comparison.to_json()),
                "archive": {
                    "manifest": json.loads(manifest.to_json()),
                    "manifest_sha256": manifest.manifest_sha256,
                },
            },
            "fixtures": [
                {"report_sha256": report.report_sha256, "report": json.loads(report.to_json())}
                for report in reports
            ],
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def main() -> None:
    argparse.ArgumentParser(description=__doc__).parse_args()
    print(evidence_json())


if __name__ == "__main__":
    main()
