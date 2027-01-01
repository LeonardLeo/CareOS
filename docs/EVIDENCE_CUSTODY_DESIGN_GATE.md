# Evidence custody — proposed implementation gate

Status: design proposal, not approval or deployed storage. Phase 1 must not accept
real evidence bytes until compliance, data handling and operations owners approve the
requirements. Aligns with 03_Technical_Architecture.md (encrypted S3-compatible object
storage), 06_Compliance_and_Regulatory_Requirements.md (state-specific retention and
vendor review) and 08_Security_Architecture.md (minimum necessary, encryption, audit).
No cloud resources are provisioned and no retention period or legal classification
is assumed here.

## What exists versus what does not

Current recovery records retain reported artifact references, reported SHA-256,
custody assertions and independent external digest observations. Browser-local
SHA-256 is optional; no bytes or original filename are sent. Matching digests
are not a verified origin, identity, chain of custody or file-content validation.
Safety holds/withdrawals govern administrative association only, not destruction
or deletion of underlying evidence.

## Proposed data model and write sequence

- Tenant-scoped evidence record with immutable object version, byte size, server
  digest, media classification, uploader, purpose, source-case ID, capture/receipt
  timestamps distinguished, state and retention-policy version. Never infer capture
  time from upload time or original filename.
- Separate append-only events for intake, inspection, scan, verification, access,
  export, transfer assertion, hold, disposition and approved destruction. Do not
  overwrite evidence or rewrite audit history. Object references must not be
  guessable or contain patient names or device metadata.
- Explicit upload authorization scoped to one tenant, open case, size ceiling and
  short validity; server generates storage key. Quarantine is inaccessible to
  normal readers. Finalize by checking server-observed size and digest of actual
  stored object/version, not client-provided checksum alone. Malware/content scan
  before release; scanner failure or unsupported type blocks release.
- Object store and database cannot share a transaction. Use a recoverable state
  machine (authorized -> quarantined -> verifying -> verified bytes / rejected /
  investigation), idempotent finalize and bounded reconciliation of orphan uploads,
  partial writes and version mismatch. Quarantine and recovery must not silently
  delete potential evidence. Server digest verifies byte integrity only.
- Explicitly separate byte-integrity result, source identity verification,
  documented provenance, external custody assertion, and review eligibility.
  None grants correction execution or changes accepted EVV.

## Access, lifecycle and privacy

Tenant-scoped RBAC and case eligibility enforced on every authorization, finalize,
read and export. No direct public object access. Short-lived authorized downloads,
no signed URL or object key in logs; audit actor, case and version. Avoid inline
rendering of untrusted active documents; use safe download and quarantine handling.
Encryption in transit/at rest and key ownership, vendor BAA and access review are
deployment gates. Do not send evidence to third-party AI or general analytics.
Constrain permitted media, size, rate, storage budget and scanner resources.

Retention schedules must be approved per applicable jurisdiction, contract,
record classification and agency. Legal/investigation hold supersedes ordinary
expiration; two-person release and destruction, explicit effective policy,
append-only disposition record. Reconcile object versions, replicas, exports,
backup retention and encryption-key lifecycle; a deleted reference is not evidence
that all bytes were destroyed. No automatic expiry or destructive migration until
policy, recovery and independent review are complete.

## Verification and release criteria

| Scenario | Required outcome |
|---|---|
| Cross-tenant upload/finalize/download/export | Denied, no metadata leak |
| Reused authorization or mismatched object/version | Rejected or exact replay |
| Oversize/unsupported/hostile file | Quarantined, no normal access |
| Digest differs from expected | Persistent discrepancy, no verification |
| Scan timeout or unavailable scanner | Fail closed |
| DB commit failure after object write | Recoverable orphan workflow |
| Concurrent finalize or custody transfer | Serialized, immutable history |
| Legal hold versus expiry race | Hold wins; no destructive action |
| Approved destruction | Evidence of version/replica/backup scope and limitations |
| Recovery from backup | Access controls and audit provenance retained |
| User loses authorization during download | Document bounded token exposure and revoke future access |
| Matching verified bytes | Does not infer source identity or accepted care |

Before implementation: obtain written policy and threat-model review, confirm
object-storage and scanner provider support, encryption/key management, budgets,
retention/legal-hold authority, incident response and deployment boundaries. Before
real data: independent security/compliance assessment and executed tests against
a disposable provider sandbox using synthetic fixtures. Preserve current metadata-
only workflow until approved. Do not claim HIPAA/EVV compliance from this document.
