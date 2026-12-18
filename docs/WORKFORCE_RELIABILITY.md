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

## Periodic workforce monitoring

The existing tenant-scoped worker registers workforce_monitor (default 300 seconds, minimum 60). It inspects upcoming assigned and confirmed visits in a 14-day window, plus assigned visits whose scheduled start passed within the previous 24 hours. Confirmation warnings become due within CAREOS_WORKER_CONFIRMATION_LEAD_HOURS (default 24, range 1–336). These are operational thresholds, not statutory deadlines. An agency scan exceeding 5,000 visits fails without mutating the queue; worker failure metrics and logs expose that condition. This bound requires scale testing and a pagination strategy before larger deployments.

The worker shares the live assignment assessment with the risk review endpoint. It records workforce.assignment_ineligible (critical) and workforce.confirmation_due (warning) in the existing exceptions queue. One open row per rule and visit is enforced by the existing partial unique index. Repeat passes refresh rows instead of duplicating them. Newly raised and automatically resolved alerts also write immutable audit events with the explicit workforce_monitor source and no human actor. Conditions rechecked and found absent are closed with a system resolution note; cancellation also clears the relevant alerts. Confirmation alerts no longer apply once a visit is confirmed, in progress or completed. Old unresolved findings are retained for human review, not automatically cleared when the time window advances. A manually closed upcoming alert can reopen if its condition persists. Alerts are eventually consistent, not a transaction-time guarantee, and the worker never edits visits or EVV.

The exceptions query now sorts by severity and age before applying its limit. The console shows the displayed versus total count, labels workforce alerts in English and Spanish, and links them to visit review. The pending-confirmation list now uses responsive rows instead of a horizontally scrolling table; the browser test checks its action fits the mobile viewport. This is in-app operational notification only. Email, SMS, push delivery, per-agency threshold policies and offline EVV reconciliation remain separate work.

Verified predecessor: run 48190076129 passed 574 backend tests and ten of eleven CI jobs; the only failure was independent migration approval. New monitor tests cover worker registration, isolation, deduplication, clearing conditions, persistent warnings, overdue discovery, scan bounds and queue ordering. The first monitor revision (run 48197514181) passed 579 backend tests and the real browser journey, including the mobile confirmation action visibility check. Subsequent changes add recent-overdue and bounded-scan tests, immutable system audit records, and a live-monitor browser journey that checks alert creation and clearance. These later changes require a separate completed regression. Intermediate syntax, formatting and line-length findings were corrected.

## Scheduling geometry and availability tools

The scheduling board uses a full 24-hour UTC axis. Half-open visits are clipped to each day and placed in deterministic non-overlapping tracks, including visits carried into the window from earlier days. GET /v1/visits retains its original start-date semantics by default; the scheduling board opts in to overlapping visits. The schedule includes an expandable readable list, and tooltip labels carry the actual date, segment time and caregiver or unfilled state. The pending-confirmation and gap-fill actions remain separate from the chart.

Weekly patterns expand to explicit dated availability intervals over a maximum 90-day date range, respecting the existing total of 100 intervals. Equal start/end times and overlaps are rejected; an earlier end time means the following day. The preview and server action use the same pure expansion function, while the API still validates the resulting windows, compares the original snapshot under a caregiver lock, and records the audit entry. This is not an indefinite recurring schedule, and fixed UTC patterns do not automatically follow local daylight-saving changes.

An explicit absence override replaces only the selected half-open period, preserving unaffected portions of existing windows and adding an unavailable interval. It requires confirmation, previews the affected/resulting record counts, and respects the same atomic availability write and stale-snapshot guard. Removing an absence does not automatically reconstruct the earlier availability; consult the audit trail and record a corrected interval deliberately. No assignment or EVV record is mutated by these tools.

Validation checkpoints:
- Run 48200432372: 582 backend tests passed, including overlap-window semantics and isolation; intermediate TypeScript and formatting defects were subsequently corrected.
- Run 48202501552: admin build and both executable interval checks passed. An earlier browser locator was ambiguous because two forms shared a field label.
- Run 48202677996: 582 backend tests and the expanded real browser journey passed, with 19 screenshots (artifact 16236902292). The browser validated monitoring alerts, overnight/carry-in/concurrent geometry, keyboard tooltip dismissal, weekly creation, duplicate rejection and persisted intervals.
- Run 48203378750: admin build and date-specific absence algebra checks passed. The later live-browser absence and responsive-action checks require their own completed regression.
- A strict Python typing finding in workforce alert resolution was corrected by separating the optional loaded visit from the earlier required visit variable. Final combined CI remains to be verified.

The mobile captures showed hidden action columns and unnecessary form height. Subsequent changes replace the gap and availability tables with responsive records, keep current availability above expandable management tools, and add mobile action-bounds checks. These changes are not covered by the 19-image checkpoint.

## Offline evidence dispute intake

A former caregiver's ordinary clock-in/out is still refused. POST /v1/visits/{visit_id}/offline-evidence accepts a separate, unverified claim only from an authenticated caregiver whose previous assignment is evidenced by a visit-assigned audit entry. The visit is locked, tenant scope enforced, and the original capture time, method, optional coordinates and reason retained in an append-only audit event. The receipt is deterministic per agency, caregiver, visit and device action reference; the stored fingerprint and actor must match on replay. Receipt creation and a critical exception are in the same transaction. This does not modify a visit, create an accepted EVV record, establish that care took place, alter payroll or send anything to an aggregator.

Authorized agency owners, schedulers, clinical supervisors and auditors can inspect submitted evidence through the dedicated review endpoint and screen. Reads are logged as PHI access. Only authorized operational roles can close a case, and a nonblank review note is required. Closure documents a review; it does not adjudicate or amend accepted EVV. Reported timestamps and location remain unverified. Coordinate evidence is sensitive and subject to existing tenant access and agency export controls; retention, data minimization and jurisdiction-specific approval remain open.

The caregiver outbox binds new actions to agency, user and caregiver at capture, before GPS lookup. A different signed-in account cannot flush those actions. Unlinked legacy records remain on the device rather than being assigned to the current user. Cached schedules also require a matching account. IndexedDB writes acknowledge transaction completion, and sequence allocation uses one read-write transaction. On a normal permission denial, the client durably marks that action review-only before sending it to the separate endpoint. Lost responses retry that route. Review receipts remain visible locally and are not pruned as ordinary synced actions; raw coordinate and reason fields are removed from the local receipt after receipt confirmation.

Historical limitation: the original dispute intake did not carry an assignment-specific epoch. The later assignment-generation candidate below addresses the reassignment/restoration scenario, subject to complete regression verification. Unlinked legacy evidence, revoked sessions, deleted visits and claims lacking prior assignment audit records require assisted recovery; no automatic re-attribution. The implementation is not a complete EVV correction, payment hold or vendor reconciliation process. Local account isolation is not encryption or multi-tab/device security certification. Review receipt retention and recovery policy require operational review.

Verified predecessor: run 48204032900 passed 10/11 CI jobs, including all technical checks; migration approval remains the sole failure. The initial dispute integration test passed within the 583-test suite in runs 48206563094 and 48206706955. Expanded read-audit, account isolation, IndexedDB and real offline dispute browser regressions were then added. Intermediate lint findings have been addressed; the later revision requires independent combined validation.

## Next verification

Inspect the updated full-stack screenshots and latest test results. Validate the assignment-generation candidate and design assisted recovery policy, design outbound notifications and escalation policies for unacknowledged assignments, reconcile unsynchronized EVV after reassignment, consider caregiver self-service and recurrence, and review retention, workload and timezone policy with an authorized operator. No production deployment is authorized by this document.


## Assignment epoch candidate

The verified predecessor run 48208066334 passed all ten technical jobs; the independent
migration gate is still failed. This revision derives a generation from the immutable
tenant-scoped replacement history (initial generation zero). The schedule projects that
generation in the same SQL statement as the visit. Device records retain it at capture,
including across asynchronous location lookup and reconnect. The server checks it under
the existing visit lock before creating or completing EVV. An old or missing generation
after a recorded replacement is denied normal caregiver EVV and can enter review;
current-generation evidence remains on the normal route. Older clients before any known
replacement are compatible; unversioned clients after replacement must refresh/upgrade
or seek review. Prior idempotency fingerprints without an epoch are preserved.

No migration is added in this round. The counter depends on complete, append-only
assignment audit history and all replacement writers using the locked assignment service.
It is not an authorization token or proof of actual capture time. Historical changes
outside that history cannot be reconstructed. Review remains unverified and never writes
accepted EVV or payment state. Candidate tests must pass before this is considered verified;
measure schedule-query cost at representative tenant sizes and test the browser upgrade path.


### Regression hardening (9 December)

Run 48330441106 passed 584 backend tests, tenant isolation and the existing workforce
browser journey. Lint import sorting and the caregiver replay fixture failed. The fixture
had reconstructed a request without the new generation. Run 48334248891 then passed
both the caregiver offline browser job and backend tests; lint passed, but Ruff formatting
and independent migration approval remained outstanding. Subsequent commits correct
reported formatting differences and extend the browser journey to independent former and
restored-caregiver visits. The replay fixture now observes and resends the actual wire
payload with caregiver authorization. These checkpoints do not validate later commits.

The review response exposes the device-reported generation and the server generation at
receipt, not the current live assignment. Older receipts lacking either field show an
explicit unknown value. Impossible future generations cannot enter review automatically;
retain the original evidence locally for assisted recovery. A definitive delivery refusal
now remains on the device with a terminal marker, rather than being re-submitted on each
poll. Transient failures remain retryable. No automated reassignment, correction, payment,
transmission, or deletion of unresolved evidence is introduced.

Remaining gates: complete CI at the final head, browser screenshots and human inspection,
production-volume query profiling, independently approved migration review, a supported
assisted recovery process, and retention/device security policy. No release is approved.


## Staff-assisted evidence recovery intake

Verified checkpoint 48335402215 (commit 09e755d): 584 backend tests, 31 caregiver unit
tests, ten caregiver browser tests, and the expanded real workforce browser journey all
passed. All ten technical jobs passed. Independent migration approval remains failed.

A separate recovery report is now available to authorized agency owners, schedulers and
clinical supervisors through the exception queue. It accepts an office ticket reference,
reason, minimal context, optional independently identified tenant visit UUID and optional
device action reference. It explicitly rejects caregiver identity, coordinates and other
undeclared fields. The office reference is case-insensitive and provides tenant-scoped
idempotency; an altered payload using the same reference conflicts rather than overwrites.
The original report is immutable, while the existing exception row tracks operational
closure. Authorized reviewers, including read-only auditors, can read the original report
through a dedicated PHI-audited endpoint. Nonblank resolution documentation is required.

A report is a staff assertion, not an authenticated device claim or an accepted clock
record. It does not restore access, import device data, identify a caregiver, modify a
visit, change payment, initiate vendor transmission or prove that care took place. Unknown
visit and device references may be left blank. No automatic ownership reassignment or
export of local raw evidence is introduced. An authenticated caregiver can see their own
escalated action references; the signed-out screen gives generic assistance instructions
without disclosing any device-specific records. The existing unlinked-device warning
remains. Staff must use an approved identity-verification and device-inspection process
outside this intake. Do not enter passwords, coordinates or medical details in notes.

New tests exercise authorization, cross-tenant visit linkage, immutable report replay,
legacy unknown identity, read auditing, closure and no EVV mutation. A real browser journey
creates and closes a report, captures desktop/mobile screenshots, and checks that the
existing EVV set is unchanged. These are new candidates pending full CI, not verified
release evidence. No migration is introduced. Remaining limitations: no controlled device
extraction or chain-of-custody import, no closed-report search UI, no formal disposition
workflow or retention policy, and no correction/payment/aggregator process. The office
reference is not a credential; keep it internal. Free-text minimization requires operator
training and retention review. No release approval is implied.


## Recovery case history and external custody metadata

Checkpoint 48340938107 at 1a6373d passed all ten technical CI jobs, including 586 backend
tests and the recovery browser journey. Independent migration approval remains outstanding.
The archived workforce browser artifact 16305026203 contains 33 screenshots. A visual
review of six selected screens (five assisted recovery screens and the restored-assignment
review) confirmed the earlier desktop/mobile layout; the mobile forms require vertical
scrolling and the older disputed-evidence resolution label incorrectly said optional.
The label was corrected in this increment. No screenshot from a later commit is implied.

Recovery history has a dedicated tenant-scoped, PHI-audited list endpoint and bilingual
page with open/closed/all filters, exact case-insensitive office-reference search, and
bounded pagination. It returns minimal metadata, not notes or device references. Office
references are internal opaque identifiers, not client names or credentials; exact search
places the reference in the URL. Operators must not encode PHI in these references.

Authorized staff can append preservation requests, investigation notes, external artifact
registrations and external transfer records to the immutable audit trail. The case row is
locked to serialize event creation and closure. The server assigns an increasing sequence;
identical event-reference retries return the original result even after closure, while
changed payloads conflict. New events after closure are rejected. Registration requires
an opaque artifact reference, reported SHA-256 digest and opaque custodian reference.
Transfers require a registered artifact, matching digest and previous custodian matching
the latest recorded custodian; they record the next custodian. These are staff assertions,
not a verified chain of custody: CareOS has no evidence file, does not compute its hash,
and does not authenticate external custody or source identity. No raw data upload, secure
device extraction, file storage, identity re-attribution or accepted EVV mutation is added.

Administrative closure now requires a structured disposition and nonblank note. The four
values are external_followup, evidence_unavailable, duplicate_report and
referred_for_correction. None authorizes a correction or payment. Historical closures
without a disposition are explicitly labeled. Only the latest 200 events appear on the
detail page; earlier records remain in the immutable audit trail. Full timeline pagination,
formal investigation review and authorized reopening are outstanding.

Intake and investigation forms retain input and the same retry reference while mounted
after failed requests. The draft is not persisted in local storage; navigation or full
reload can discard it. Contextual custody fields appear only for registration/transfer.
New API and browser regressions cover history, role and tenant boundaries, replay,
reported digest/custodian continuity, closure, invalid-transfer draft retention and the
unchanged EVV record set. Intermediate CI found lint issues, old closure fixtures without
a disposition, and a browser navigation race; later changes address these findings.
Final combined CI and visual inspection of the new screens are required before acceptance.
No new migrations, production deployment, compliance approval or release authorization.


## Independent EVV correction proposal review

Recovery-history checkpoint 48345635647 (5fa4f91) passed 587 backend tests and nine
technical jobs including the expanded real browser journey. Ruff format check failed
on three formatting differences in one test file; those were addressed subsequently.
Migration approval remains outstanding. Artifact 16306447656 contains 35 screenshots.
Four recovery screenshots (history, custody log, closed report and mobile intake) were
visually inspected; desktop forms are lengthy but contextual fields and closed state
are visible. This does not establish the visual quality of the newer correction screens.

The new correction-review workflow is deliberately a proposal/independent review, not
an EVV write path. An authorized agency owner, scheduler or clinical supervisor can
request a time-only proposal from a closed disputed-evidence case or a closed recovery
case with referred_for_correction disposition and an independently linked visit. The
visit association comes from the immutable source report. Unknown links are rejected;
caller-supplied visit or caregiver identity is forbidden. One proposal per source is
permitted, with same-actor exact retry replay. Proposed timestamps must be timezone-aware,
ordered, nonfuture (five-minute tolerance) and differ from an existing complete EVV pair.

The service locks the source case and visit, then the EVV row, and captures an immutable
baseline of assignment generation, scheduled times, caregiver, visit status, accepted
clock times, and transmission status. A server-only fingerprint includes all EVV columns
and care-plan identity; raw coordinates, vendor payloads and fingerprints are not returned
by the correction API. The source case links to the proposal. Independent review is
restricted to a different owner/admin or clinical supervisor. The reviewer can endorse
for external review only or reject, with a rationale and explicit review-only confirmation.
Endorsement fails if the visit or EVV baseline changed; rejection remains possible. The
case lock serializes decisions and same-actor identical retries return the original result.
Generic exception resolution cannot close a correction review. Request/decision audit
records are append-only; reads are PHI-audited. No identity re-attribution, EVV mutation,
claim generation, payroll change, aggregator transmission or verified provenance is implied.

The bilingual request and review screens show the original source link, baseline, proposed
times, and separately attributed decision. Staff must inspect source evidence and any
assignment conflict separately. Form drafts persist only while mounted. API regressions
exercise role/tenant isolation, duplicate proposals, self-review, stale baselines,
concurrent decisions and acknowledged EVV invariance. The browser suite includes two
separate staff accounts and a restored-assignment source, with planned desktop/mobile
captures. Final combined CI and visual inspection are still required; earlier intermediate
runs found a form syntax issue and Ruff formatting failures, corrected in later commits.
No database migration or deployment is added. Remaining: full correction history/search,
controlled superseding/reopening, independently verified custody, approved actual
correction execution with payer/aggregator-specific rules and payment reconciliation,
representative concurrency/load testing, retention controls and independent release approval.


## Correction register and revision lifecycle

Independent review checkpoint 48348206846 (dcff35e) completed all ten technical jobs:
590 backend tests, ten caregiver browser tests and the real workforce browser journey.
Migration approval remains outstanding. Retrieved artifact 16308341859 (40 screenshots)
and inspected all five correction screenshots: request, desktop review, mobile review,
self-review blocked and recorded decision. Desktop comparison and mobile containment
were readable. Mobile detail was lengthy and timestamps were raw ISO values; the new
layout promotes localized UTC clock-time comparison and calculated timestamp duration,
corrects the server assignment-generation label, and groups original metadata in a
collapsible section. Timestamp duration is not payable or approved time.

The correction register exposes minimal tenant-scoped status and revision metadata to
existing read roles. It supports current/all/pending/endorsed/rejected/superseded filters,
exact correction/source UUID search and bounded pagination (1–100, offset 0–10000).
Listing is PHI-audited; reasons, baselines, custody information and vendor payloads are
not included. Offset pagination can shift under concurrent inserts and is not an export.

Only owner/admin and clinical supervisors can supersede the current revision with a
new time proposal and nonblank replacement reason. Source and current revision locks
serialize replacements; the visit and EVV baseline is refreshed. An identical proposal
against an unchanged baseline is rejected unless its supporting rationale changes.
A request reference cannot be reused anywhere in a source chain. No-op accepted clock
pairs remain rejected. The previous proposal's decision is never overwritten: its
queue status is superseded, it links to the replacement, and a pending revision is
administratively closed without inventing a decision. The replacement starts pending
and requires a different authorized reviewer, regardless of previous endorsement.
Historical decisions are clearly labeled and cannot serve as current authorization.
Identical same-actor supersession retries return the original replacement; the original
creation retry still returns revision one. Competing replacements and new decisions
on superseded pending revisions are rejected. Version-one audit entries remain keyed
by source ID; later revisions have separate audit entity IDs and immutable entries.
No schema migration, identity re-attribution, execution, payroll, claims or vendor writes.

New API regressions cover preserved endorsement, actor restrictions, source pointer,
search/pagination, duplicate references, stale pending revisions, concurrent replacement,
new independent review and exact EVV invariance. Browser regression traverses predecessor,
replacement, current/all register filters and independent rereview. Intermediate CI
identified a nested conditional lint warning and an ambiguous shared acknowledgment
selector; fixes committed. Final combined run and latest screenshot inspection required.
The immutable source link is a reported association, not independent identity verification.
Multiple distinct sources can still refer to a visit; execution must reconcile all of
those before an authorized write can be designed. No deployment or release approval.


## Visit-level correction reconciliation

Revision checkpoint 43838a2 (run 48358271244) completed all ten technical jobs;
independent migration sign-off remains outstanding. Downloaded artifact 16311686959
(44 screenshots); visually inspected replacement, historical decision, register and
replacement decision. The localized comparison is clearer. The green historical notice
was misleading; replaced with InfoNote, and submission failures use ErrorNote.

A correction endorsement is deliberately per source and never authorization to execute.
The visit reconciliation workspace now derives its source list from tenant-scoped
immutable recovery and dispute audit records for the requested visit. It compares
current proposal revisions, counts distinct non-rejected clock-time pairs, and checks
the accepted baseline and proposal decision records. Open investigations, missing
referred proposals or legacy dispositions, pending review, stale endorsements,
inconsistent revisions, no linked sources, and a source count above 100 block recording.
The count is bounded; unlinked evidence is not discovered or implicitly attributed.

Linked recovery intake, source closure, correction creation, replacement and decisions
serialize on the visit lock. Reconciliation takes that visit/EVV lock without taking
source locks, then reads the source/revision/audit state. An opaque snapshot token binds
the baseline fingerprint, visit update time, source set, status and audit references.
The server rechecks the snapshot and role at decision time. An owner/admin or clinical
supervisor who did not request any current proposal may record a single decision per
snapshot: select one current independently endorsed, fresh-baseline candidate for
separate external review, or select no candidate. Rationale and explicit review-only
acknowledgement are required. Same-actor exact retries return the prior decision;
competing decisions and stale tokens conflict. New linked evidence or changes to
visit/EVV or proposal state invalidate the latest decision without deleting it.

The decision stores an immutable snapshot and append-only sequence. Audited history
uses sequence cursor pagination and exact decision lookup, and the bilingual UI exposes
current sources, original-case links, comparison, blockers, decision history and
read-only historical snapshots. No payroll, claim, transmission or accepted EVV write
is introduced. Reconciliation can be performed by the individual independent proposal
reviewer; this is a review-only step, not a separately approved execution authority.
External follow-up dispositions remain administrative; the workspace cannot establish
that external actions have finished or that a reported event occurred. Actual correction
execution needs payer/vendor contract rules, verified evidence, identity resolution,
financial reconciliation, independently approved authority and an execution model.

Added API regressions for conflicting sources, missing/pending cases, role and tenant
isolation, exact concurrent replay, competing decisions, new-source invalidation,
stale endorsements, supersession, cursor history, immutable snapshots and acknowledged
EVV invariance. Extended real browser regression for two distinct sources with competing
time pairs, open-source blocking, independent reconciliation and historical inspection.
Latest combined CI is required. Intermediate lint issues were corrected; do not claim
new reconciliation visual verification until actual browser artifacts are available.

Intermediate reconciliation run 48359307844 (270ae92) passed its expanded real browser
journey (25.16 s); artifact 16311829609 contains 48 screenshots. Inspected blocked,
desktop, mobile and recorded reconciliation views. The conflict notice in that build
was green; the subsequent InfoNote change corrects the misleading success signal.
History-specific screenshots and final combined regressions remain outstanding.
The subsequent lint run 48360350769 passed Ruff lint but requested one function
signature formatting change, now applied.


## Phase-one correction impact assessment and internal handoff

Corrected reconciliation checkpoint a26515c (48362862314) passed all ten technical jobs,
594 backend tests and real browser including immutable reconciliation history. The sole
failed gate was independent migration approval. Artifact 16313716311 contains 50 screenshots;
inspected six reconciliation captures including historical decision snapshot. Amber warning
and history are clear. Mobile source comparisons remain lengthy; the later layout groups
clock-in/out in two bounded columns and keeps baseline status visible.

Project alignment: the roadmap and billing model explicitly defer Phase 3 claims,
payroll and payer-specific business logic until specialist review. No billing, authorization
consumption, claim, remittance, documentation or payroll table is queried or written by
this Phase 1 service. Instead the impact view reads existing visit/EVV fields and global
aggregator reference metadata, exposes presence of the visit's authorization link,
service state, payer type and service code, and computes exact timestamp differences in
seconds from the currently selected proposal. Missing recorded times produce null deltas;
none are treated as zero. Timestamp differences are not worked, payable or billable hours.
No units, rates, currency amounts, financial balances or external status are inferred.

Local transmission exposure is classified as no local record, local record with no
transmission evidence found, possible external exposure, or locally recorded acknowledged.
Attempts, prior transmission time, reference, snapshot and response presence are considered
conservatively. No raw vendor IDs, coordinates, payloads or credentials are returned. The
current state's aggregator mapping and submission-sandbox flag are reference metadata only,
not historical routing, external verification or correction-protocol approval.

Every assessment has execution_allowed=false and applied=false. Six persistent execution
blockers identify missing evidence/identity verification, approved authority, payer rules,
financial assessment, external verification and validated correction protocol. These are
not satisfiable through this workflow. A current eligible selected reconciliation is
required to record a separate internal documentation handoff, not an authorization or
external dispatch. Owner/admin or clinical supervisor can record it; the reconciliation
reviewer may also document the handoff. Server derives all data and rechecks a token bound
to the current reconciliation, local baseline, authorization link and mapping version.
The visit and EVV lock serialize the handoff with related state changes. The mapping is
read as current reference metadata, not locked across future global mapping changes.
Same-actor identical retries return the original audit ID; competing handoffs over the
same snapshot are rejected. New evidence, changed baseline or mapping changes can invalidate
current handoff status without deleting history. Audit records contain a minimal snapshot,
sequence, actor and rationale; history uses bounded exclusive sequence cursor and exact
tenant/visit-scoped lookup. Reads are PHI-audited. Bilingual current and historical screens
link to selected proposal and exact reconciliation decision. No outbound communication,
file export, actual execution or payment authorization occurs.

Three API regressions cover acknowledged EVV invariance, timestamp delta semantics,
local/possible external/missing exposure, no-selection blocking, strict request schema,
role/tenant isolation, stale and concurrent retry semantics, immutable history and pagination.
Extended browser journey records a handoff for a visit with no EVV record, inspects history,
and checks database invariance. Final combined CI and fresh visual inspection required.

An additional synthetic financial-lineage noninterference regression seeds a paid claim,
claim line, remittance and authorization through test fixtures only. It compares all
columns of those records, the visit and accepted EVV before and after the workflow and
checks that private financial/EDI fields are not returned. This is not Phase 3 functionality.


## Recovery association and independent external digest observations

Impact checkpoint fb3d399 (48365005017) verified all ten technical jobs, 598 backend
tests including paid-claim and authorization noninterference, and the full workforce
browser journey. Retrieved artifact 16314362682 (54 screenshots), inspected four impact
screens and compact mobile reconciliation. Independent migration approval was the sole
failed gate. The impact screen remains lengthy on mobile.

The original recovery intake is immutable. An open, originally unlinked report can
receive a candidate visit UUID and documented rationale. The server resolves it within
the tenant and snapshots scheduled timestamps and a visit fingerprint. A different
owner/admin or clinical supervisor must confirm or reject the request. A changed or
missing visit cannot be confirmed; rejection permits a fresh request. Pending association
blocks source closure and candidate-visit reconciliation. The request and decision
serialize on source then visit locks; reconciliation locks visit only. Rejected requests
leave no effective link but increment the visit's append-only association event count,
preventing old reconciliation tokens from becoming valid again. Confirmed association
is a separate administrative link, verified against request and decision audit records,
not a rewrite of the original report or proof of identity/care. Existing original or
confirmed links cannot be changed. Closed unlinked reports are not reopened. Incorrect
confirmed links need a separate governed contest/revocation workflow before operational
release. No automatic discovery or identity attribution.

External artifacts remain metadata only. A different authorized senior staff member
from both registration and latest transfer actor can record an observed SHA-256 digest
for the current custody-event sequence. Server compares strings, records both digests,
match/mismatch, actor, rationale and immutable observation ID. The optional browser
helper computes SHA-256 on a selected file up to 25 MiB in browser memory; the unnamed
file input is cleared, and the form only sends the digest and review metadata. No file
bytes, filename, upload, storage, external network fetch or server-side digest verification.
A matching digest does not establish file authenticity, custody, provenance or identity.
A transfer makes previous observation stale. Any recorded mismatch remains a permanent
referral blocker for that report; a later match cannot erase it. Registered artifacts
must all have current matching observations before correction referral. Review bounds
are 500 custody events and 500 observations; overflow blocks referral. Administrative
external follow-up/evidence unavailable/duplicate closure remains possible but does not
verify the evidence. The same integrity guard applies to legacy referred reports at
correction creation, replacement, endorsement and visit-level reconciliation. Existing
closed reports with missing checks fail closed; no reopening or silent remediation.
Original custody-event retry now requires the same actor. History for association and
digest observations uses bounded exclusive sequence cursors and audited reads.

Association checkpoint 754bb71 (48366912459) passed 600 backend tests and its real
browser journey; import sorting failed and was corrected in a later commit. Retrieved
artifact 16312994569 (57 screenshots), inspected pending, independent-review and
confirmed mobile screens. Raw timestamps/repeated IDs were simplified afterward.
New regression coverage includes race/replay, cross-tenant denial, stale candidate,
rejection invalidation, preserved intake, digest matching/mismatch, stale transfer,
legacy referral bypass, no raw-file browser submission, and history. Combined final
verification and visual inspection of digest/history screens remain required.
No new migrations, actual evidence storage, accepted EVV mutation, financial action
or vendor transmission. See API specification and release gates.

Intermediate run 48368506839 passed the expanded real browser journey (23.84 s),
including local SHA-256 computation and inspection of the submitted multipart body:
synthetic filename and bytes were absent, digest present. Retrieved artifact 16315374802
(61 screenshots), inspected digest observation, match, digest history and association
history. Both history captures were 438 px wide at a 390 px viewport because action
links did not wrap. Shared action-row wrapping is now corrected and browser assertions
require viewport containment. The digest case view remains lengthy on mobile. Later
run 48368972509 identified two response-model type conversion errors; converted UUID
and nested schema explicitly. Final combined verification remains required.


## Association safety holds and recurring workforce visit review

Evidence checkpoint 2e38801 (48369549434) verified 603 API tests and all ten technical
jobs, including legacy integrity gate and viewport containment. Artifact 16317961242
contains 61 real screenshots. Both inspected history views measured 390 px, fixing
the earlier 438 px overflow. Migration sign-off was the sole failed gate.

Safety hold: any authorized workforce writer can document concern about a recorded
visit association (original intake or subsequently confirmed), including a closed
report. Source then visit lock immediately serializes the hold with reconciliation.
A different owner/admin or clinical supervisor must resolve the hold. They can uphold
the original link or permanently withdraw it from review eligibility. Exact same-actor
replays return original receipt. A pending hold blocks source closure, new correction
creation, replacement, endorsement, reconciliation and current impact handoff.
Rejection of an individual proposal remains allowed; its decision is immutable.
Upholding re-enables the original link but requires fresh visit reconciliation and
handoff because audit event count changes the token. A withdrawal retains original
report, association and proposal history while excluding that report's candidate
from reconciliation. If no active sources remain, reconciliation fails closed.
Other independently eligible sources may be selected only on a fresh snapshot.
No reassignment/reopening of withdrawn reports; further investigation requires a
separate documented report. This applies to staff-assisted recovery, not automatic
EVV or offline assignment-dispute attribution. The hold reviewer may be the original
association reviewer, but not the hold requester; future operational policy may
require a third actor. Missing historical visit prevents hold/decision until separately
investigated; no silent bypass. No accepted EVV, payer, payroll or external mutations.

Safety checkpoint 4eeb896 (48382728338) passed 605 backend tests and the post-closure
real browser hold journey; Ruff issues corrected later. Artifact 16324453763 contains
65 screenshots; four hold captures inspected. Mobile history fits; mobile report
review exceeded 3300 px vertically. Later revision moves active/withdrawn safety
panel to the top, labels original confirmation as historical and distinguishes
withdrawn proposal history. Final visual validation required.

Workforce rota review: existing care plans persist anchored RRULEs and the visits
generated from them. New read-only preview classifies each planned occurrence as
new, existing, cancelled (preserved), duration changed (preserved), or conflict.
Overlaps are checked within the selected plan, including active visits spanning
the window start and collisions between missing recurrence occurrences. Cancelled
rows are not regenerated. Existing duration differences are shown without mutation.
The expansion uses existing bounds (500 proposed visits, 100000 scanned occurrences)
and a 2000 existing-row bound; overflow fails closed. Preview token covers plan
metadata, recurrence, window, duration, service-code configuration and relevant
existing visit IDs/times/status/version. Plan lock serializes generation; preview
recomputed under it, stale confirmation rejected, only missing nonconflicting
visits inserted as open/unfilled. Web route requires explicit token and acknowledgement.
Legacy direct API without token remains compatible but overlap guards still apply.
No cross-plan client conflict check, recurring caregiver assignment template, DST/
local-time rule handling or schedule-edit/replacement policy added. UTC convention
preserved. This is a plan-scoped review, not evidence of eligibility or billable time.
Bilingual dedicated client rota page includes grouped occurrences, status counts,
refresh and confirmation. Synthetic browser exercises existing duration mismatch,
cancelled occurrence, one new visit, regenerated no-op, and actual database invariance.
New regression tests cover tenant isolation, stale and racing confirmations, no
mutation of existing records, missing occurrence overlaps and existing overlaps.
No new migrations, deployment or release approval. Combined verification required.


## Recurring caregiver preferences and explicitly reviewed assignment batches

Prior rota-generation checkpoint d4852cb (48385390862): 607 backend tests and all
ten technical jobs passed; corrected same-origin redirect and actual creation/no-op
regeneration verified. Artifact 16326951610 (68 screenshots), inspected rota desktop,
mobile, regenerated and top-of-report safety hold. No migration approval.

Current increment persists one preferred caregiver per UTC weekday, with a bounded
effective date range and rationale, as immutable care_plan_rota configuration events.
Each replacement has a monotonically increasing version and expected_version guard,
tenant-checked caregiver IDs and exact same-actor request replay. Empty rules retire
preferences; no existing assignment changes. This deliberately uses the existing
append-only audit store rather than a new table/migration. Index/query performance,
retention policy for operational configuration and a future dedicated projection need
design review before production scale. No scheduled background assignment job.
Templates express preference, not confirmed availability or clinical eligibility.

Review operates on up to 100 persisted visits within a 31-day UTC window. Only future
open/unassigned visits without recorded EVV, inside plan/template dates, with a
preferred caregiver, confirmed availability, passed existing credential/exclusion/
employment gates, and no overlapping caregiver or batch conflict are eligible.
Same-client overlaps on other care plans are held for manual review, because
simultaneous care can be legitimate; ordinary manual assignment policy is unchanged.
Generation and batch application share plan->client locks; application locks visits
in ID order, then caregivers in ID order, before rechecking current evidence. Credential
additions serialize on caregiver lock. The snapshot binds template, visit state,
caregiver version, credential eligibility evidence and cross-plan collisions. Exact
same-actor replay returns original receipt; competing stale previews fail closed.
Eligible rows are assigned through existing service.assign_caregiver in a single
transaction, with individual assignment audit events and one immutable batch snapshot.
Skipped rows are not modified. Assignment is not caregiver confirmation or accepted EVV.
No arbitrary bulk editing/replacement, no travel feasibility or overtime/pay calculation,
no local-time or DST rules. Simultaneous changes through unsupported direct database
writes are outside the application lock contract.

Read-only template/version and batch history use bounded exclusive sequence cursors
and PHI-audited reads. Batch detail retains the original review snapshot, requested
window, actor, exact applied IDs and skipped count, not current status. No new migrations.
UI has explicit confirmation, retained mounted drafts on failure, English/Spanish
labels, weekday summaries, exception groups and separate historical views.

Checkpoint 7ed2907 (48407533092) verified 610 backend tests and all ten technical jobs.
Independent migration approval remains outstanding. Intermediate 94259e2 run 48407323402
also verified 610 tests and full recurring-assignment browser; artifact 16336700607
(72 screenshots), inspected four recurring assignment screens. Desktop editor/readable
review and 390px mobile containment verified; history was too long (2568px) and
success notice incorrectly warning-coloured. Later changes separate histories from
live review, collapse saved weekly summary, use appropriate success notice, and expose
batch receipt. Combined validation of these last changes remains required.

Release blocker discovered: the admin-web npm install log in job 148670236152
explicitly reports Next.js 15.1.6 security vulnerability and six audit vulnerabilities
(five high, one critical). Existing dependency/secret scan passed, so it does not
establish that JS dependencies are safe. Upgrade with regenerated lockfile and run
full regression/security audit before operational release. No dependency change or
claim of remediation in this increment.


## Local recurrence and cross-plan generation review (development candidate)

New plans can explicitly select an IANA timezone; absent timezone retains UTC.
Local recurrence uses the plan's calendar and wall-clock start, converts unique
occurrences to UTC, and rejects DST gaps and folds within the requested window.
Durations are elapsed minutes. Local mode accepts a single plan-anchored RRULE
and requires a reviewed preview token. Existing visits are preserved. New
occurrences overlapping other active plans for the same client are held for
manual review, not automatically scheduled. Generation retains plan/client locks.

Recurring preference weekdays and review windows use the same plan timezone.
Persisted timestamps and availability evidence remain absolute instants.
Credential assignment gates conservatively require validity on both UTC and plan-local
service dates, including both endpoints of required credential coverage. Availability
editing, EVV display and the agency-wide schedule retain UTC; local compliance policy
requires separate review. No payer/state compliance certification is implied.

Migration assessment: MIGRATION_AVAILABILITY_REVIEW.md. Independent approval
remains outstanding. Dependency promotion 17af80f passed mandatory audits with
zero findings for all three applications, 610 backend tests, admin/public
builds and workforce browser. Offline reload fixes 558d11b and 6397e37 passed 31 caregiver unit tests and all ten browser
tests in run 49170206943, including the formerly failing cold-start test. The full
technical run passed except independent migration sign-off. New local scheduling
changes have their own validation pending.


## Reviewed bulk rota editing (development candidate)

Plan-scoped editing selects at most 50 future unassigned persisted visits. Each
selected visit can be cancelled or moved by an explicit offset-bearing instant
within 31 days, preserving elapsed duration and source task/service metadata.
Moves cancel the original and create a linked open replacement; cancelled
occurrences cannot be silently regenerated. Existing or reserved recurrence
starts and same-client active overlap are blocked. Preview binds selected rows,
plan revision, request and relevant collision rows; commit rechecks under
plan/client and source-visit locks. All rows apply in one transaction or none.
Same-actor exact request replay returns the original immutable receipt; altered
or stale requests conflict. History is tenant-scoped and PHI-audited.

The editor does not alter assigned, started, EVV-linked, authorization-linked
or offline-reference visits. No vendor, payroll or claim action is initiated.
It checks persisted visits and reserved starts of the selected plan, not the
duration of every future unmaterialized recurrence. The UI exposes exact
before/after instants in the selected timezone, with elapsed-minute shifts,
explicit confirmation, history, and retained request reference on retry.

Implementation and real database/browser tests are committed; final validation
remains required. No new schema migration or independent approval.


CI throughput: dependency candidate generation is now manual-only because
audited lockfiles are committed; the mandatory dependency scan and application
checks remain on every PR. The newest PR revision supersedes older running
CI revisions for that PR only. Main-branch runs are not cancelled. Existing
migration sign-off and isolation requirements are unchanged.


## Protected caregiver replacement (development candidate)

A distinct review mode replaces caregivers on future assigned or confirmed
visits without changing visit identity, time or service metadata. The request
must name the expected current caregiver and a distinct replacement. A batch
cannot mix caregiver replacement with cancellation or time moves. Target
availability must be confirmed and the ordinary credential, employment and
exclusion gates must pass. Existing bookings and competing batch targets are
blocked; swaps/cycles are deliberately unsupported. EVV, authorization and
offline-reference records remain protected.

The preview includes the current assignment epoch and target evidence; apply
locks source visits then target caregivers in sorted order, rechecks the
snapshot and uses the ordinary audited replacement service. New confirmation
is required and the existing assignment epoch advances. Historical receipts
preserve the original and new caregiver IDs. Displayed names are explicitly
from the current roster. No notification delivery, assigned-visit time move,
unassignment or financial mutation is implied.

Tests cover mixed-mode rejection, unknown availability, cross-tenant target
denial, stale and replayed requests, competing targets and epoch progression.
A real browser journey covers both edit modes and historical receipts.


## Verified workforce checkpoint

Run 49172905056 at 2926ffa completed 630 backend tests and all ten technical
jobs, including the real browser bulk move and caregiver replacement journeys.
Migration approval remains separate and outstanding.

## Synthetic evidence vault

An opt-in local/test-only encrypted copy and independent byte-verification
prototype is implemented separately from existing external digest observations.
See SYNTHETIC_EVIDENCE_VAULT.md for exact controls, API, migration assessment
and production restrictions. No real clinical upload/download, referral or
accepted EVV effect is authorized. New tests and combined CI remain required.


Visual inspection of artifact 16700617150 (run 49172905056) covered five
actual bulk-edit screenshots: desktop selection, mobile move review and
receipt, mobile caregiver replacement review and receipt. At 390 px the
review documents measured 2007 and 2104 px in height; the duplication of
selection controls above the reviewed changes was the primary usability
issue. The next revision renders only the review once prepared, retaining
the selection and reason in mounted state behind an Edit selection action.
The new confirmation remains explicit and a revision clears the old preview.
Fresh screenshots and regression verification are required for this change.


## Verified synthetic evidence and mobile review checkpoint

Run 49173746210 completed 636 backend tests, tenant isolation, browser workflows,
dependency/security scans and builds; two formatting diagnostics corrected
subsequently. Migration approval remains outstanding. Artifact 16701636226
confirmed review height reductions at 390px width: move 2007 to 1337px, caregiver
replacement 2104 to 1327px. The new selection-edit round trip passed.

## Webhook delivery reliability and recovery (candidate)

The worker commits each delivery outcome independently and has a 90-second
drain budget and 10-second total receiver deadline. It does not read response
bodies, follow redirects or use implicit environment proxies. Exception text
is not persisted. Subscription locking serializes disable/pause and delivery
outcomes, and removed event subscriptions no longer receive queued events.
At-least-once semantics remain: an interruption after remote acceptance but
before local commit can still require receiver deduplication.
DNS preflight is not connection pinning; production egress restrictions and
independent SSRF review remain necessary.

Owner/admin can explicitly requeue a recently exhausted delivery once, using
expected attempt count/time, reason, and duplicate-risk acknowledgement. Same
delivery ID and payload; previous attempt count and last HTTP status are retained
in immutable audit. Requires an active subscribed destination and age <=7
days. No inline network request, no automatic reactivation or replay of a
delivered event. Exact same-actor retry returns the original receipt.

Financial prototype remains offline and synthetic. See
FINANCIAL_RECONCILIATION_LAB.md. No real billing model integration without
the mandated certified coding/billing consultant review.


Run 49175111377 at 5d98dc7 passed 663 backend tests and nine technical
jobs; only a test line-length violation remained (corrected next). Migration
sign-off remains outstanding. Notification operations now provide a bilingual
owner/auditor view of recent filtered delivery states, server-calculated
recovery eligibility and recorded receipts. Owner recovery requires explicit
reason and duplicate-risk acknowledgement; an uncertain response retains the
same request. No destination URL credentials, payload or signing secret are
rendered. The page is not a full history or subscription creation interface.


The notification console additionally supports reviewed pause/activation.
The server checks expected subscription status and failure count under the
same lock used by delivery; stale reviewed state conflicts. Legacy API
clients may omit the new fields. Only explicitly selected delivery metadata
is serialized into client controls, not legacy error strings or raw URLs.
Browser tests now cover pause, activation, recovery, durable receipt,
read-only auditor and Spanish localization. Verification is pending.


The destination preflight now rejects malformed authority, user information,
fragments and ambiguous URL syntax at registration and delivery. Production
DNS failures, empty answers and any non-global or multicast address fail
closed. Creation preflight runs off the async request loop under a deadline.
New subscription audit records retain the host rather than raw URL; legacy
audit records and raw API responses are not retroactively redacted. DNS
re-resolution by the HTTP transport remains a deployment egress risk; these
checks do not replace a verified outbound firewall or connection pinning.
Synthetic DNS tests cover mixed public/private answers and lookup failure.


## Verified notification operations

Run 49176998533 at 63ce345 passed 681 backend tests, all application builds,
the full workforce/notification browser journey and isolation/security
checks. One test formatting diagnostic was corrected. Artifact 16702576494
contained desktop and mobile review, mobile receipt and Spanish auditor
screens. Visual review found no viewport overflow; the mobile review was
1450px tall and the receipt 1276px. Desktop controls remain quite wide.
Independent migration approval is outstanding.

## Assigned-visit move with release (candidate)

A separate reviewed batch mode requires the expected current caregiver
and a new start, plus acknowledge_assignment_release. Only future assigned
or confirmed visits without EVV, authorization or offline references are
eligible. The original is cancelled, its assignment cleared, and a linked
open visit of equal elapsed duration created with unchanged tasks and
service metadata. The old caregiver ID and status are preserved in the
immutable cancellation audit and batch receipt. Existing overlap, recurrence
and snapshot checks remain. Old clock-ins cannot be applied to the cancelled
identity; historically released caregivers can submit disputed offline
evidence for human review. Evidence does not transfer to the new visit.
Fresh assignment/confirmation is necessary, and neither a notification nor
financial action is implied. Real browser and database tests were added;
combined verification remains outstanding.


## Notification failure escalation (candidate)

The worker creates warning-severity operational exception records when
a delivery exhausts its retry cycle or a subscription is automatically
disabled. Each entity/rule has one open warning; intentional pause or
event removal alone creates none. A requeue or activation does not clear a
warning. A 2xx receiver response closes the matching delivery warning and
any disabled-subscription warning for that destination, but leaves other
failed deliveries open. Receipt means HTTP acknowledgment, not downstream
processing. Owner/admin may explicitly document external follow-up and
close a warning; other operational roles cannot close it. The existing
queue links owners/auditors to notification monitoring without exposing
payload or endpoint credentials. Alerts and closure events commit with
the worker's delivery transaction. No clinical compliance finding, EVV
mutation or new external notification is inferred.


The notification console now supports exact delivery links from escalation
records and keyset pagination through retained delivery history. Stable ordering
uses the original creation timestamp and UUID tie-breaker. It displays 50
records per page, with filters preserved; pagination is not a frozen snapshot.
Desktop subscription controls and delivery review use a two-column layout,
with stacked mobile fallback. New API and browser tests cover cursor ties,
foreign subscription/tenant exclusion and exact lookup. Fresh visual
verification and production-scale query profiling remain required.


## Caregiver schedule change notices (candidate)

Released and replaced assignments issue a recipient-scoped, immutable notice
in the same transaction as the schedule mutation. No client name, address,
new caregiver identity or reason is included in the caregiver projection.
Only original visit times, change type and issue timestamp are shown. Up to
50 unread records are returned oldest first; further notices remain unread.
Acknowledgment is an explicit idempotent caregiver action, serialized on the
recipient row; it records reading, not care delivery or shift acceptance.
The app keeps notices in memory only, marks failed refreshes stale, and
requires connectivity for acknowledgment. Foreground refresh checks the
schedule and notices each minute, and schedule response ordering is guarded
against stale concurrent responses. No push, SMS, email, receipt of an alert
while the app is closed, or staff follow-up dashboard is claimed. Pre-existing
historic changes are not backfilled. Production-scale audit query profiling
and independent regression/visual verification remain required.


The next increment adds an administrator/scheduler/clinical-supervisor/auditor
read-only register scoped to a selected caregiver. It distinguishes issued
notices from explicit acknowledgment receipts, provides unread/all filters
and bounded cursor navigation, and reminds staff to contact caregivers
directly for urgent changes. It does not allow staff to acknowledge a
notice on behalf of a caregiver. Staff access is audited. New API and
browser checks cover the register; full validation is pending.


## Historical reconstruction and external notification readiness

Historical reconstruction is owner-reviewed and source-linked, scoped to
one caregiver and a completed interval of at most 31 days/500 records.
Original visit times are taken from preserved source occurrences; records
without reliable future-at-change times are reported as unverifiable.
Reconstructed history is not an unread live notice, cannot be acknowledged,
and never triggers an external event. New live notices link the exact source
audit ID; legacy notices are matched by original visit/type/transaction time.
No production history has been modified.

Live notices now enqueue an optional signed caregiver.schedule_changed
gateway event using the existing delivery/retry/exception infrastructure.
Payload contains opaque notice and caregiver identifiers plus status only.
The additive enum migration retains its unused label on rollback and refuses
downgrade while gateway records or subscriptions exist. No email, SMS or
push provider is configured or approved; actual channel delivery still
requires agency setup, consent, contracted receiver and verified egress.


The staff register includes an owner-only reconstruction panel: UTC interval,
review of original source references and counts, explicit history-only
acknowledgment, and reviewed application. Staff cannot send or acknowledge
old records. A stale or uncertain apply response requires a fresh preview.

## Historical reconstruction integrity review (16 December 2026)

Verified predecessor 8241b89: run 49228695835 passed 687 backend tests,
ten technical CI jobs and the real workforce browser (37.89 seconds).
The migration upgrade/downgrade/upgrade and model check passed; independent
destructive-migration sign-off alone failed. Artifact 16723378784 contains
86 files. The mobile live register and empty reconstruction preview were
visually inspected at 390px; no horizontal overflow was visible.

Candidate hardening:
- New assignment/release source audits preserve the original time pair.
  Historical review explicitly prefers this immutable snapshot, labels
  legacy retained-visit times separately, and refuses partial/invalid times.
  Existing reconstructed records without provenance display an unknown source.
- All source dispositions are bound to the reviewed token, including skipped
  and already-recorded sources. Matching existing history is bounded; owners'
  previews and recording operations leave a metadata-only PHI-read audit.
- Positive browser journey covers explicit confirmation, reconstructed
  history, replay, unread exclusion and source linkage. Database tests
  exercise a changed unverifiable set, legacy transaction-time matching,
  snapshot precedence and both populated gateway downgrade refusal paths.

These changes are candidates until current CI and screenshots are verified.
Retained-visit times are not independently authenticated historical
snapshots. No real historical data, external delivery, operational
deployment or independent approval is implied.
