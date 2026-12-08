# Workforce availability and assignment revalidation

Development branch implementation. This is not a production release or compliance certification.

## Availability evidence

The agency records explicit available or unavailable intervals in UTC with a maximum of 100 intervals per caregiver. Intervals are half-open, timezone-aware and non-overlapping. Adjacent available intervals can jointly confirm a visit. Any explicit unavailable overlap prevents a new assignment; incomplete or absent evidence remains unknown and is disclosed during matching. Unknown availability does not itself refuse an assignment. This is not recurring rota management or caregiver self-service.

Owner and scheduler roles can replace records via PATCH /v1/caregivers/{caregiver_id}/availability, using expected_windows as an optimistic concurrency precondition. Owner, scheduler, clinical and auditor roles can read via GET. Both are tenant-scoped. Updates are serialized with a caregiver row lock and record the actor and before/after state in the audit log. The admin availability page provides add/remove controls and read-only access for authorized reviewers.

## Revalidation

GET /v1/visits/assignment-risks scans upcoming assigned/confirmed visits using current assignment gates. Owner and scheduler access only. Default horizon 14 days, configurable 1–90 days. Offset and limit apply to scanned visits, not just findings. Continue until next_offset is null. The report exposes the first blocking eligibility reason for each flagged visit, not all reasons, and evaluates live data rather than a fixed snapshot. It is an on-demand review, not a background monitoring service. The report itself does not reassign visits or prevent evidence of care already delivered. It now also checks for overlapping assignments using the same conflict query used by assignment and matching. Unknown availability and advisory travel/workload warnings are not blocking findings.

Manual screening clearance cannot reactivate a terminated or inactive caregiver. A clinician or scheduler must independently assess actual availability, qualifications and care continuity.

## Migration and verification

Migration 0014 adds availability_windows. The rollback takes an exclusive lock and refuses to drop the column while recorded intervals remain. An independently reviewed recovery plan and the existing two-person migration approval are required before release. The approval has not been supplied.

The migration comparison guard now uses the explicit event base commit, validates that it exists, and fails on missing history, deleted migration files or unapproved direct drop operations. This remains a targeted source check, not an exhaustive SQL safety analyzer.

Checkpoint: 555 backend tests passed in CI run 48172481429; the later availability/risk integration suite passed all 566 tests in run 48173150608. That later run initially failed formatting, corrected in commit 2f337587610573545141138d8409f147bebaec98. The previous migration-check green result was misleading: the Git comparison failed silently. The repaired guard was exercised locally against eight synthetic Git scenarios. The later populated rollback test passed. Independent approval remains outstanding.

## Care continuity replacement

The agency admin console now links risk findings to a dedicated replacement page. The current assignment remains in place while the scheduler reviews eligible alternatives. The form requires a reason and an explicit handover confirmation. The existing assignment endpoint accepts expected_caregiver_id and replacement_reason; the service requires both for any change from one assigned caregiver to another. Under the visit lock it rejects a stale caregiver, a past or already-started visit, an existing EVV record, a conflicting booking or failed eligibility checks. A successful replacement resets the visit to assigned (not confirmed), writes the previous and new caregiver IDs and the reason to the existing visit-assigned audit entry, and does not delete the visit.

The checkbox is a human attestation, not automated notification or proof of handover. The service does not know about unsynchronized offline EVV; confirm the original caregiver is not already delivering care before replacement. The expected caregiver is a compare-and-set check, not a full record revision token.

## Export and browser verification

The metadata-driven export previously included password verifiers, decrypted MFA seeds, recovery-code verifiers and webhook signing credentials. Version 2 excludes these direct credential fields before selection, along with MFA replay state and the arbitrary EDI connection configuration as a precaution. The manifest lists the omitted columns; legitimate availability and care data remain exportable. This is a targeted correction, not certification that arbitrary audit or integration payloads never contain secrets. Reconfigure credentials after moving to another system.

The dedicated workforce browser CI job starts the built Next admin console and real API with a disposable PostgreSQL database, seeds synthetic caregivers and an upcoming assignment, changes availability through the UI, reviews and replaces the at-risk caregiver, and verifies the final database assignment. It captures desktop/mobile evidence and checks Spanish navigation. Initial browser run 48181998023 exposed build-time API URL embedding in Next config. The configuration now resolves the API URL server-side at runtime, and workforce POST routes use same-origin relative redirects. Run 48183327680 passed the real browser journey and all 571 backend tests, with seven screenshots archived. The migration approval gate was the only failed job. Backend run 48181617363 passed 568 tests including two replacement integration scenarios. A populated rollback regression and export security regression were subsequently added.

## Caregiver acknowledgment

The assigned caregiver can acknowledge their assignment online via POST /v1/visits/{visit_id}/confirm using expected_updated_at, supplied by GET /v1/my-visits. The visit row is locked before checking current ownership and revision. A successful change moves assigned to confirmed and writes visit.confirmed to the immutable audit log. An identical current confirmed revision returns without another audit write; a stale revision returns 409 and requires a fresh schedule. Replacements reset the visit to assigned. This is acknowledgment, not proof of qualification, notification delivery, clinical handover, or care delivered. Older confirmed records may not have a caregiver acknowledgment audit entry.

The caregiver app shows upcoming visits, offers online confirmation, refreshes when foregrounded or reconnected, and never queues an acknowledgment for later delivery. Existing offline EVV clock-in/out remains independent. The admin scheduling page displays assigned, future visits awaiting confirmation in its existing seven-day UTC window. This is an on-demand queue, not a notification system.

The full-stack workforce test was expanded to start the built caregiver app as well as Next and the real API. It checks the mobile menu, pending-confirmation queue, offline-disabled confirmation, online confirmation, and the resulting confirmed database state. The new regression tests also cover wrong-tenant/role access, stale revisions, reassignment away and back, repeat acknowledgment, and independent EVV capture. New changes require separate CI validation; the earlier 571-test result does not validate them.

## Next verification

Inspect the updated full-stack screenshots and latest test results. Design explicit notifications and escalations for unacknowledged assignments, reconcile unsynchronized EVV after reassignment, consider caregiver self-service and recurrence, and review retention, workload and timezone policy with an authorized operator. No production deployment is authorized by this document.
