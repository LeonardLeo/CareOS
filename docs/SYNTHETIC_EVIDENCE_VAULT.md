# Synthetic evidence vault: engineering verification and release restrictions

Status: development candidate. **Synthetic data only. Not approved for clinical
documents or real evidence.**

Existing external artifact registration, independent digest observation and
custody history remain authoritative review inputs. The experimental vault
compares supplied bytes to an existing registered SHA-256 digest and stores an
opaque encrypted copy. It never parses, renders or returns file content.
Verification by a distinct staff actor decrypts and hashes the stored copy
and reports whether the registered custody sequence is still current. Byte
equality does not establish authorship, authenticity, care delivery, or EVV
acceptance. Neither operation alters referral eligibility or existing EVV.

## Deployment boundary

Both API operations are disabled in staging and production, regardless of
environment variables. Local/test requires explicit opt-in and a separately
provisioned 32-byte base64 key (no fallback). Never configure these variables
with a real clinical data workflow. A 1 MiB request limit and eight copies per
case constrain the prototype, not a complete storage quota. No download,
preview, extraction or upload interface is exposed in the admin application.

AES-256-GCM uses a random nonce and authenticated metadata including tenant,
case, artifact, custody sequence, digest, size, copy ID, uploader and key
version. Database rows are tenant-scoped with forced RLS and append-only app
grants. The normal agency data export includes metadata but excludes opaque
ciphertext. Audits contain metadata and verification outcomes only.

## Migration review

0015 adds a separate table, foreign keys, uniqueness constraint, tenant index,
forced RLS and restricted permissions. It does not modify existing clinical
rows. Downgrade takes an exclusive lock and refuses to drop a populated table.
Independent approval is required for destructive rollback, and the existing
0014 approval is still outstanding. Never delete evidence to force rollback.
No approval is asserted by this document.

## Before any real evidence use

Require reviewed legal basis and retention/deletion/hold policy, malware
quarantine and scanner integration, safe download/export controls, per-tenant
storage quotas and ingress limits, managed key rotation/versioned keyring,
backup/restore drills and independent security review. Evaluate object storage
with encryption and lifecycle policy instead of scaling the synthetic database
prototype. Verify incident procedures for wrong keys, corruption, custody
changes and restoration. Do not equate synthetic tests with these approvals.

## API (local/test opt-in only)

POST /v1/offline-recovery-cases/{case_id}/synthetic-evidence
with artifact_reference and custody_sequence query parameters and a raw
application/octet-stream body. Owner/admin or clinical supervisor only.
Identical current-custody retry by the uploader returns the existing copy.

POST /v1/offline-recovery-cases/{case_id}/synthetic-evidence/{copy_id}/verify
returns stored-byte match, current-custody status and a separate audit receipt.
The uploader cannot verify their own copy. No download or raw content response.
