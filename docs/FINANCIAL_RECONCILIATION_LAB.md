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
