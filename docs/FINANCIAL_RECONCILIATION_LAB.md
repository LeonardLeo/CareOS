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

## Version 2 evidence and revision comparison (18 December 2026)

The v2 report retains the complete immutable synthetic row for each distinct
variant, including charge/deposit references and original payment reference
on reversal rows. This enables replay of the exact input multiset, including
excluded groups. The input fingerprint deliberately retains the v1 contract;
the report version and report digest change. The fixed v1 input digests are
pinned by regression tests. Version 1 reports do not carry enough row data
to reconstruct; regenerate from the original synthetic inputs instead.

Charge residuals and cash differences each have a separate discrepancy
summary: positive cents, magnitude of negative cents, absolute cents and
affected record count. These describe included arithmetic only. They do
not value excluded rows or combine distinct financial concepts. The
has_findings flag is explicit even when signed and absolute discrepancies
are zero (for example, a balanced payment duplicated in the input).

`verify_batch_report_json` checks a canonical v2 report by rebuilding it
from its row variants. It rejects malformed JSON, altered report content,
unsupported report versions, oversized documents and excessive row
multiplicity. Supply an independently retained expected SHA-256 to bind the
check to a known report. A self-consistent fabricated report can still
verify; this is not a signature, trusted custody or approval. The JSON
check is offline and synthetic-only; it is not an operational ingestion
interface. The document cap is 8 MiB and the input row cap stays 5,000.

`compare_batch_reports` compares two internally consistent reports with
the same synthetic fixture reference. It preserves before/after input
and report hashes, totals, discrepancy summaries, source variants,
dispositions and findings, and every changed included charge/deposit
balance. When a balance is excluded or removed it appears as absent,
not as zero or paid. A changed finding or disposition can be visible even
when the original row itself did not change. The same reference is only
a caller convention; it does not establish identity or authorized correction.

The generated v2 fixture suite retains the three separate examples and
adds one explicitly synthetic duplicate-removal revision example. Each
fixed report is reconstructed before publication to the CI artifact.
Do not add real patient, payer, bank or payroll records to the lab.

Validation for the candidate: 52 focused tests (including 11 mutation
subtests) passed on Python 3.12 with the retrieved source modules in the
local workspace. Ruff 0.17.8 lint and format checks and mypy 2.5.0 for the
four retrieved billing files passed. The complete application and real
browser/database regression require the subsequent branch CI run.
The prior run 50348277363 at 35335d8 passed 708 backend tests and the
real workforce browser; Ruff rejected formatting in the adversarial
test file. That formatting was corrected. The independent migration
sign-off remains an outstanding gate, and no financial specialist approval
has been recorded.


## Source-bound and ordered evidence (1 January 2027)

The new `synthetic_evidence` module adds three checks without changing the
v2 report or v1 input fingerprint schema:

- `verify_against_source` compares exact canonical bytes to an independently
  supplied synthetic input multiset and a separately retained lowercase
  SHA-256 digest. A self-consistent substitute report does not match the
  original source. Duplication and excluded variants are covered.
- `build_revision_manifest` records an ordered sequence with each previous
  entry digest, report and input digest, row count, findings flag and an
  explicit unchanged-input flag. Repeats and restores are retained, not
  mistaken for proof of chronology or authorised correction.
- `verify_revision_manifest` checks in-memory reports.
  `verify_revision_archive_json` reconstructs directly from the exact saved
  v2 JSON reports. Both require an externally retained manifest digest and
  reject changed order, omission, substitution and extension.

The manifest is limited to 12 revisions, 20,000 cumulative input rows,
32 MiB cumulative report bytes and a 64 KiB manifest. Each report remains
limited to 5,000 rows and 8 MiB. The fixture suite includes the manifest and
digest under the existing revision example and verifies the detached JSON
archive before emitting it. The suite's existing fields and v2 report
contract are preserved; the archive field is additive.

The arithmetic boundary revalidates every exact row type, including rows
populated without its constructor; plain bounded identifiers and exact
integer cents are required. Digest anchors must be exact lowercase hex
strings, not subclasses with customised equality.

Validation on the retrieved local source: 68 focused tests and 44 subtests
passed; Ruff lint/format passed on all 11 retrieved synthetic source/test
files; mypy passed on the five synthetic source modules. The generated
fixture suite was byte-identical across two independent executions.
The maximum-revision-row workload and over-limit rejection were exercised.
Full application/database/browser CI on the combined candidate is a separate
gate. Predecessor b5ed906, run 50404140054, passed 721 backend tests and
11 subtests, all ten technical jobs, and failed only independent migration
sign-off.

These checks provide reproducible content linkage, not source authentication,
a signature, a trusted timestamp, operational provenance, or a financial
approval. No financial business logic, clinical workflow, API, migration,
database write or vendor action is introduced.
