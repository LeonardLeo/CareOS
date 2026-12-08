# Workforce availability and assignment revalidation

Development branch implementation. This is not a production release or compliance certification.

## Availability evidence

The agency records explicit available or unavailable intervals in UTC with a maximum of 100 intervals per caregiver. Intervals are half-open, timezone-aware and non-overlapping. Adjacent available intervals can jointly confirm a visit. Any explicit unavailable overlap prevents a new assignment; incomplete or absent evidence remains unknown and is disclosed during matching. Unknown availability does not itself refuse an assignment. This is not recurring rota management or caregiver self-service.

Owner and scheduler roles can replace records via PATCH /v1/caregivers/{caregiver_id}/availability, using expected_windows as an optimistic concurrency precondition. Owner, scheduler, clinical and auditor roles can read via GET. Both are tenant-scoped. Updates are serialized with a caregiver row lock and record the actor and before/after state in the audit log. The admin availability page provides add/remove controls and read-only access for authorized reviewers.

## Revalidation

GET /v1/visits/assignment-risks scans upcoming assigned/confirmed visits using current assignment gates. Owner and scheduler access only. Default horizon 14 days, configurable 1–90 days. Offset and limit apply to scanned visits, not just findings. Continue until next_offset is null. The report exposes the first blocking eligibility reason for each flagged visit, not all reasons, and evaluates live data rather than a fixed snapshot. It is an on-demand review, not a background monitoring service. It does not reassign visits or prevent evidence of care already delivered. Unknown availability and advisory travel/workload warnings are not blocking findings.

Manual screening clearance cannot reactivate a terminated or inactive caregiver. A clinician or scheduler must independently assess actual availability, qualifications and care continuity.

## Migration and verification

Migration 0014 adds availability_windows. The rollback takes an exclusive lock and refuses to drop the column while recorded intervals remain. An independently reviewed recovery plan and the existing two-person migration approval are required before release. The approval has not been supplied.

The migration comparison guard now uses the explicit event base commit, validates that it exists, and fails on missing history, deleted migration files or unapproved direct drop operations. This remains a targeted source check, not an exhaustive SQL safety analyzer.

Checkpoint: 555 backend tests passed in CI run 48172481429; the later availability/risk integration suite passed all 566 tests in run 48173150608. That later run initially failed formatting, corrected in commit 2f337587610573545141138d8409f147bebaec98. The previous migration-check green result was misleading: the Git comparison failed silently. The repaired guard was exercised locally against eight synthetic Git scenarios. Full branch validation and independent approval remain outstanding.

## Next verification

Exercise the two new admin screens against a populated test agency using browser-level tests, verify data export and retention behavior, add risk review for newly discovered scheduling conflicts, consider caregiver self-service and recurrence, and review workload/timezone policy with an authorized operator. No production deployment is authorized by this document.
