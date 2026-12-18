# Financial reconciliation lab

Status: offline synthetic arithmetic prototype. Not an operational billing
feature. The certified coding/billing consultant review required by the
billing model and compliance guide has not been completed.

## What can be reviewed

The standalone Python module accepts only bounded synthetic references,
explicit integer USD cents, and at most 5,000 total rows. It compares
synthetic charges to payment allocations and reported adjustments, and net
cash deposits to allocated payments less full reversals.

Exact duplicate rows are counted once but produce findings. Conflicting
duplicate groups are excluded. Unmatched references and invalid or competing
reversals are excluded. Negative residuals, unapplied cash and remaining
arithmetic residuals are reported without rounding or suppression.

A zero residual is an arithmetic result only. It does not determine whether
a patient owes anything, an adjustment is valid, a claim is payable, a
remittance is authentic, or a payment should be made. Adjustment types are
intentionally not interpreted; there are no contractual rates or clinical
unit calculations. Partial reversals, recoupment allocation rules, payer
coordination and provider-level adjustments are unresolved design questions.

## Review example

Synthetic charge 100.00, payment 80.00 and reported adjustment 20.00 give a
zero arithmetic residual. The 80.00 deposit must also match the allocated
cash. If a second identical payment row arrives, the amount is not counted
twice and review remains blocked by the duplicate finding. A later full
reversal must reference the original payment and the same charge, with an
explicit signed net deposit. A competing or partial reversal is rejected.

## Production boundary

No operational API, database table reads or writes, X12 ingestion, payroll,
claim generation, account changes or money movements are implemented here.
Only synthetic test fixtures are supported. Before operational implementation,
obtain the required consultant review of state/payer/contract-specific
rules, remittance and bank-event identity, reversals and partial recoupments,
currency/rounding, access separation, audit and approved accounting policy.
Existing Phase 1 correction impact flags are deliberately unchanged.


## Batch provenance and reporting

`build_batch_report(fixture_reference, charges, deposits, allocations)` returns
a versioned, immutable offline review. Inputs must be tuples of the declared
row types; the 5,000-row cap includes every duplicate and conflicting row.
The report records the disposition of each category/reference group and a
SHA-256 digest and occurrence count for every distinct row variant. Identical
included rows contribute once; conflicting or rejected groups contribute
nothing. Counts distinguish included, duplicate and excluded input rows, and
must add up to the original row count. A reference shared by a charge and a
deposit does not merge their findings.

The input digest is order independent and covers category, reference, row
content and multiplicity. Relabeling the fixture does not change the input
digest, but changes the report digest. The report digest is over its canonical
JSON bytes (sorted keys, compact separators, ASCII, no terminal newline).
These fingerprints support repeatable fixture comparison, not authorship,
digital signatures, custody proof, anonymization or trusted payer identity.
The SYN- prefix is a syntax check, not a privacy filter. Never rename real
records to use this lab.

The report checks gross payments less full reversals against net allocated
cash, charge residuals and deposit differences using integer cents.
Totals cover included groups only; they do not value excluded records.
A zero aggregate discrepancy can hide offsetting per-record discrepancies:
inspect the findings and individual balances even when a batch total is zero.
A competing reversal remains a competing reference even if its deposit is
unknown or its own reference has conflicting duplicate variants. All such
contenders are excluded; an identical duplicate of one reversal reference
is counted once but still produces a duplicate finding.

Generate the three fixed example reports and their report digests from the
API directory (no input files, network, database or secrets):

```sh
python -m careos.modules.billing.synthetic_batch_demo > synthetic-reconciliation.json
PYTHONPATH=. python tests/test_synthetic_batch.py -v
```

The fixture suite contains separate balanced, duplicate and competing-reversal
scenarios. It deliberately does not combine money across independent examples.
CI generates the JSON as a synthetic-reconciliation-evidence artifact after
the backend tests pass. Tests include order permutations, changed multiplicity,
cross-category references, signed offsetting discrepancies, non-overridable
review flags, and two 5,000-row workloads (ordinary wide input and maximum
competing-reversal fan-in). Time limits are coarse regression guards, not
production latency or throughput promises.

Operational reconciliation, clinical records, X12 and real financial data
remain out of scope, subject to the specialist review described above.
