/**
 * Typed client for the CareOS API.
 *
 * Every call runs server-side — from a Server Component or a route handler — never from the
 * browser. That is what lets the access token live in an httpOnly cookie that page
 * JavaScript cannot read, which matters more than usual here: this app displays PHI, and an
 * XSS that can exfiltrate a token is a reportable breach rather than a bug.
 *
 * Errors are normalized into `ApiError` from the single envelope in
 * `05_API_Specification.md` Section 1, so screens branch on a stable `code` rather than
 * parsing messages.
 */

function apiUrl(): string {
  return process.env.CAREOS_API_URL ?? "http://localhost:8000";
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }

  /** A compliance gate refused this, e.g. an uncleared exclusion check (PRD US-1.3.2). */
  get isComplianceGate(): boolean {
    return this.code === "COMPLIANCE_GATE_FAILED";
  }

  get isAuthError(): boolean {
    return this.status === 401;
  }

  /**
   * Valid credentials, disabled account.
   *
   * Worth telling apart from a bad password: someone whose account was disabled types the
   * right password, is told it is wrong, and calls the agency to have a password reset that
   * was never the problem.
   */
  get isAccountInactive(): boolean {
    return this.code === "ACCOUNT_INACTIVE";
  }

  /**
   * The credentials are fine and CareOS has suspended the whole tenant.
   *
   * Distinct from `isAccountInactive`, which is one person disabled by their own
   * administrator. This one is nobody in the agency, done from outside it, and the two need
   * different messages: an owner told their account was disabled goes looking for a change
   * nobody in the agency made.
   */
  get isAgencySuspended(): boolean {
    return this.code === "AGENCY_SUSPENDED";
  }

  /** Right password, and the account has a second factor the request did not carry. */
  get isMfaRequired(): boolean {
    return this.code === "MFA_REQUIRED";
  }

  /** The role requires MFA and this user has not finished enrolling. */
  get isMfaEnrolmentRequired(): boolean {
    return this.code === "MFA_ENROLMENT_REQUIRED";
  }
}

interface RequestOptions {
  token?: string;
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  idempotencyKey?: string;
  /** Seconds to cache. Omit for no caching, which is the right default for PHI. */
  revalidate?: number;
}

export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (options.token) headers["Authorization"] = `Bearer ${options.token}`;
  if (options.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;

  const response = await fetch(`${apiUrl()}${path}`, {
    method: options.method ?? "GET",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    // Default to no caching. Caching a response containing client or caregiver data risks
    // serving one agency's PHI from another's request.
    cache: options.revalidate === undefined ? "no-store" : undefined,
    next: options.revalidate === undefined ? undefined : { revalidate: options.revalidate },
  }).catch(() => {
    throw new ApiError(503, "API_UNAVAILABLE", "The CareOS API could not be reached. Try again.");
  });

  if (response.status === 204) return undefined as T;

  const payload: unknown = await response.json().catch(() => null);

  if (!response.ok) {
    const envelope =
      payload && typeof payload === "object" && "error" in payload
        ? (payload as { error: { code: string; message: string; details?: Record<string, unknown> } })
            .error
        : null;
    throw new ApiError(
      response.status,
      envelope?.code ?? "UNKNOWN_ERROR",
      envelope?.message ?? `Request failed with status ${response.status}`,
      envelope?.details ?? {},
    );
  }
  return payload as T;
}

/* --- Types mirroring the API schemas ------------------------------------------------ */

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface MfaEnrolmentStarted {
  secret: string;
  otpauth_uri: string;
  /** Shown once, at enrolment. Not retrievable afterwards from any endpoint. */
  recovery_codes: string[];
}

export interface Agency {
  id: string;
  legal_name: string;
  service_states: string[];
  service_lines: string[];
  accepted_payer_types: string[];
  created_at: string;
  /** `active` or `suspended`. A suspension is set by CareOS, never from inside the agency. */
  status: string;
}

/* --- Platform console -------------------------------------------------------------- */

export interface PlatformOperator {
  id: string;
  email: string;
  display_name: string;
  role: string;
  status: string;
  mfa_enrolled: boolean;
  created_at: string;
  last_login_at: string | null;
  sessions_revoked_at: string | null;
  disabled_reason: string | null;
}

/**
 * One agency as a CareOS operator sees it.
 *
 * Every field is a status, a count, or a timestamp. There is deliberately no client,
 * caregiver, or user named here — and that is enforced two layers down, by the database role
 * behind these endpoints holding no permission on the tables those live in.
 */
export interface AgencyHealth {
  agency_id: string;
  legal_name: string;
  status: string;
  suspended_at: string | null;
  suspended_reason: string | null;
  service_states: string[];
  service_lines: string[];
  created_at: string;

  users_total: number;
  users_active: number;
  owner_admins_active: number;
  users_missing_mfa: number;
  caregivers_active: number;
  clients_active: number;

  visits_next_7d: number;
  visits_unfilled_next_7d: number;

  evv_pending: number;
  evv_transmitted: number;
  evv_acknowledged: number;
  evv_rejected: number;
  evv_oldest_pending_at: string | null;

  exceptions_open_critical: number;
  exceptions_open_warning: number;
  exceptions_open_info: number;

  credentials_expired: number;
  credentials_expiring_30d: number;

  last_user_login_at: string | null;
}

export interface FleetSummary {
  agencies_total: number;
  agencies_suspended: number;
  agencies_with_rejected_evv: number;
  agencies_with_stalled_evv: number;
  agencies_with_critical_exceptions: number;
  open_critical_exceptions: number;
}

export interface Fleet {
  summary: FleetSummary;
  agencies: AgencyHealth[];
}

export interface PlatformAuditEntry {
  id: string;
  action: string;
  actor_display_name: string | null;
  subject_agency_id: string | null;
  subject_agency_name: string | null;
  subject_operator_id: string | null;
  details: Record<string, unknown>;
  source_ip: string | null;
  occurred_at: string;
}

export interface Visit {
  id: string;
  care_plan_id: string;
  caregiver_id: string | null;
  scheduled_start: string;
  scheduled_end: string;
  status: string;
  service_type_code: string | null;
  service_state: string | null;
  payer_type: string | null;
}

export interface VisitPage {
  items: Visit[];
  page: { page: number; page_size: number; total: number };
}

export interface VisitSummary {
  as_of: string;
  total: number;
  upcoming: number;
  assigned: number;
  daily_visits: number[];
}

/** Fetch the entire bounded window, or fail instead of rendering a partial schedule. */
export async function visitWindow(token: string, from: string, to: string, overlap = false): Promise<Visit[]> {
  const pageSize = 200;
  const maxPages = 50;
  const visits = new Map<string, Visit>();
  let expectedTotal: number | undefined;
  for (let page = 1; page <= maxPages; page++) {
    const params = new URLSearchParams({
      date_from: from,
      date_to: to,
      overlap_window: String(overlap),
      page: String(page),
      page_size: String(pageSize),
    });
    const result = await apiFetch<VisitPage>(`/v1/visits?${params}`, { token });
    expectedTotal ??= result.page.total;
    if (expectedTotal > pageSize * maxPages) {
      throw new ApiError(413, "SCHEDULE_TOO_LARGE", "The schedule is too large to display safely.", {});
    }
    if (result.page.total !== expectedTotal || result.page.page !== page ||
        result.page.page_size !== pageSize || result.items.length !==
          Math.min(pageSize, Math.max(0, expectedTotal - (page - 1) * pageSize))) {
      throw new ApiError(409, "SCHEDULE_CHANGED", "The schedule changed while loading. Reload to try again.", {});
    }
    for (const visit of result.items) {
      if (visits.has(visit.id)) {
        throw new ApiError(409, "SCHEDULE_CHANGED", "The schedule changed while loading. Reload to try again.", {});
      }
      visits.set(visit.id, visit);
    }
    if (visits.size === expectedTotal) return Array.from(visits.values());
  }
  throw new ApiError(409, "SCHEDULE_INCOMPLETE", "The complete schedule could not be loaded.", {});
}

export interface RankingFactor {
  factor: string;
  weight: number;
  rationale: string;
}

export interface CaregiverSuggestion {
  caregiver_id: string;
  caregiver_name: string;
  score: number;
  factors: RankingFactor[];
  warnings: string[];
}

export interface AvailabilityWindow {
  start: string;
  end: string;
  available: boolean;
}

export interface AvailabilityUpdate {
  windows: AvailabilityWindow[];
}

export interface AssignmentRiskPage {
  items: {
    visit_id: string;
    caregiver_id: string;
    scheduled_start: string;
    scheduled_end: string;
    reason: string;
  }[];
  scanned: number;
  next_offset: number | null;
}

export interface Caregiver {
  id: string;
  legal_name: string;
  employment_status: string;
  exclusion_check_status: string;
  exclusion_checked_at: string | null;
  created_at: string;
}

export interface ComplianceFinding {
  rule_key: string;
  severity: string;
  message: string;
  details: Record<string, unknown>;
}

export interface ExpiringCredential {
  credential_id: string;
  caregiver_id: string;
  caregiver_name: string;
  credential_type: string;
  expiration_date: string;
  days_until_expiry: number;
  bucket: number;
  already_expired: boolean;
}

export interface Applicant {
  id: string;
  job_posting_id: string | null;
  source: string;
  full_name: string;
  email: string | null;
  phone: string | null;
  claimed_credentials: string[];
  pipeline_stage: string;
  ranking_score: number | null;
  ranking_factors: RankingFactor[];
  ranking_model_version: string | null;
  created_at: string;
  /**
   * False while the agency is in its ranking shadow period. The three fields above are then
   * null and empty whatever is stored server-side, and the list arrives in application order.
   * Carried explicitly because "withheld" and "not scored yet" look identical otherwise, and
   * they mean opposite things to whoever is reading the screen.
   */
  ranking_displayed: boolean;
}

export interface JobPosting {
  id: string;
  title: string;
  description: string | null;
  required_credential_types: string[];
  service_state: string | null;
  status: string;
  created_at: string;
}

export interface FunnelStage {
  stage: string;
  count: number;
  conversion_from_previous: number | null;
}

export interface ComplianceException {
  id: string;
  rule_key: string;
  severity: string;
  entity_type: string;
  entity_id: string;
  message: string;
  details: Record<string, unknown>;
  created_at: string;
  resolved_at: string | null;
}

export interface OfflineEvidenceReview {
  receipt_id: string;
  visit_id: string;
  caregiver_id: string;
  submitted_at: string;
  received_assignment_epoch?: number | null;
  correction_case_id: string | null;
  evidence: {
    kind: "clock_in" | "clock_out";
    timestamp: string;
    capture_method: string;
    geo: { lat: number; lng: number } | null;
    exception_reason: string | null;
    client_local_uuid: string;
    assignment_epoch?: number | null;
  };
  resolved_at: string | null;
  resolution_note: string | null;
}

export interface OfflineRecoveryReport {
  office_reference: string;
  visit_id: string | null;
  device_action_reference: string | null;
  reason: "account_unavailable" | "unlinked_evidence" | "delivery_refused" | "other";
  note: string;
  unverified_acknowledged: true;
}

export type RecoveryDisposition = "external_followup" | "evidence_unavailable" | "duplicate_report" | "referred_for_correction";
export type RecoveryEventKind = "preservation_requested" | "external_artifact_registered" | "external_transfer_recorded" | "investigation_note";
export interface RecoveryEvent {
  event_reference: string;
  kind: RecoveryEventKind;
  note: string;
  artifact_reference: string | null;
  sha256: string | null;
  custodian_reference: string | null;
  previous_custodian_reference: string | null;
}
export interface RecoveryEventRecord {
  sequence: number;
  event: RecoveryEvent;
  recorded_by_user_id: string;
  recorded_at: string;
}
export interface RecoverySummary {
  case_id: string;
  office_reference: string;
  reason: OfflineRecoveryReport["reason"];
  recorded_at: string;
  resolved_at: string | null;
  disposition: RecoveryDisposition | null;
}
export interface RecoveryDigestObservation {
  observation_reference: string;
  artifact_reference: string;
  custody_sequence: number;
  observed_sha256: string;
  rationale: string;
  unverified_acknowledged: true;
}
export interface RecoveryDigestRecord {
  observation_id: string;
  sequence: number;
  observation: RecoveryDigestObservation;
  recorded_by_user_id: string;
  recorded_at: string;
  expected_sha256: string;
  matches_reported_digest: boolean;
  file_verified_by_server: false;
}
export interface RecoveryArtifactIntegrity {
  artifact_reference: string;
  custody_sequence: number;
  reported_sha256: string;
  latest_custodian_reference: string;
  latest_custody_actor_id: string;
  registered_by_user_id: string;
  latest_observation: RecoveryDigestRecord | null;
  observation_current: boolean;
  mismatch_recorded: boolean;
  file_verified_by_server: false;
}
export interface RecoveryIntegrityView {
  artifacts: RecoveryArtifactIntegrity[];
  truncated: boolean;
  referral_blocked: boolean;
}
export interface RecoveryAssociationRequest {
  request_reference: string;
  visit_id: string;
  rationale: string;
  unverified_acknowledged: true;
}
export interface RecoveryAssociationDecision {
  request_id: string;
  outcome: "confirmed" | "rejected";
  rationale: string;
  unverified_acknowledged: true;
}
export interface RecoveryAssociation {
  request_id: string;
  sequence: number;
  request: RecoveryAssociationRequest;
  requested_by_user_id: string;
  requested_at: string;
  candidate_scheduled_start: string;
  candidate_scheduled_end: string;
  candidate_current: boolean;
  decision: RecoveryAssociationDecision | null;
  decided_by_user_id: string | null;
  decided_at: string | null;
}
export type AssociationSafetyStatus = "pending" | "upheld" | "withdrawn";
export interface AssociationHoldRequest {
  request_reference: string;
  rationale: string;
  review_only_acknowledged: true;
}
export interface AssociationHoldDecision {
  hold_id: string;
  outcome: "upheld" | "withdrawn";
  rationale: string;
  review_only_acknowledged: true;
}
export interface AssociationHold {
  hold_id: string;
  sequence: number;
  visit_id: string;
  status: AssociationSafetyStatus;
  request: AssociationHoldRequest;
  requested_by_user_id: string;
  requested_at: string;
  decision: AssociationHoldDecision | null;
  decided_by_user_id: string | null;
  decided_at: string | null;
}
export interface OfflineRecoveryCase {
  case_id: string;
  report: OfflineRecoveryReport;
  recorded_by_user_id: string;
  recorded_at: string;
  resolved_at: string | null;
  resolution_note: string | null;
  disposition: RecoveryDisposition | null;
  events: RecoveryEventRecord[];
  events_truncated: boolean;
  correction_case_id: string | null;
  effective_visit_id: string | null;
  association: RecoveryAssociation | null;
  association_hold: AssociationHold | null;
}

export interface CorrectionProposal {
  request_reference: string;
  proposed_clock_in: string;
  proposed_clock_out: string;
  reason: string;
  review_only_acknowledged: true;
}
export interface CorrectionDecision {
  outcome: "endorsed_for_external_review" | "rejected";
  note: string;
  review_only_acknowledged: true;
}
export type CorrectionStatus = "pending" | "endorsed_for_external_review" | "rejected" | "superseded";
export interface CorrectionSummary {
  case_id: string;
  source_case_id: string;
  revision: number;
  review_status: CorrectionStatus;
  created_at: string;
  resolved_at: string | null;
}
export interface ReconciliationSource {
  association_safety_status: AssociationSafetyStatus | null;
  source_case_id: string;
  source_kind: "recovery" | "dispute";
  closed: boolean;
  disposition: RecoveryDisposition | null;
  correction_case_id: string | null;
  correction_revision: number | null;
  review_status: CorrectionStatus | null;
  proposed_clock_in: string | null;
  proposed_clock_out: string | null;
  baseline_current: boolean | null;
  requested_by_user_id: string | null;
}
export interface ReconciliationDecision {
  request_reference: string;
  snapshot_token: string;
  outcome: "selected_for_external_review" | "no_candidate_selected";
  selected_case_id: string | null;
  rationale: string;
  review_only_acknowledged: true;
}
export interface ReconciliationSnapshot {
  visit_id: string;
  baseline: CorrectionCase["baseline"];
  snapshot_token: string;
  sources: ReconciliationSource[];
  distinct_candidate_times: number;
  blockers: string[];
  eligible_case_ids: string[];
  applied: false;
}
export interface ReconciliationView extends ReconciliationSnapshot {
  latest_decision: {
    decision_id: string;
    sequence: number;
    recorded_by_user_id: string;
    recorded_at: string;
    decision: ReconciliationDecision;
    current: boolean;
  } | null;
}
export interface ReconciliationHistorySummary {
  decision_id: string;
  sequence: number;
  recorded_by_user_id: string;
  recorded_at: string;
  outcome: ReconciliationDecision["outcome"];
  selected_case_id: string | null;
}
export interface ReconciliationHistoricalRecord extends ReconciliationHistorySummary {
  decision: ReconciliationDecision;
  snapshot: ReconciliationSnapshot;
  applied: false;
}
export interface CorrectionImpactTiming {
  recorded_clock_in: string | null;
  recorded_clock_out: string | null;
  proposed_clock_in: string | null;
  proposed_clock_out: string | null;
  recorded_duration_seconds: number | null;
  proposed_duration_seconds: number | null;
  duration_delta_seconds: number | null;
  clock_in_delta_seconds: number | null;
  clock_out_delta_seconds: number | null;
}
export interface CorrectionImpactExposure {
  evv_record_present: boolean;
  transmission_status: string | null;
  transmission_attempts: number;
  last_transmission_at: string | null;
  vendor_reference_present: boolean;
  transmitted_snapshot_present: boolean;
  exposure: "no_local_record" | "local_record_no_transmission_evidence" | "possible_external_exposure" | "acknowledged";
  service_state: string | null;
  payer_type: string | null;
  service_type_code: string | null;
  authorization_link_present: boolean;
  aggregator_mapping_present: boolean;
  aggregator_submission_sandbox_validated: boolean | null;
  financial_impact_assessed: false;
  external_records_verified: false;
}
export interface CorrectionImpactSnapshot {
  visit_id: string;
  reconciliation_decision_id: string | null;
  reconciliation_current: boolean;
  selected_case_id: string | null;
  snapshot_token: string;
  source_count: number;
  timing: CorrectionImpactTiming;
  exposure: CorrectionImpactExposure;
  handoff_blockers: string[];
  execution_blockers: string[];
  execution_allowed: false;
  applied: false;
}
export interface CorrectionImpactHandoff {
  request_reference: string;
  snapshot_token: string;
  rationale: string;
  review_only_acknowledged: true;
}
export interface CorrectionImpactHistorySummary {
  assessment_id: string;
  sequence: number;
  recorded_by_user_id: string;
  recorded_at: string;
  selected_case_id: string;
}
export interface CorrectionImpactRecord {
  assessment_id: string;
  sequence: number;
  recorded_by_user_id: string;
  recorded_at: string;
  handoff: CorrectionImpactHandoff;
  snapshot: CorrectionImpactSnapshot;
}
export interface CorrectionImpactView extends CorrectionImpactSnapshot {
  latest_handoff: CorrectionImpactRecord | null;
  latest_handoff_current: boolean;
}
export interface CorrectionCase {
  association_safety_status: AssociationSafetyStatus | null;
  case_id: string;
  source_case_id: string;
  source_kind: "recovery" | "dispute";
  revision: number;
  review_status: CorrectionStatus;
  previous_case_id: string | null;
  superseded_by_case_id: string | null;
  supersession_reason: string | null;
  proposal: CorrectionProposal;
  baseline: {
    visit_id: string;
    caregiver_id: string | null;
    assignment_epoch: number;
    visit_status: string;
    scheduled_start: string;
    scheduled_end: string;
    evv_id: string | null;
    clock_in_time: string | null;
    clock_out_time: string | null;
    transmission_status: string | null;
  };
  requested_by_user_id: string;
  requested_at: string;
  decision: CorrectionDecision | null;
  decided_by_user_id: string | null;
  decided_at: string | null;
  applied: false;
}
export interface ExceptionSummary {
  total_open: number;
  by_severity: Record<string, number>;
}

export interface Client {
  id: string;
  legal_name: string;
  service_state: string;
  primary_payer_type: string;
  status: string;
  created_at: string;
}

export type GenerationState = "new" | "existing" | "cancelled" | "duration_changed" | "conflict";
export interface GenerationPreviewItem {
  start: string;
  end: string;
  state: GenerationState;
  existing_visit_id: string | null;
  existing_status: string | null;
  existing_end: string | null;
  overlap_visit_ids: string[];
  overlap_count: number;
  planned_overlap: boolean;
}
export interface GenerationPreview {
  care_plan_id: string;
  window_start: string;
  window_end: string;
  duration_minutes: number;
  snapshot_token: string;
  items: GenerationPreviewItem[];
  counts: Record<GenerationState, number>;
  blockers: string[];
  timezone: string;
}
export interface RotaTemplateRequest {
  request_reference: string;
  expected_version: number;
  effective_start: string;
  effective_end: string;
  rules: {weekday:number;caregiver_id:string}[];
  rationale: string;
}
export interface RotaTemplate {
  version:number;
  template_id:string;
  template:RotaTemplateRequest;
  recorded_at:string;
  recorded_by_user_id:string;
}
export type RotaAssignmentState = "eligible"|"preserved"|"outside_template"|"no_rule"|"past"|"unknown_availability"|"unavailable"|"compliance_blocked"|"overlapping_visit"|"batch_overlap"|"client_overlap"|"missing_caregiver"|"recorded_evv";
export interface RotaAssignmentPreview {
  care_plan_id:string;
  template_version:number;
  window_start:string;
  window_end:string;
  snapshot_token:string;
  items:{visit_id:string;start:string;end:string;caregiver_id:string|null;actual_caregiver_id:string|null;state:RotaAssignmentState;reason:string|null;conflicting_visit_id:string|null}[];
  counts:Partial<Record<RotaAssignmentState,number>>;
  timezone:string;
}
export interface RotaAssignmentReceipt {
  batch_id:string;
  template_version:number;
  assigned_visit_ids:string[];
  skipped_count:number;
}
export interface RotaBatchSummary extends RotaAssignmentReceipt {
  sequence:number;
  recorded_at:string;
  recorded_by_user_id:string;
}
export interface RotaBatchDetail extends RotaBatchSummary {
  snapshot:RotaAssignmentPreview;
}
export interface RotaEditCandidate {
  visit_id: string;
  start: string;
  end: string;
  status: string;
  updated_at: string;
  caregiver_id: string | null;
  blocked: string | null;
  replacement_blocked: string | null;
}
export interface RotaEditRequest {
  edits: {visit_id:string;replacement_start:string|null;expected_caregiver_id?:string;replacement_caregiver_id?:string}[];
  rationale: string;
}
export interface RotaEditPreview {
  snapshot_token: string;
  timezone: string;
  items: (RotaEditCandidate & {replacement_start:string|null;replacement_end:string|null;replacement_caregiver_id:string|null;assignment_epoch:number|null;assignment_released:boolean})[];
  can_apply: boolean;
}
export interface RotaEditReceipt {
  batch_id: string;
  sequence: number;
  actor_user_id: string;
  request: RotaEditRequest;
  snapshot: RotaEditPreview;
  changes: {visit_id:string;replacement_visit_id:string|null;replacement_caregiver_id:string|null;released_caregiver_id:string|null}[];
}
export interface RotaEditHistory {
  items: {batch_id:string;sequence:number;recorded_at:string;count:number}[];
  next_before_sequence: number|null;
}
export interface CarePlan {
  id: string;
  client_id: string;
  authorized_tasks: unknown[];
  /** Holds an iCalendar RRULE under `rrule`. Shape is open — see `CarePlanCreate`. */
  visit_frequency_rule: Record<string, unknown>;
  effective_start: string;
  effective_end: string | null;
  default_service_type_code: string | null;
}

export interface AgencyUser {
  id: string;
  email: string;
  role: string;
  status: string;
  mfa_enrolled: boolean;
  created_at: string;
  /** Set once an administrator has ended this user's sessions. */
  sessions_revoked_at: string | null;
  /** Why the account was disabled, when it is. Null for an account in service. */
  disabled_reason: string | null;
}

export interface ReviewStatus {
  review_type: string;
  last_performed_on: string | null;
  last_outcome: string | null;
  next_due_on: string | null;
  is_overdue: boolean;
  never_performed: boolean;
}

/* --- Endpoint wrappers --------------------------------------------------------------- */

export const api = {
  me: (token: string) => apiFetch<AgencyUser>("/v1/auth/me", { token }),

  /**
   * Public self-serve sign-up. The one call in this client with no token, by necessity:
   * there is no tenant to authenticate against until it returns.
   */
  createAgency: (body: Record<string, unknown>) =>
    apiFetch<Agency>("/v1/agencies", { method: "POST", body }),

  startMfaEnrolment: (token: string, currentCode?: string) =>
    apiFetch<MfaEnrolmentStarted>("/v1/auth/mfa/enroll", {
      token,
      method: "POST",
      body: { current_code: currentCode ?? null },
    }),

  confirmMfaEnrolment: (token: string, code: string) =>
    apiFetch<TokenPair>("/v1/auth/mfa/confirm", { token, method: "POST", body: { code } }),

  login: (email: string, password: string, mfaCode?: string) =>
    apiFetch<TokenPair>("/v1/auth/login", {
      method: "POST",
      // Omitted rather than sent empty: the API distinguishes "no code supplied" from "wrong
      // code", and an empty string would turn the first into the second.
      body: mfaCode ? { email, password, mfa_code: mfaCode } : { email, password },
    }),

  agency: (token: string, agencyId: string) =>
    apiFetch<Agency>(`/v1/agencies/${agencyId}`, { token }),

  visits: (token: string, query = "") =>
    apiFetch<VisitPage>(`/v1/visits${query}`, { token }),

  visitSummary: (token: string) =>
    apiFetch<VisitSummary>("/v1/visits/summary", { token }),

  gaps: (token: string, withinHours = 48) =>
    apiFetch<Visit[]>(`/v1/visits/gaps?within_hours=${withinHours}`, { token }),

  suggestions: (token: string, visitId: string) =>
    apiFetch<CaregiverSuggestion[]>(`/v1/visits/${visitId}/suggested-caregivers`, { token }),

  assign: (token: string, visitId: string, caregiverId: string, expectedUnassigned = false) =>
    apiFetch<Visit>(`/v1/visits/${visitId}/assign`, {
      token,
      method: "POST",
      body: { caregiver_id: caregiverId, expected_unassigned: expectedUnassigned },
    }),

  visit: (token: string, visitId: string) =>
    apiFetch<Visit>(`/v1/visits/${visitId}`, { token }),

  replaceCaregiver: (token: string, visitId: string, caregiverId: string, expectedCaregiverId: string, reason: string) =>
    apiFetch<Visit>(`/v1/visits/${visitId}/assign`, {
      token,
      method: "POST",
      body: { caregiver_id: caregiverId, expected_caregiver_id: expectedCaregiverId, replacement_reason: reason },
    }),

  caregivers: (token: string) => apiFetch<Caregiver[]>("/v1/caregivers", { token }),

  availability: (token: string, caregiverId: string) =>
    apiFetch<AvailabilityUpdate>(`/v1/caregivers/${caregiverId}/availability`, { token }),

  replaceAvailability: (
    token: string,
    caregiverId: string,
    windows: AvailabilityWindow[],
    expectedWindows: AvailabilityWindow[],
  ) =>
    apiFetch<AvailabilityUpdate>(`/v1/caregivers/${caregiverId}/availability`, {
      token,
      method: "PATCH",
      body: { windows, expected_windows: expectedWindows },
    }),

  assignmentRisks: (token: string, offset: number, horizonDays: number) =>
    apiFetch<AssignmentRiskPage>(
      `/v1/visits/assignment-risks?offset=${offset}&horizon_days=${horizonDays}&limit=50`,
      { token },
    ),

  visitCompliance: (token: string, visitId: string) =>
    apiFetch<ComplianceFinding[]>(`/v1/visits/${visitId}/compliance`, { token }),

  credentialExpirations: (token: string, horizonDays = 60) =>
    apiFetch<ExpiringCredential[]>(
      `/v1/reports/credential-expirations?horizon_days=${horizonDays}`,
      { token },
    ),

  jobPostings: (token: string) => apiFetch<JobPosting[]>("/v1/job-postings", { token }),

  applicantsFor: (token: string, postingId: string) =>
    apiFetch<Applicant[]>(`/v1/job-postings/${postingId}/applicants`, { token }),

  funnel: (token: string) => apiFetch<FunnelStage[]>("/v1/reports/recruiting-funnel", { token }),

  complianceReviews: (token: string, agencyId: string) =>
    apiFetch<ReviewStatus[]>(`/v1/agencies/${agencyId}/compliance-reviews`, { token }),

  exceptions: (token: string, includeResolved = false) =>
    apiFetch<ComplianceException[]>(
      `/v1/compliance-exceptions?include_resolved=${includeResolved}`,
      { token },
    ),

  offlineEvidence: (token: string, id: string) =>
    apiFetch<OfflineEvidenceReview>(`/v1/compliance-exceptions/${id}/offline-evidence`, { token }),

  createOfflineRecovery: (token: string, body: OfflineRecoveryReport) =>
    apiFetch<{ case_id: string; status: string }>("/v1/offline-recovery-cases", {
      token, method: "POST", body,
    }),

  offlineRecovery: (token: string, id: string) =>
    apiFetch<OfflineRecoveryCase>(`/v1/offline-recovery-cases/${id}`, { token }),

  recoveryCases: (token: string, status: string, reference: string, offset: number) => {
    const query = new URLSearchParams({ status, offset: String(offset), limit: "25" });
    if (reference) query.set("reference", reference);
    return apiFetch<{ items: RecoverySummary[]; has_more: boolean }>(
      `/v1/offline-recovery-cases?${query}`, { token },
    );
  },

  appendRecoveryEvent: (token: string, id: string, body: RecoveryEvent) =>
    apiFetch<RecoveryEventRecord>(`/v1/offline-recovery-cases/${id}/events`, {
      token, method: "POST", body,
    }),

  recoveryIntegrity: (token: string, id: string) =>
    apiFetch<RecoveryIntegrityView>(`/v1/offline-recovery-cases/${id}/integrity`, { token }),
  observeRecoveryDigest: (token: string, id: string, body: RecoveryDigestObservation) =>
    apiFetch<RecoveryDigestRecord>(`/v1/offline-recovery-cases/${id}/integrity`, { token, method: "POST", body }),
  recoveryAssociationHistory: (token: string, id: string, before?: number) =>
    apiFetch<{ items: RecoveryAssociation[]; next_before_sequence: number | null }>(
      `/v1/offline-recovery-cases/${id}/association/history${before ? "?before_sequence=" + before : ""}`, { token },
    ),
  recoveryIntegrityHistory: (token: string, id: string, before?: number) =>
    apiFetch<{ items: RecoveryDigestRecord[]; next_before_sequence: number | null }>(
      `/v1/offline-recovery-cases/${id}/integrity/history${before ? "?before_sequence=" + before : ""}`, { token },
    ),
  requestAssociationHold: (token: string, id: string, body: AssociationHoldRequest) =>
    apiFetch<{ hold_id: string }>(`/v1/offline-recovery-cases/${id}/association-hold`, { token, method: "POST", body }),
  decideAssociationHold: (token: string, id: string, body: AssociationHoldDecision) =>
    apiFetch<{ hold_id: string }>(`/v1/offline-recovery-cases/${id}/association-hold/decision`, { token, method: "POST", body }),
  associationHoldHistory: (token: string, id: string, before?: number) =>
    apiFetch<{ items: AssociationHold[]; next_before_sequence: number | null }>(
      `/v1/offline-recovery-cases/${id}/association-hold/history${before ? "?before_sequence=" + before : ""}`, { token },
    ),
  requestRecoveryAssociation: (token: string, id: string, body: RecoveryAssociationRequest) =>
    apiFetch<{ request_id: string }>(`/v1/offline-recovery-cases/${id}/association`, { token, method: "POST", body }),
  decideRecoveryAssociation: (token: string, id: string, body: RecoveryAssociationDecision) =>
    apiFetch<{ request_id: string }>(`/v1/offline-recovery-cases/${id}/association/decision`, { token, method: "POST", body }),
  requestCorrection: (token: string, id: string, body: CorrectionProposal) =>
    apiFetch<{ case_id: string }>(`/v1/compliance-exceptions/${id}/correction`, {
      token, method: "POST", body,
    }),
  correctionRegister: (token: string, status: string, reference: string, offset: number) => {
    const query = new URLSearchParams({ status, offset: String(offset), limit: "25" });
    if (reference) query.set("reference", reference);
    return apiFetch<{ items: CorrectionSummary[]; has_more: boolean }>(
      `/v1/correction-cases?${query}`, { token },
    );
  },
  supersedeCorrection: (token: string, id: string, body: { proposal: CorrectionProposal; supersession_reason: string }) =>
    apiFetch<{ case_id: string }>(`/v1/correction-cases/${id}/supersede`, {
      token, method: "POST", body,
    }),
  reconciliation: (token: string, visitId: string) =>
    apiFetch<ReconciliationView>(`/v1/visits/${visitId}/correction-reconciliation`, { token }),
  recordReconciliation: (token: string, visitId: string, body: ReconciliationDecision) =>
    apiFetch<{ decision_id: string }>(`/v1/visits/${visitId}/correction-reconciliation`, {
      token, method: "POST", body,
    }),
  reconciliationHistory: (token: string, visitId: string, before?: number) =>
    apiFetch<{ items: ReconciliationHistorySummary[]; next_before_sequence: number | null }>(
      `/v1/visits/${visitId}/correction-reconciliation/history${before ? "?before_sequence=" + before : ""}`, { token },
    ),
  reconciliationHistoricalRecord: (token: string, visitId: string, decisionId: string) =>
    apiFetch<ReconciliationHistoricalRecord>(`/v1/visits/${visitId}/correction-reconciliation/history/${decisionId}`, { token }),
  correctionImpact: (token: string, visitId: string) =>
    apiFetch<CorrectionImpactView>(`/v1/visits/${visitId}/correction-impact`, { token }),
  recordCorrectionImpact: (token: string, visitId: string, body: CorrectionImpactHandoff) =>
    apiFetch<{ assessment_id: string }>(`/v1/visits/${visitId}/correction-impact`, {
      token, method: "POST", body,
    }),
  correctionImpactHistory: (token: string, visitId: string, before?: number) =>
    apiFetch<{ items: CorrectionImpactHistorySummary[]; next_before_sequence: number | null }>(
      `/v1/visits/${visitId}/correction-impact/history${before ? "?before_sequence=" + before : ""}`, { token },
    ),
  correctionImpactHistorical: (token: string, visitId: string, assessmentId: string) =>
    apiFetch<CorrectionImpactRecord>(`/v1/visits/${visitId}/correction-impact/history/${assessmentId}`, { token }),
  correctionCase: (token: string, id: string) =>
    apiFetch<CorrectionCase>(`/v1/correction-cases/${id}`, { token }),
  decideCorrection: (token: string, id: string, body: CorrectionDecision) =>
    apiFetch<{ case_id: string }>(`/v1/correction-cases/${id}/decision`, {
      token, method: "POST", body,
    }),

  exceptionSummary: (token: string) =>
    apiFetch<ExceptionSummary>("/v1/compliance-exceptions/summary", { token }),

  resolveException: (token: string, id: string, note: string | null, recoveryDisposition?: RecoveryDisposition) =>
    apiFetch<ComplianceException>(`/v1/compliance-exceptions/${id}/resolve`, {
      token,
      method: "POST",
      body: { note, ...(recoveryDisposition ? { recovery_disposition: recoveryDisposition } : {}) },
    }),

  users: (token: string, agencyId: string) =>
    apiFetch<AgencyUser[]>(`/v1/agencies/${agencyId}/users`, { token }),

  inviteUser: (token: string, agencyId: string, body: Record<string, unknown>) =>
    apiFetch<AgencyUser>(`/v1/agencies/${agencyId}/users`, { token, method: "POST", body }),

  changeRole: (token: string, userId: string, role: string) =>
    apiFetch<AgencyUser>(`/v1/users/${userId}/role`, {
      token,
      method: "PATCH",
      body: { role },
    }),

  revokeSessions: (token: string, userId: string, reason: string) =>
    apiFetch<AgencyUser>(`/v1/users/${userId}/revoke-sessions`, {
      token,
      method: "POST",
      body: { reason },
    }),

  disableUser: (token: string, userId: string, reason: string) =>
    apiFetch<AgencyUser>(`/v1/users/${userId}/disable`, {
      token,
      method: "POST",
      body: { reason },
    }),

  enableUser: (token: string, userId: string) =>
    apiFetch<AgencyUser>(`/v1/users/${userId}/enable`, { token, method: "POST" }),

  clients: (token: string) => apiFetch<Client[]>("/v1/clients", { token }),

  client: (token: string, id: string) => apiFetch<Client>(`/v1/clients/${id}`, { token }),

  createClient: (token: string, body: Record<string, unknown>) =>
    apiFetch<Client>("/v1/clients", { token, method: "POST", body }),

  carePlans: (token: string, clientId: string) =>
    apiFetch<CarePlan[]>(`/v1/clients/${clientId}/care-plans`, { token }),

  createCarePlan: (token: string, clientId: string, body: Record<string, unknown>) =>
    apiFetch<CarePlan>(`/v1/clients/${clientId}/care-plans`, { token, method: "POST", body }),

  rotaEditCandidates: (token:string,id:string,start:string,end:string) =>
    apiFetch<{timezone:string;items:RotaEditCandidate[]}>(`/v1/care-plans/${id}/rota-edit-candidates?${new URLSearchParams({window_start:start,window_end:end})}`,{token}),
  rotaEditHistory: (token:string,id:string,before?:string) =>
    apiFetch<RotaEditHistory>(`/v1/care-plans/${id}/rota-edit-batches${before?"?before_sequence="+encodeURIComponent(before):""}`,{token}),
  rotaEditReceipt: (token:string,id:string,batch:string) =>
    apiFetch<RotaEditReceipt>(`/v1/care-plans/${id}/rota-edit-batches/${batch}`,{token}),
  rotaTemplate: (token:string,id:string) =>
    apiFetch<RotaTemplate|null>(`/v1/care-plans/${id}/rota-template`,{token}),
  saveRotaTemplate: (token:string,id:string,body:RotaTemplateRequest) =>
    apiFetch<RotaTemplate>(`/v1/care-plans/${id}/rota-template`,{token,method:"POST",body}),
  rotaTemplateHistory: (token:string,id:string,before?:string) =>
    apiFetch<{items:RotaTemplate[];next_before_version:number|null}>(`/v1/care-plans/${id}/rota-template/history${before?"?before_version="+encodeURIComponent(before):""}`,{token}),
  rotaAssignmentPreview: (token:string,id:string,start:string,end:string) =>
    apiFetch<RotaAssignmentPreview>(`/v1/care-plans/${id}/rota-assignment-preview?${new URLSearchParams({window_start:start,window_end:end})}`,{token}),
  applyRotaAssignment: (token:string,id:string,body:{request_reference:string;snapshot_token:string;window_start:string;window_end:string;acknowledge_unfilled_exceptions:true}) =>
    apiFetch<RotaAssignmentReceipt>(`/v1/care-plans/${id}/rota-assignment-apply`,{token,method:"POST",body}),
  rotaAssignmentBatches: (token:string,id:string,before?:string) =>
    apiFetch<{items:RotaBatchSummary[];next_before_sequence:number|null}>(`/v1/care-plans/${id}/rota-assignment-batches${before?"?before_sequence="+encodeURIComponent(before):""}`,{token}),
  rotaAssignmentBatch: (token:string,id:string,batch:string) =>
    apiFetch<RotaBatchDetail>(`/v1/care-plans/${id}/rota-assignment-batches/${batch}`,{token}),
  generationPreview: (token: string, carePlanId: string, start: string, end: string, duration: string) => {
    const query = new URLSearchParams({window_start:start,window_end:end,duration_minutes:duration});
    return apiFetch<GenerationPreview>(`/v1/care-plans/${carePlanId}/generation-preview?${query}`, {token});
  },
  generateVisits: (token: string, carePlanId: string, body: Record<string, unknown>) =>
    apiFetch<Visit[]>(`/v1/care-plans/${carePlanId}/generate-visits`, {
      token,
      method: "POST",
      body,
    }),
};

/**
 * The CareOS operator console.
 *
 * A separate object rather than more entries on `api`, so a tenant screen cannot reach a
 * platform endpoint by autocomplete. The tokens are different kinds — a platform token has
 * no `agency_id` and is refused by every tenant route — and keeping the two clients apart
 * makes that visible at the call site rather than only in the server's decoder.
 */
export const platformApi = {
  login: (email: string, password: string, mfaCode?: string) =>
    apiFetch<TokenPair>("/v1/platform/auth/login", {
      method: "POST",
      body: mfaCode ? { email, password, mfa_code: mfaCode } : { email, password },
    }),

  me: (token: string) => apiFetch<PlatformOperator>("/v1/platform/me", { token }),

  startMfaEnrolment: (token: string, currentCode?: string) =>
    apiFetch<MfaEnrolmentStarted>("/v1/platform/auth/mfa/enroll", {
      token,
      method: "POST",
      body: { current_code: currentCode ?? null },
    }),

  confirmMfaEnrolment: (token: string, code: string) =>
    apiFetch<TokenPair>("/v1/platform/auth/mfa/confirm", {
      token,
      method: "POST",
      body: { code },
    }),

  fleet: (token: string) => apiFetch<Fleet>("/v1/platform/agencies", { token }),

  agency: (token: string, agencyId: string) =>
    apiFetch<AgencyHealth>(`/v1/platform/agencies/${agencyId}`, { token }),

  suspendAgency: (token: string, agencyId: string, reason: string) =>
    apiFetch<AgencyHealth>(`/v1/platform/agencies/${agencyId}/suspend`, {
      token,
      method: "POST",
      body: { reason },
    }),

  reinstateAgency: (token: string, agencyId: string, note: string) =>
    apiFetch<AgencyHealth>(`/v1/platform/agencies/${agencyId}/reinstate`, {
      token,
      method: "POST",
      body: { note },
    }),

  operators: (token: string) =>
    apiFetch<PlatformOperator[]>("/v1/platform/operators", { token }),

  createOperator: (token: string, body: Record<string, unknown>) =>
    apiFetch<PlatformOperator>("/v1/platform/operators", { token, method: "POST", body }),

  disableOperator: (token: string, operatorId: string, reason: string) =>
    apiFetch<PlatformOperator>(`/v1/platform/operators/${operatorId}/disable`, {
      token,
      method: "POST",
      body: { reason },
    }),

  enableOperator: (token: string, operatorId: string) =>
    apiFetch<PlatformOperator>(`/v1/platform/operators/${operatorId}/enable`, {
      token,
      method: "POST",
    }),

  audit: (token: string, limit = 100) =>
    apiFetch<PlatformAuditEntry[]>(`/v1/platform/audit?limit=${limit}`, { token }),
};
