# CareOS — API Specification

**Document owner:** Engineering
**Status:** Foundational — REST/JSON over HTTPS; versioned from `v1`
**Audience:** Backend engineers, frontend/mobile engineers, third-party integrators (Phase 3 Epic 3.6)

---

## 1. Conventions

| Convention | Rule |
|---|---|
| Base path | `https://api.careos.example/v1` |
| Auth | OAuth2 bearer tokens: short-lived access token plus refresh token |
| Tenant scoping | Every request is scoped to one `agency_id`, taken from the token claims. A client-supplied tenant identifier is never used for scoping decisions |
| Pagination | List endpoints support `?page` and `?page_size`. Large collections such as visits and claims also support cursor pagination |
| Timestamps | ISO 8601 UTC |

Errors use one envelope:
```json
{
  "error": {
    "code": "EVV_TRANSMISSION_FAILED",
    "message": "Human-readable description",
    "details": { }
  }
}
```
Idempotency: mutating endpoints with external side effects require an `Idempotency-Key`
header. Those are EVV transmission, claim submission, and background-check initiation.

## 2. Auth & Agency (Phase 1 foundation)

| Method | Path | Description |
|---|---|---|
| POST | `/auth/login` | Exchange credentials for tokens |
| POST | `/auth/refresh` | Refresh access token |
| POST | `/agencies` | Create a new agency tenant (onboarding wizard) |
| GET | `/agencies/{agency_id}` | Get agency profile/settings |
| PATCH | `/agencies/{agency_id}` | Update service states, service lines, payer types |
| POST | `/agencies/{agency_id}/users` | Invite a user with a role |
| GET | `/agencies/{agency_id}/users` | List users |
| PATCH | `/users/{user_id}/role` | Change a user's role |

## 3. Recruiting & Onboarding (Phase 1)

| Method | Path | Description |
|---|---|---|
| POST | `/job-postings` | Create/syndicate an open role |
| GET | `/job-postings/{id}/applicants` | List applicants with AI ranking scores and explanatory factors |
| POST | `/applicants/{id}/screen` | Trigger automated screening flow |
| POST | `/applicants/{id}/hire` | Convert applicant to caregiver record, kicking off onboarding |
| POST | `/caregivers/{id}/onboarding-documents` | Submit signed onboarding paperwork |
| POST | `/caregivers/{id}/background-check` | Initiate background/exclusion-list/credential checks (async; see webhook section) |
| GET | `/caregivers/{id}/credentials` | List credential status/expirations |

Example response, applicant ranking:
```json
{
  "applicant_id": "a1b2c3",
  "ranking_score": 0.87,
  "ranking_factors": [
    { "factor": "certification_match", "weight": 0.4 },
    { "factor": "geo_proximity_to_open_shifts", "weight": 0.35 },
    { "factor": "availability_overlap", "weight": 0.25 }
  ]
}
```

## 4. Scheduling & EVV (Phase 1)

| Method | Path | Description |
|---|---|---|
| POST | `/clients` | Create client record |
| POST | `/clients/{id}/care-plans` | Create care plan (authorized tasks, recurrence rule) |
| POST | `/care-plans/{id}/generate-visits` | Materialize `scheduled_visit` rows from the recurrence rule |
| GET | `/visits?status=open&date_range=...` | List visits (filterable by status, caregiver, date range) |
| GET | `/visits/summary` | Owner/admin and scheduler only. Agency-wide non-cancelled visit total, upcoming open/assigned/confirmed visit and assigned counts, 14 daily non-cancelled visit counts (UTC, oldest first, including today), and UTC calculation timestamp. Independent of pagination. |
| POST | `/visits/{id}/assign` | Assign a caregiver (manual or accept an AI suggestion) |
| GET | `/visits/{id}/suggested-caregivers` | AI-ranked replacement/assignment suggestions |
| POST | `/visits/{id}/clock-in` | Caregiver clock-in (mobile app); triggers EVV record creation |
| POST | `/visits/{id}/clock-out` | Caregiver clock-out; triggers EVV transmission job |
| GET | `/visits/{id}/evv-status` | Transmission status to the state aggregator |
| POST | `/visits/{id}/gap-alert` | System/internal — triggered on no-show detection, fans out replacement offers |

Example clock-in payload, offline-capable:
```json
{
  "visit_id": "v123",
  "caregiver_id": "cg456",
  "timestamp": "2026-07-29T14:02:00Z",
  "geo": { "lat": 40.712, "lng": -74.006 },
  "capture_method": "mobile_gps",
  "client_local_uuid": "offline-generated-uuid-for-sync-dedup"
}
```

### Offline dispute and assisted recovery (Phase 1 development branch)

| Method | Path | Description |
|---|---|---|
| POST | `/visits/{id}/offline-evidence` | Authenticated caregiver submits disputed assignment evidence for review only |
| GET | `/compliance-exceptions/{id}/offline-evidence` | Read immutable disputed evidence; audited PHI access |
| POST | `/offline-recovery-cases` | Authorized agency staff record an unverified recovery report |
| GET | `/offline-recovery-cases/{case_id}` | Read the original staff report, recorder, and closure state; audited PHI access |
| POST | `/compliance-exceptions/{id}/resolve` | Document administrative closure; recovery/dispute cases require nonblank note |

The recovery report requires `office_reference` (8–80 letters, digits, dots, underscores or
hyphens), `reason` (account_unavailable, unlinked_evidence, delivery_refused, other),
`note` (1–1000 characters) and `unverified_acknowledged: true`. Optional `visit_id`
must identify an existing visit in the authenticated tenant; optional
`device_action_reference` is a reported identifier, not a credential. Unknown fields
including caregiver identity, raw capture coordinates and tenant identifiers are rejected.
Returns HTTP 201 with `case_id` and `status: recorded_for_assistance`. The case-insensitive
office reference is the idempotency key within a tenant; changed payloads with the same
reference return 409. No external Idempotency-Key header is needed for this route.

Creation and closure require owner/admin, scheduler or clinical-supervisor access.
Auditors can read but not mutate. Reports do not recover raw device records, establish
identity, accept EVV, change visits or initiate financial or vendor side effects.
Standard rate limits and existing authentication/MFA requirements apply. See
`WORKFORCE_RELIABILITY.md` for implementation status and outstanding release gates.

### Recovery case history and investigation events

- `GET /offline-recovery-cases?status=open|closed|all&reference=...&offset=0&limit=50`:
  tenant-scoped minimal history; exact case-insensitive office reference; limit 1–100,
  offset 0–10000. Returns `items` and `has_more`. Audited read. Internal references must
  not contain PHI or credentials, including because they can appear in URLs.
- `POST /offline-recovery-cases/{case_id}/events`: append an unverified staff event.
  Required: UUID `event_reference`, `kind`, nonblank `note` (1–1000 characters).
  Kinds: preservation_requested, investigation_note, external_artifact_registered,
  external_transfer_recorded. External custody events require opaque artifact and
  custodian references and a reported 64-hex SHA-256 digest; transfer also requires the
  previous custodian reference. The digest and previous custodian must match recorded
  history. The server assigns an ordered sequence while locking the case.
  Identical retries return 201 and the original event, including after closure; new
  events on a closed report or changed payloads under the same reference return 409.
- `GET /offline-recovery-cases/{case_id}` adds `events` (latest 200, descending sequence),
  `events_truncated` and `disposition`.
- Recovery closure through the existing resolve endpoint requires `recovery_disposition`
  and a nonblank note: external_followup, evidence_unavailable, duplicate_report, or
  referred_for_correction. Other exception types do not accept a recovery disposition.

Custody metadata is reported by staff from an approved external process; the API does not
receive files, verify digests or authenticate provenance. Read roles include auditors;
mutation roles remain owner/admin, scheduler and clinical supervisor. No accepted EVV,
payment or vendor transmission changes are performed.

### Independent EVV correction proposal review

- `POST /compliance-exceptions/{source_id}/correction` — create a proposal from a closed
  disputed-evidence case or closed recovery report referred for correction. Source must
  have an immutable linked visit. Required UUID `request_reference`, timezone-aware
  `proposed_clock_in` and `proposed_clock_out`, nonblank `reason` (1–1000 characters),
  and `review_only_acknowledged: true`. Returns HTTP 201 with `case_id`. Initial proposal
  per source; identical same-actor replay returns the original case. Later revisions use
  the supersession endpoint. Unknown fields
  (including visit or caregiver identity) are rejected.
- `GET /correction-cases/{case_id}` — PHI-audited read of immutable proposal, source
  link, recorded baseline, requester, and independent decision if present.
  `applied` is always false. Raw EVV fields and internal fingerprint are not exposed.
- `POST /correction-cases/{case_id}/decision` — a different owner/admin or clinical
  supervisor records `outcome` (endorsed_for_external_review or rejected),
  nonblank `note` (1–1000 characters) and `review_only_acknowledged: true`.
  Endorsement requires the original baseline to remain unchanged; stale proposals
  can be rejected. Identical same-actor retry is safe; competing decisions conflict.
  Generic exception closure cannot substitute for independent review.

Creation roles: owner/admin, scheduler, clinical supervisor. Read roles also include
auditor. This is not authorization to execute a correction, change caregiver identity,
accept EVV, modify claims or pay, or send an aggregator record. Actual correction
execution requires a separate approved process. No new migration.

### Correction register and superseding revisions

- `GET /correction-cases?status=current|all|pending|endorsed_for_external_review|rejected|superseded&reference=<uuid>&offset=0&limit=50`:
  minimal tenant-scoped revision history, exact case or source UUID search, audited
  reads. Returns `items` and `has_more`; limit 1–100, offset 0–10000.
  No proposal text, EVV baseline, vendor fields or custody metadata in list results.
- `POST /correction-cases/{case_id}/supersede`: owner/admin or clinical supervisor
  only, payload `proposal` (CorrectionProposal with new request reference) and
  `supersession_reason` (nonblank, 1–1000 characters). Current revision only.
  Returns 201 with replacement case ID. New independent review against a refreshed
  baseline is mandatory. Identical same-actor retry returns the original replacement;
  competing replacements, reused references and unchanged proposals against unchanged
  baseline conflict. Original proposal and decision stay immutable.
- Detail adds `revision`, `review_status`, `previous_case_id`,
  `superseded_by_case_id`, `supersession_reason`. The source points to its current
  correction revision. Superseded pending revisions cannot receive a new decision.
  Historical creation and decision retries refer to the original historical case.
  `applied` remains false for every revision.

Supersession is not execution, reopening accepted EVV, or authorizing any payment.
Distinct sources concerning the same visit still require reconciliation before execution.

### Visit-wide reconciliation (review-only)

- `GET /visits/{visit_id}/correction-reconciliation` — live linked-source snapshot,
  accepted baseline, distinct non-rejected proposed clock pairs, blockers, eligible
  current case IDs, latest decision and snapshot token. Only linked sources are
  included; more than 100 sources blocks recording. Read roles: owner/admin, scheduler,
  clinical supervisor, auditor.
- `POST /visits/{visit_id}/correction-reconciliation` — owner/admin or clinical
  supervisor who did not request a current proposal. Payload: UUID request_reference,
  current 64-hex snapshot_token, outcome (selected_for_external_review or
  no_candidate_selected), selected_case_id (required for selection, otherwise null),
  nonblank rationale (1–2000 characters), review_only_acknowledged: true. Returns 201
  with decision_id. All blockers must be resolved, selection must be an eligible
  current endorsed candidate. Same-actor exact retry returns original decision;
  stale tokens, duplicate snapshot decisions and conflicting requests return 409.
- `GET /visits/{visit_id}/correction-reconciliation/history?before_sequence=...&limit=20` —
  minimal immutable decision summaries; exclusive sequence cursor, limit 1–100,
  next_before_sequence when another page exists.
- `GET /visits/{visit_id}/correction-reconciliation/history/{decision_id}` —
  original decision and its recorded snapshot; same tenant and visit, audited read,
  no current authorization implied.

Every record has applied=false. A new source, changed baseline or changed revision
state can invalidate the latest decision. Neither individual endorsement nor
visit-wide reconciliation executes a correction, validates identity, or authorizes
claims, pay or vendor transmission. Historical records are not live status.

### Correction impact assessment and internal handoff (Phase 1)

- `GET /visits/{visit_id}/correction-impact` — current eligible reconciliation selection,
  local recorded/proposed timestamps, exact duration and clock deltas in seconds or null,
  local EVV transmission exposure and minimal visit billing-link/reference indicators.
  Read roles: owner/admin, clinical supervisor, scheduler, auditor.
- `POST /visits/{visit_id}/correction-impact` — owner/admin or clinical supervisor;
  requires current eligible selection, UUID request_reference, current 64-hex
  snapshot_token, rationale (1–2000 characters), review_only_acknowledged: true.
  Returns 201 assessment_id. Internal audit handoff only; no authority or external send.
  Same-actor exact replay returns original assessment; stale/competing submissions conflict.
- `GET /visits/{visit_id}/correction-impact/history?before_sequence=...&limit=20` —
  audited minimal sequence-cursor history, limit 1–100.
- `GET /visits/{visit_id}/correction-impact/history/{assessment_id}` — immutable
  snapshot and handoff rationale; scoped to tenant and visit.

All responses retain execution_allowed=false and applied=false in the assessment.
No Phase 3 business logic, payer units, money, payroll or external verification.
Missing linkage or local transmission evidence is not evidence of no external exposure.
Current aggregator mapping is not historical routing or correction-protocol validation.

### Recovery association and external digest observation (Phase 1)

- `POST /offline-recovery-cases/{case_id}/association` — open originally unlinked
  reports only; owner/admin, scheduler or clinical supervisor. UUID request_reference,
  tenant-scoped visit_id, nonblank rationale (1–1000), unverified_acknowledged: true.
  Returns 201 request_id. Same-actor exact replay returns original request.
- `POST /offline-recovery-cases/{case_id}/association/decision` — different owner/admin
  or clinical supervisor; request_id, outcome confirmed/rejected, rationale,
  unverified_acknowledged: true. Changed/missing candidates cannot be confirmed;
  pending association blocks closure and candidate-visit reconciliation.
- Recovery detail adds effective_visit_id and latest association; original report
  is unchanged. Confirmed links cannot be replaced or revoked in this increment.
- `GET /offline-recovery-cases/{case_id}/integrity` — current external-artifact
  custody metadata, latest independent observation, current/stale/mismatch status,
  bounded review/truncation and referral blocker.
- `POST /offline-recovery-cases/{case_id}/integrity` — different owner/admin or clinical
  supervisor from registration/latest custody actor. UUID observation_reference,
  artifact_reference, current custody_sequence, observed_sha256 (64 hex),
  rationale (1–1000), unverified_acknowledged: true. Returns 201 observation record.
  No raw-file input accepted. Server comparison only, file_verified_by_server=false.
  Exact same-actor replay allowed; stale custody sequence rejected.
- `GET /offline-recovery-cases/{case_id}/association/history` and
  `GET /offline-recovery-cases/{case_id}/integrity/history` — audited tenant/case-scoped
  history, before_sequence exclusive cursor and limit 1–100.

Pending links invalidate reconciliation; rejected link events prevent snapshot reactivation.
Registered artifacts need current matching independent observations for correction referral;
any historical mismatch or review overflow blocks referral and legacy correction endorsement.
These are administrative controls, not evidence-file custody or identity verification.

### Association safety hold and withdrawal (Phase 1)

- `POST /offline-recovery-cases/{case_id}/association-hold` — workforce writers;
  linked report (open or closed), UUID request_reference, rationale, review_only_acknowledged:
  true. Returns 201 hold_id. Immediately blocks effective association and invalidates
  visit reconciliation/impact; original record unchanged.
- `POST /offline-recovery-cases/{case_id}/association-hold/decision` — a different
  senior reviewer, hold_id, outcome upheld/withdrawn, rationale, review-only ack.
  Upheld retains original association, requiring new reconciliation. Withdrawn
  permanently excludes the source from current selection; no reassignment.
- `GET /offline-recovery-cases/{case_id}/association-hold/history` — audited sequence
  pagination, before_sequence and limit 1–100. Recovery detail adds latest association_hold;
  correction and reconciliation source detail add association_safety_status.
  Existing request and decision evidence remains immutable.

### Recurring visit generation preview (Phase 1)

- `GET /care-plans/{care_plan_id}/generation-preview?window_start=YYYY-MM-DD&window_end=YYYY-MM-DD&duration_minutes=60`
  — owner/admin, scheduler, clinical supervisor, auditor. Tenant-scoped, PHI-audited
  preview of occurrences (UTC instants; plan-local calendar window), counts, blockers,
  exact existing rows and overlaps
  (at most 20 overlap IDs per row plus total), and snapshot_token. No visit mutation.
- `POST /care-plans/{care_plan_id}/generate-visits` — existing owner/admin/scheduler
  endpoint adds optional preview_token. Web confirmation requires it and explicit
  acknowledgment. Plan lock revalidates token; stale requests and conflicting
  occurrence windows return conflict. Existing/cancelled/duration-different visits
  stay unchanged. Legacy UTC tokenless requests remain supported with overlap guards.
  Explicit plan timezone in visit_frequency_rule enables local calendar recurrence;
  ambiguous/nonexistent starts fail closed, and local generation requires a preview token.
  New overlaps across plans for the same client are blocked for manual review.
  Creates only open/unassigned missing occurrences, without automatic assignment or billing.

### Recurring caregiver preferences and assignment batches (Phase 1)

- `GET /care-plans/{care_plan_id}/rota-template` — current saved template or null,
  owner/admin, scheduler, clinical supervisor, auditor.
- `POST /care-plans/{care_plan_id}/rota-template` — owner/admin or scheduler;
  request_reference UUID, expected_version (0 for initial), effective_start/end,
  up to seven distinct weekday rules (Monday=0, plan timezone), tenant caregiver_id,
  rationale.
  Empty rules disable future batch suggestions. Dates must be within care plan;
  maximum 367 inclusive days. Version guard and same-actor retry.
- `GET /care-plans/{care_plan_id}/rota-template/history` — audited history,
  before_version exclusive cursor and limit 1–100.
- `GET /care-plans/{care_plan_id}/rota-assignment-preview` — window_start/end,
  max 31 days/100 persisted visits, classified items, counts and snapshot_token.
  Requires current template; no assignment changes. Unknown availability, compliance
  failure, caregiver booking conflict, same-client cross-plan overlap, competing
  candidates and protected existing records remain excluded.
- `POST /care-plans/{care_plan_id}/rota-assignment-apply` — owner/admin or scheduler;
  request_reference, snapshot_token, window_start/end, acknowledge_unfilled_exceptions:true.
  Revalidates under locks and applies only eligible visits atomically using the ordinary
  assignment service. 201 batch_id, template_version, assigned_visit_ids, skipped_count.
  Exact same-actor replay returns original receipt. Stale/no-eligible review rejected.
- `GET /care-plans/{care_plan_id}/rota-assignment-batches` — read-only audited
  history, before_sequence exclusive cursor, limit 1–100.
- `GET /care-plans/{care_plan_id}/rota-assignment-batches/{batch_id}` — exact
  historical batch receipt and immutable review snapshot, not current schedule.

No automatic assignments on template save or visit generation, no replacement,
confirmation, accepted EVV, payroll or vendor action. Legacy plans default to UTC.
Local plan dates and weekdays follow the explicit timezone; visit timestamps are UTC.
Same-client overlaps require manual review in generation and batch assignment, not a
universal care policy.

### Reviewed bulk rota editing (Phase 1)

- `GET /care-plans/{care_plan_id}/rota-edit-candidates` — plan-local window,
  at most 31 days and 200 persisted visits; protection reasons and UTC instants.
- `POST /care-plans/{care_plan_id}/rota-edit-preview` — 1–50 distinct visit IDs,
  optional offset-bearing replacement_start per visit and rationale. Null means
  cancellation; a time replacement preserves elapsed duration. In a separate
  caregiver-replacement batch, use expected_caregiver_id and replacement_caregiver_id
  instead of a replacement_start. Preview returns
  before/after instants, blockers and snapshot_token. No operational mutation.
- `POST /care-plans/{care_plan_id}/rota-edit-apply` — owner/admin or scheduler,
  same reviewed edits/rationale plus request_reference UUID, snapshot_token and
  acknowledge_cancellation:true (or acknowledge_replacement:true for caregiver
  changes). Atomic application under locks; stale or blocked batches conflict.
  A move cancels its original and creates a new unassigned visit. Caregiver
  replacements preserve visit identity/timing and require new confirmation.
  Started, EVV-linked, authorization-linked and offline-reference visits are
  excluded in both modes. Same-actor exact retry returns receipt.
- `GET /care-plans/{care_plan_id}/rota-edit-batches` — audited history,
  before_sequence cursor and limit 1–100.
- `GET /care-plans/{care_plan_id}/rota-edit-batches/{batch_id}` — immutable
  receipt of reviewed changes, actor, request and original/replacement IDs.

Moves are limited to 31 days from the source and within care-plan effective
dates. Persisted same-client overlaps and reserved recurrence starts are
blocked. Future unmaterialized recurrence durations are not simulated.
Caregiver replacements require confirmed availability, valid credentials and
no overlap, including competing batch targets. Existing bookings are not assumed
to be freed by another edit; swaps/cycles are excluded. Assigned visits cannot
be cancelled or moved here. No EVV changes or external financial effects.

## 5. Documentation & Compliance (Phase 2)

| Method | Path | Description |
|---|---|---|
| POST | `/visits/{id}/ambient-sessions` | Start an ambient documentation session (requires `consent_captured: true`) |
| POST | `/ambient-sessions/{id}/finalize` | Trigger STT + extraction, producing a draft `visit_note` |
| GET | `/visit-notes/{id}` | Retrieve draft/final visit note with compliance flags |
| POST | `/visit-notes/{id}/sign` | Caregiver signs off |
| POST | `/visit-notes/{id}/supervisor-review` | Supervisor reviews/co-signs |
| GET | `/agencies/{id}/compliance-score` | Rolling audit-readiness score |
| POST | `/agencies/{id}/compliance-rules` | Configure agency-specific documentation rules (no-code rules config, PRD US-2.2.3) |

## 6. Billing & Revenue (Phase 3)

| Method | Path | Description |
|---|---|---|
| POST | `/clients/{id}/eligibility-check` | Real-time X12 270/271 eligibility check |
| POST | `/care-plans/{id}/authorizations` | Record a payer authorization (units, date range) |
| POST | `/claims/generate` | Batch-generate draft claims from EVV + documentation + authorization data |
| POST | `/claims/{id}/scrub` | Run claim-scrubbing checks |
| POST | `/claims/{id}/submit` | Submit to clearinghouse (X12 837) |
| GET | `/claims/{id}` | Claim status |
| POST | `/remittances/webhook` | Inbound remittance (X12 835) ingestion endpoint |
| GET | `/denials?status=open` | Denial-management queue |
| GET | `/reports/ar-aging` | AR aging report |
| GET | `/reports/payer-mix` | Payer-mix profitability analytics |

## 7. Webhooks

Outbound, for async external processes.

| Event | Payload summary |
|---|---|
| `background_check.completed` | Result status, flagged items |
| `evv.transmission_acknowledged` / `evv.transmission_rejected` | Aggregator response |
| `claim.status_changed` | New status, payer response summary |
| `credential.expiring_soon` | Caregiver ID, credential type, days until expiration |

## 8. Versioning & deprecation policy

| Change | Handling |
|---|---|
| Breaking | New version prefix (`/v2`) |
| Additive, non-breaking | Ships within `/v1` |
| Deprecation | `Sunset` HTTP header, minimum 90 days' notice before removal |

The 90-day floor exists because agency operations depend on integration stability.

## 9. Rate limits

| Endpoint class | Limit |
|---|---|
| Standard | 100 requests per minute per agency |
| EVV clock-in and clock-out | Exempt from rate limiting |

Clock-in and clock-out are legally time-sensitive and are never throttled. They are protected by
abuse-detection heuristics instead, such as anomalous volume from a single device.


### Reviewed webhook recovery

`POST /webhooks/{subscription_id}/deliveries/{delivery_id}/requeue` —
owner/admin only. Request: request_reference UUID, expected_attempts,
expected_last_attempt_at, rationale, duplicate_delivery_acknowledged:true.
Only an exhausted, abandoned delivery created within seven days on an active
subscription still subscribed to its event may be requeued. One manual
cycle per original delivery. Previous attempt metadata is audited, delivery
ID and payload remain unchanged, and exact same-actor retry returns the
immutable receipt. The worker attempts delivery separately; a queued receipt
does not mean remote acceptance. Delivery list supports optional status filter.


Delivery list responses include recovery_blocked (null only when the current
state is eligible for reviewed requeue) and recovery_receipt (historical,
not evidence of remote delivery). Subscription PATCH supports optional
expected_status and expected_consecutive_failures together with status;
the administration console always supplies both and requires confirmation.
Legacy API clients remain compatible. Activation does not replay old deliveries.


### Assigned-visit move with assignment release

The rota-edit preview/apply endpoints accept a separate batch with
expected_caregiver_id and replacement_start (no replacement_caregiver_id).
Apply requires acknowledge_assignment_release:true, not the other operation
acknowledgements. The original future assigned/confirmed visit is cancelled
and unassigned; a new open visit is created. Historical receipts retain the
released caregiver ID, original times and new visit ID. Existing safeguards
exclude EVV, protected references, overlaps and stale state. The replacement
does not inherit an assignment or confirmation. Former caregivers can submit
disputed evidence against the cancelled identity for office review only.


Webhook delivery history supports stable descending (created_at, id) cursors:
before_at (offset-bearing timestamp) and before_id are supplied together.
The optional status filter is retained across pages. delivery_id provides
an exact lookup scoped to the subscription and tenant; it cannot be combined
with status or cursor filters. Response remains a list for existing clients.
The console fetches 51 rows to determine whether a 50-row page has a successor.
These are current-state queries rather than frozen snapshots; status changes
between requests can affect filtered membership.


### Caregiver schedule changes

GET /my-schedule-changes (caregiver only) returns up to 50 unread notices,
oldest first, and more. Each item includes notice_id, kind
(assignment_replaced or assignment_released), scheduled_start,
scheduled_end and issued_at. No client or new caregiver data.
POST /my-schedule-changes/{notice_id}/acknowledge records explicit reading;
response includes notice_id, receipt_id and acknowledged_at. Replays return
the same receipt. No current assignment or EVV change is implied.


GET /caregivers/{caregiver_id}/schedule-changes is read-only for owner/admin,
scheduler, clinical supervisor and auditor. unread_only defaults true;
before_at and before_id form an optional descending cursor. Results include
the original visit reference, notice fields, nullable receipt_id and
acknowledged_at; up to 50 results and more. No staff acknowledgment endpoint.


Owner-only POST /caregivers/{caregiver_id}/schedule-changes/backfill accepts
offset-bearing start and end (completed interval <=31 days). Without
expected_token it previews up to 500 candidate source changes; with the
reviewed snapshot token it records missing historical entries. Historical
records are excluded from caregiver unread notices and acknowledgment,
and no gateway event is emitted. Unverifiable source records are counted,
not invented. Reconstructed records include source change time separately
from reconstruction time. The staff register exposes source_audit_id and time_basis;
source_audit uses the immutable original time pair, retained_visit uses the
preserved original visit for legacy events without a snapshot, and null denotes
older reconstructed records without recorded provenance. Partial or invalid
source time pairs are unverifiable. The review token includes all source
dispositions (eligible, already recorded, and unverifiable); a changed
disposition requires a new preview. Review and recording are audited.
Matching existing notices are bounded to 1,000 rows.

Opt-in webhook event caregiver.schedule_changed is generated only for live
assignment releases/replacements. Payload is exactly notice_id, caregiver_id
and status=review_required. The agency-approved receiver must deduplicate by
CareOS-Delivery, verify HMAC/timestamp, map recipient identifiers internally
and respect approved channel preferences. HTTP acceptance is not proof of
SMS/email/push delivery or caregiver reading. No provider is configured by default.
