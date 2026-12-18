"""Generate reproducible synthetic-only review evidence; no input file support."""

import argparse
import json

from careos.modules.billing.synthetic_batch import BatchReport, build_batch_report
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
    # Reports are separate fixtures, not a single financial ledger. Never sum
    # balances across examples sharing identities.
    return json.dumps(
        {
            "schema_version": "careos.synthetic-fixture-suite.v1",
            "synthetic_only": True,
            "payment_authorized": False,
            "payer_rules_validated": False,
            "fixture_count": len(reports),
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
