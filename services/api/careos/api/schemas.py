"""Request and response models for the v1 API.

Shapes follow `05_API_Specification.md`. Two conventions worth stating once:

* Timestamps are ISO 8601 UTC on the wire (Section 1).
* No request model accepts an `agency_id`. The tenant is derived from the token, and
  accepting it as input — even for convenience — would create exactly the client-supplied
  tenant-scoping path Section 1 prohibits.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from careos.modules.agency.models import Role
from careos.modules.platform.models import PlatformRole


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Auth -----------------------------------------------------------------------------


class LoginRequest(BaseModel):
    email: str
    password: str
    #: TOTP code, or one of the recovery codes issued at enrolment. Optional in the schema and
    #: required by the server only for accounts that have enrolled — a client cannot know which
    #: those are before trying, and asking every user for a code they do not have would be
    #: worse than a second round trip for the ones who do.
    mfa_code: str | None = Field(default=None, max_length=32)


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class RefreshRequest(BaseModel):
    refresh_token: str


# --- Agency & users -------------------------------------------------------------------


class AgencyCreate(BaseModel):
    legal_name: str = Field(min_length=1, max_length=300)
    tax_id: str | None = None
    #: Two-letter state codes. These select the EVV adapter and compliance rule set for the
    #: agency (US-1.1.1), so they are validated rather than accepted as free text.
    service_states: list[str] = Field(min_length=1)
    service_lines: list[Literal["home_care", "home_health", "hospice"]] = Field(min_length=1)
    accepted_payer_types: list[
        Literal["medicaid_waiver", "medicare_advantage", "private_pay", "other"]
    ] = Field(min_length=1)
    owner_email: EmailStr
    owner_password: str = Field(min_length=12)

    @field_validator("service_states")
    @classmethod
    def _upper_two_letter(cls, value: list[str]) -> list[str]:
        normalized = []
        for state in value:
            if len(state) != 2 or not state.isalpha():
                raise ValueError(f"{state!r} is not a two-letter state code")
            normalized.append(state.upper())
        return normalized


class AgencyOut(ORMModel):
    id: uuid.UUID
    legal_name: str
    service_states: list[str]
    service_lines: list[str]
    accepted_payer_types: list[str]
    parent_org_id: uuid.UUID | None
    created_at: datetime
    #: `active` or `suspended`. Returned so the admin console can tell an owner why the rest
    #: of the product is refusing them, rather than leaving a suspension visible only as a
    #: failed sign-in.
    status: str


class AgencyUpdate(BaseModel):
    legal_name: str | None = None
    service_states: list[str] | None = None
    service_lines: list[str] | None = None
    accepted_payer_types: list[str] | None = None


class UserInvite(BaseModel):
    email: EmailStr
    role: Role
    phone: str | None = None
    #: Provisional: set at invite time so the account is usable before the managed identity
    #: provider is wired up. Removed with the local password path.
    initial_password: str = Field(min_length=12)


class UserOut(ORMModel):
    id: uuid.UUID
    email: str
    role: Role
    status: str
    mfa_enrolled: bool
    created_at: datetime
    #: When this user's sessions were last cut off, or None. Returned so an administrator can
    #: see that an offboarding actually took effect rather than having to trust that it did.
    sessions_revoked_at: datetime | None = None
    #: Why a disabled account was disabled. Present on the user list so the answer to "why can
    #: this person not sign in?" is on the screen that raises the question.
    disabled_reason: str | None = None


class RoleChange(BaseModel):
    role: Role


class RevokeSessions(BaseModel):
    """Why access is being cut off.

    Required rather than optional, and recorded in the audit log. Revocation is the action an
    agency will need to evidence during an audit — "we removed access when this caregiver left"
    is a claim, and a reason attached to a timestamp is what supports it.
    """

    reason: str = Field(min_length=3, max_length=500)


class MFAEnrolmentStarted(BaseModel):
    """Everything needed to pair an authenticator, returned exactly once.

    The secret and the recovery codes appear in this response and in no other, for the same
    reason a webhook signing secret does: a value any endpoint will hand back again leaks
    through every cached copy of that endpoint. Losing them means enrolling again.
    """

    secret: str
    otpauth_uri: str
    recovery_codes: list[str]


class MFAEnrolStart(BaseModel):
    """Optional proof of the factor currently in force.

    Required by the server when the account is already enrolled, ignored when it is not. That
    asymmetry is the whole point: replacing a second factor is as security-sensitive as using
    it, and without this a stolen session could swap MFA onto the thief's device — and collect
    ten fresh recovery codes on the way.
    """

    current_code: str | None = Field(default=None, max_length=32)


class MFAConfirm(BaseModel):
    code: str = Field(min_length=6, max_length=10)


class DisableUser(BaseModel):
    """Why an account is being disabled.

    Required for the same reason revocation's is: disabling someone's access is an action an
    agency has to be able to evidence later, and it is also the text the next administrator
    reads when they wonder why this person cannot sign in.
    """

    reason: str = Field(min_length=3, max_length=500)


class TerminateCaregiver(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


# --- Clients & care plans -------------------------------------------------------------


class ClientCreate(BaseModel):
    legal_name: str = Field(min_length=1, max_length=300)
    dob: date | None = None
    address: str | None = None
    geo_lat: float | None = Field(default=None, ge=-90, le=90)
    geo_lng: float | None = Field(default=None, ge=-180, le=180)
    service_state: str = Field(min_length=2, max_length=2)
    primary_payer_type: Literal["medicaid_waiver", "medicare_advantage", "private_pay", "other"]

    @field_validator("service_state")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.upper()


class ClientOut(ORMModel):
    id: uuid.UUID
    legal_name: str
    service_state: str
    primary_payer_type: str
    status: str
    created_at: datetime


class CarePlanCreate(BaseModel):
    authorized_tasks: list[dict[str, Any]] = Field(default_factory=list)
    #: iCalendar RRULE plus the time of day visits start.
    visit_frequency_rule: dict[str, Any]
    effective_start: date
    effective_end: date | None = None
    clinical_supervisor_id: uuid.UUID | None = None
    default_service_type_code: str | None = None


class CarePlanOut(ORMModel):
    id: uuid.UUID
    client_id: uuid.UUID
    authorized_tasks: list[Any]
    # The recurrence rule decides which visits generation produces, so it belongs in the
    # response: without it a scheduler about to generate a month of work cannot see the
    # pattern that work will follow, and with more than one plan cannot tell them apart.
    visit_frequency_rule: dict[str, Any]
    effective_start: date
    effective_end: date | None
    default_service_type_code: str | None


class GenerateVisitsRequest(BaseModel):
    preview_token: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    window_start: date
    window_end: date
    duration_minutes: int = Field(default=60, gt=0, le=24 * 60)

    @field_validator("window_end")
    @classmethod
    def _end_after_start(cls, value: date, info) -> date:
        start = info.data.get("window_start")
        if start and value < start:
            raise ValueError("window_end must not precede window_start")
        return value


class RotaTemplateRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    weekday: int = Field(ge=0, le=6, strict=True)
    caregiver_id: uuid.UUID


class RotaTemplateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_reference: uuid.UUID
    expected_version: int = Field(ge=0)
    effective_start: date
    effective_end: date
    rules: list[RotaTemplateRule] = Field(max_length=7)
    rationale: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def validate_template(self) -> RotaTemplateRequest:
        if self.effective_end < self.effective_start:
            raise ValueError("Template end must not precede start")
        if (self.effective_end - self.effective_start).days > 366:
            raise ValueError("Template validity cannot exceed 367 days")
        if len({rule.weekday for rule in self.rules}) != len(self.rules):
            raise ValueError("Each weekday may have only one preferred caregiver")
        self.rules.sort(key=lambda rule: rule.weekday)
        return self


class RotaTemplateOut(BaseModel):
    version: int
    template_id: uuid.UUID
    template: RotaTemplateRequest
    recorded_at: datetime
    recorded_by_user_id: uuid.UUID


class RotaTemplateHistory(BaseModel):
    items: list[RotaTemplateOut]
    next_before_version: int | None


class RotaAssignmentItem(BaseModel):
    visit_id: uuid.UUID
    start: datetime
    end: datetime
    caregiver_id: uuid.UUID | None
    actual_caregiver_id: uuid.UUID | None
    state: Literal[
        "eligible",
        "preserved",
        "outside_template",
        "no_rule",
        "past",
        "unknown_availability",
        "unavailable",
        "compliance_blocked",
        "overlapping_visit",
        "batch_overlap",
        "client_overlap",
        "missing_caregiver",
        "recorded_evv",
    ]
    reason: str | None = None
    conflicting_visit_id: uuid.UUID | None = None


class RotaAssignmentPreview(BaseModel):
    care_plan_id: uuid.UUID
    template_version: int
    window_start: date
    window_end: date
    snapshot_token: str
    items: list[RotaAssignmentItem]
    counts: dict[str, int]
    timezone: str


class RotaAssignmentApply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_reference: uuid.UUID
    snapshot_token: str = Field(pattern=r"^[a-f0-9]{64}$")
    window_start: date
    window_end: date
    acknowledge_unfilled_exceptions: Literal[True]


class RotaAssignmentReceipt(BaseModel):
    batch_id: uuid.UUID
    template_version: int
    assigned_visit_ids: list[uuid.UUID]
    skipped_count: int


class RotaBatchSummary(RotaAssignmentReceipt):
    sequence: int
    recorded_at: datetime
    recorded_by_user_id: uuid.UUID


class RotaBatchHistory(BaseModel):
    items: list[RotaBatchSummary]
    next_before_sequence: int | None


class RotaBatchDetail(RotaBatchSummary):
    snapshot: RotaAssignmentPreview
    request: RotaAssignmentApply


class RotaEditItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    visit_id: uuid.UUID
    replacement_start: AwareDatetime | None = None
    replacement_caregiver_id: uuid.UUID | None = None
    expected_caregiver_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def validate_operation(self) -> RotaEditItem:
        if self.replacement_caregiver_id is not None:
            if (
                self.replacement_start is not None
                or self.expected_caregiver_id is None
                or self.expected_caregiver_id == self.replacement_caregiver_id
            ):
                raise ValueError("Replacement requires a distinct current and new caregiver")
        elif self.expected_caregiver_id is not None and self.replacement_start is None:
            raise ValueError("Releasing an assignment requires a new visit time")
        return self


class RotaEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    edits: list[RotaEditItem] = Field(min_length=1, max_length=50)
    rationale: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def unique_visits(self) -> RotaEditRequest:
        if len({item.visit_id for item in self.edits}) != len(self.edits):
            raise ValueError("Select each visit only once")
        kinds = {
            "replace"
            if item.replacement_caregiver_id is not None
            else "release_move"
            if item.expected_caregiver_id is not None
            else "unassigned"
            for item in self.edits
        }
        if len(kinds) != 1:
            raise ValueError("Review each kind of rota edit in a separate batch")
        if "replace" in kinds and len(self.rationale) > 500:
            raise ValueError("Caregiver replacement reason cannot exceed 500 characters")
        self.edits.sort(key=lambda item: item.visit_id)
        return self


class RotaEditApply(RotaEditRequest):
    request_reference: uuid.UUID
    snapshot_token: str = Field(pattern=r"^[a-f0-9]{64}$")
    acknowledge_cancellation: Literal[True] | None = None
    acknowledge_replacement: Literal[True] | None = None
    acknowledge_assignment_release: Literal[True] | None = None

    @model_validator(mode="after")
    def acknowledge_operation(self) -> RotaEditApply:
        first = self.edits[0]
        required = (
            "acknowledge_replacement"
            if first.replacement_caregiver_id is not None
            else "acknowledge_assignment_release"
            if first.expected_caregiver_id is not None
            else "acknowledge_cancellation"
        )
        acknowledgements = {
            "acknowledge_replacement": self.acknowledge_replacement,
            "acknowledge_assignment_release": self.acknowledge_assignment_release,
            "acknowledge_cancellation": self.acknowledge_cancellation,
        }
        if (
            acknowledgements[required] is not True
            or sum(value is True for value in acknowledgements.values()) != 1
        ):
            raise ValueError("Explicitly acknowledge the selected rota operation")
        return self


class RotaEditCandidate(BaseModel):
    visit_id: uuid.UUID
    start: AwareDatetime
    end: AwareDatetime
    status: str
    updated_at: AwareDatetime
    caregiver_id: uuid.UUID | None
    blocked: str | None
    replacement_blocked: str | None = "protected_status"


class RotaEditCandidates(BaseModel):
    timezone: str
    items: list[RotaEditCandidate]


class RotaEditPreviewItem(RotaEditCandidate):
    replacement_start: AwareDatetime | None
    replacement_end: AwareDatetime | None
    replacement_caregiver_id: uuid.UUID | None = None
    assignment_epoch: int | None = None
    assignment_released: bool = False


class RotaEditPreview(BaseModel):
    snapshot_token: str
    timezone: str
    items: list[RotaEditPreviewItem]
    can_apply: bool


class RotaEditChange(BaseModel):
    visit_id: uuid.UUID
    replacement_visit_id: uuid.UUID | None
    replacement_caregiver_id: uuid.UUID | None = None
    released_caregiver_id: uuid.UUID | None = None


class RotaEditReceipt(BaseModel):
    batch_id: uuid.UUID
    request: RotaEditApply
    snapshot: RotaEditPreview
    changes: list[RotaEditChange]
    sequence: int
    actor_user_id: uuid.UUID


class RotaEditSummary(BaseModel):
    batch_id: uuid.UUID
    sequence: int
    recorded_at: AwareDatetime
    count: int


class RotaEditHistory(BaseModel):
    items: list[RotaEditSummary]
    next_before_sequence: int | None


class GenerationPreviewItem(BaseModel):
    start: datetime
    end: datetime
    state: Literal["new", "existing", "cancelled", "duration_changed", "conflict"]
    existing_visit_id: uuid.UUID | None
    existing_status: str | None
    existing_end: datetime | None
    overlap_visit_ids: list[uuid.UUID]
    overlap_count: int
    planned_overlap: bool


class GenerationPreview(BaseModel):
    care_plan_id: uuid.UUID
    window_start: date
    window_end: date
    duration_minutes: int
    snapshot_token: str
    items: list[GenerationPreviewItem]
    counts: dict[str, int]
    blockers: list[str]
    timezone: str


# --- Visits & EVV ---------------------------------------------------------------------


class VisitOut(ORMModel):
    id: uuid.UUID
    care_plan_id: uuid.UUID
    caregiver_id: uuid.UUID | None
    scheduled_start: datetime
    scheduled_end: datetime
    status: str
    service_type_code: str | None
    service_state: str | None
    payer_type: str | None


class AssignRequest(BaseModel):
    caregiver_id: uuid.UUID
    expected_unassigned: bool = False
    expected_caregiver_id: uuid.UUID | None = None
    replacement_reason: str | None = Field(default=None, min_length=1, max_length=500)


class ConfirmVisitRequest(BaseModel):
    expected_updated_at: AwareDatetime


class GeoPoint(BaseModel):
    lat: Annotated[float, Field(ge=-90, le=90)]
    lng: Annotated[float, Field(ge=-180, le=180)]


class ScheduleChangeNotice(BaseModel):
    notice_id: uuid.UUID
    kind: Literal["assignment_replaced", "assignment_released"]
    scheduled_start: AwareDatetime
    scheduled_end: AwareDatetime
    issued_at: AwareDatetime


class ScheduleChangePage(BaseModel):
    items: list[ScheduleChangeNotice]
    more: bool


class ScheduleChangeReceipt(BaseModel):
    notice_id: uuid.UUID
    receipt_id: uuid.UUID
    acknowledged_at: AwareDatetime


class ScheduleChangeHistoryItem(ScheduleChangeNotice):
    historical_only: bool = False
    original_change_at: AwareDatetime | None = None
    source_audit_id: uuid.UUID | None = None
    time_basis: Literal["source_audit", "retained_visit"] | None = None
    visit_id: uuid.UUID
    receipt_id: uuid.UUID | None
    acknowledged_at: AwareDatetime | None


class ScheduleChangeHistoryPage(BaseModel):
    items: list[ScheduleChangeHistoryItem]
    more: bool


class ScheduleChangeBackfillRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: AwareDatetime
    end: AwareDatetime
    expected_token: str | None = Field(default=None, min_length=64, max_length=64)


class ScheduleChangeBackfillItem(BaseModel):
    source_audit_id: uuid.UUID
    visit_id: uuid.UUID
    kind: Literal["assignment_replaced", "assignment_released"]
    original_change_at: AwareDatetime
    scheduled_start: AwareDatetime
    scheduled_end: AwareDatetime
    historical_only: Literal[True]
    time_basis: Literal["source_audit", "retained_visit"]


class ScheduleChangeBackfillResult(BaseModel):
    items: list[ScheduleChangeBackfillItem]
    snapshot_token: str
    unverifiable: int
    created: int


class ClockInRequest(BaseModel):
    timestamp: datetime
    capture_method: Literal["mobile_gps", "telephony", "manual_exception"] = "mobile_gps"
    geo: GeoPoint | None = None
    #: Generated on-device before connectivity exists, so a replayed offline action is
    #: recognised as the same clock-in rather than a second one
    #: (`05_API_Specification.md` Section 4).
    client_local_uuid: str | None = None
    assignment_epoch: int | None = Field(default=None, ge=0)


class ClockOutRequest(BaseModel):
    timestamp: datetime
    geo: GeoPoint | None = None
    client_local_uuid: str | None = None
    assignment_epoch: int | None = Field(default=None, ge=0)


class OfflineEvidenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["clock_in", "clock_out"]
    timestamp: AwareDatetime
    capture_method: Literal["mobile_gps", "telephony", "manual_exception"]
    geo: GeoPoint | None = None
    exception_reason: str | None = Field(default=None, max_length=500)
    client_local_uuid: str = Field(min_length=1, max_length=128)
    assignment_epoch: int | None = Field(default=None, ge=0)


class OfflineEvidenceReview(BaseModel):
    receipt_id: uuid.UUID
    visit_id: uuid.UUID
    caregiver_id: uuid.UUID
    submitted_at: datetime
    evidence: OfflineEvidenceRequest
    received_assignment_epoch: int | None = None
    correction_case_id: uuid.UUID | None = None
    resolved_at: datetime | None
    resolution_note: str | None


class OfflineEvidenceReceipt(BaseModel):
    receipt_id: uuid.UUID
    status: Literal["received_for_review"] = "received_for_review"


class OfflineRecoveryRequest(BaseModel):
    """A staff-recorded report, never an authenticated device submission."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    office_reference: str = Field(min_length=8, max_length=80, pattern=r"^[A-Za-z0-9._-]+$")
    visit_id: uuid.UUID | None = None
    device_action_reference: str | None = Field(
        default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._-]+$"
    )
    reason: Literal["account_unavailable", "unlinked_evidence", "delivery_refused", "other"]
    note: str = Field(min_length=1, max_length=1000)
    unverified_acknowledged: Literal[True]


class OfflineRecoveryReceipt(BaseModel):
    case_id: uuid.UUID
    status: Literal["recorded_for_assistance"] = "recorded_for_assistance"


RecoveryDisposition = Literal[
    "external_followup", "evidence_unavailable", "duplicate_report", "referred_for_correction"
]


class RecoveryEventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    event_reference: uuid.UUID
    kind: Literal[
        "preservation_requested",
        "external_artifact_registered",
        "external_transfer_recorded",
        "investigation_note",
    ]
    note: str = Field(min_length=1, max_length=1000)
    artifact_reference: str | None = Field(
        default=None, min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._-]+$"
    )
    sha256: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")
    custodian_reference: str | None = Field(
        default=None, min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._-]+$"
    )

    previous_custodian_reference: str | None = Field(
        default=None, min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._-]+$"
    )

    @model_validator(mode="after")
    def custody_fields(self) -> RecoveryEventRequest:
        custody = self.kind in {"external_artifact_registered", "external_transfer_recorded"}
        fields = (self.artifact_reference, self.sha256, self.custodian_reference)
        if custody and not all(fields):
            raise ValueError("Custody events require artifact, digest and custodian references")
        if not custody and any(value is not None for value in fields):
            raise ValueError("Custody metadata belongs only to external custody events")
        if self.kind == "external_transfer_recorded":
            if not self.previous_custodian_reference:
                raise ValueError("Transfer requires the previous custodian reference")
            if self.previous_custodian_reference == self.custodian_reference:
                raise ValueError("Transfer must identify a different custodian")
        elif self.previous_custodian_reference is not None:
            raise ValueError("Previous custodian reference is only valid for transfers")
        if self.sha256:
            self.sha256 = self.sha256.lower()
        return self


class RecoveryEventOut(BaseModel):
    sequence: int
    event: RecoveryEventRequest
    recorded_by_user_id: uuid.UUID
    recorded_at: datetime


class OfflineRecoverySummary(BaseModel):
    case_id: uuid.UUID
    office_reference: str
    reason: str
    recorded_at: datetime
    resolved_at: datetime | None
    disposition: RecoveryDisposition | None = None


class OfflineRecoveryPage(BaseModel):
    items: list[OfflineRecoverySummary]
    has_more: bool


class RecoveryDigestObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    observation_reference: uuid.UUID
    artifact_reference: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._-]+$")
    custody_sequence: int = Field(ge=1)
    observed_sha256: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    rationale: str = Field(min_length=1, max_length=1000)
    unverified_acknowledged: Literal[True]

    @model_validator(mode="after")
    def normalize_digest(self) -> RecoveryDigestObservation:
        self.observed_sha256 = self.observed_sha256.lower()
        return self


class RecoveryDigestRecord(BaseModel):
    observation_id: uuid.UUID
    sequence: int
    observation: RecoveryDigestObservation
    recorded_by_user_id: uuid.UUID
    recorded_at: datetime
    expected_sha256: str
    matches_reported_digest: bool
    file_verified_by_server: Literal[False] = False


class RecoveryArtifactIntegrity(BaseModel):
    artifact_reference: str
    custody_sequence: int
    reported_sha256: str
    latest_custodian_reference: str
    latest_custody_actor_id: uuid.UUID
    registered_by_user_id: uuid.UUID
    latest_observation: RecoveryDigestRecord | None
    observation_current: bool
    mismatch_recorded: bool
    file_verified_by_server: Literal[False] = False


class SyntheticEvidenceCopy(BaseModel):
    copy_id: uuid.UUID
    artifact_reference: str
    custody_sequence: int
    sha256: str
    byte_count: int
    uploaded_by_user_id: uuid.UUID
    created_at: AwareDatetime
    synthetic_only: Literal[True] = True
    authenticity_established: Literal[False] = False


class SyntheticEvidenceVerification(SyntheticEvidenceCopy):
    verification_id: uuid.UUID
    stored_bytes_match: bool
    custody_current: bool
    verified_by_user_id: uuid.UUID


class RecoveryIntegrityView(BaseModel):
    artifacts: list[RecoveryArtifactIntegrity]
    truncated: bool
    referral_blocked: bool


class RecoveryAssociationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_reference: uuid.UUID
    visit_id: uuid.UUID
    rationale: str = Field(min_length=1, max_length=1000)
    unverified_acknowledged: Literal[True]


class RecoveryAssociationDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: uuid.UUID
    outcome: Literal["confirmed", "rejected"]
    rationale: str = Field(min_length=1, max_length=1000)
    unverified_acknowledged: Literal[True]


class RecoveryAssociationOut(BaseModel):
    request_id: uuid.UUID
    sequence: int
    request: RecoveryAssociationRequest
    requested_by_user_id: uuid.UUID
    requested_at: datetime
    candidate_scheduled_start: datetime
    candidate_scheduled_end: datetime
    candidate_current: bool
    decision: RecoveryAssociationDecision | None
    decided_by_user_id: uuid.UUID | None
    decided_at: datetime | None


class RecoveryAssociationHistoryPage(BaseModel):
    items: list[RecoveryAssociationOut]
    next_before_sequence: int | None


class RecoveryIntegrityHistoryPage(BaseModel):
    items: list[RecoveryDigestRecord]
    next_before_sequence: int | None


AssociationSafetyStatus = Literal["pending", "upheld", "withdrawn"]


class AssociationHoldRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_reference: uuid.UUID
    rationale: str = Field(min_length=1, max_length=1000)
    review_only_acknowledged: Literal[True]


class AssociationHoldDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    hold_id: uuid.UUID
    outcome: Literal["upheld", "withdrawn"]
    rationale: str = Field(min_length=1, max_length=1000)
    review_only_acknowledged: Literal[True]


class AssociationHoldOut(BaseModel):
    hold_id: uuid.UUID
    sequence: int
    visit_id: uuid.UUID
    status: AssociationSafetyStatus
    request: AssociationHoldRequest
    requested_by_user_id: uuid.UUID
    requested_at: datetime
    decision: AssociationHoldDecision | None
    decided_by_user_id: uuid.UUID | None
    decided_at: datetime | None


class AssociationHoldPage(BaseModel):
    items: list[AssociationHoldOut]
    next_before_sequence: int | None


class AssociationHoldReceipt(BaseModel):
    hold_id: uuid.UUID


class RecoveryAssociationReceipt(BaseModel):
    request_id: uuid.UUID


class OfflineRecoveryCase(BaseModel):
    case_id: uuid.UUID
    report: OfflineRecoveryRequest
    recorded_by_user_id: uuid.UUID
    recorded_at: datetime
    resolved_at: datetime | None
    resolution_note: str | None
    disposition: RecoveryDisposition | None = None
    events: list[RecoveryEventOut] = Field(default_factory=list)
    events_truncated: bool = False
    correction_case_id: uuid.UUID | None = None
    effective_visit_id: uuid.UUID | None = None
    association: RecoveryAssociationOut | None = None
    association_hold: AssociationHoldOut | None = None


class CorrectionProposal(BaseModel):
    """A proposed time correction, not an instruction to modify accepted care."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_reference: uuid.UUID
    proposed_clock_in: AwareDatetime
    proposed_clock_out: AwareDatetime
    reason: str = Field(min_length=1, max_length=1000)
    review_only_acknowledged: Literal[True]

    @model_validator(mode="after")
    def clock_order(self) -> CorrectionProposal:
        if self.proposed_clock_out <= self.proposed_clock_in:
            raise ValueError("Proposed clock-out must be after clock-in")
        return self


class CorrectionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    outcome: Literal["endorsed_for_external_review", "rejected"]
    note: str = Field(min_length=1, max_length=1000)
    review_only_acknowledged: Literal[True]


class CorrectionBaseline(BaseModel):
    visit_id: uuid.UUID
    caregiver_id: uuid.UUID | None
    assignment_epoch: int
    visit_status: str
    scheduled_start: datetime
    scheduled_end: datetime
    evv_id: uuid.UUID | None
    clock_in_time: datetime | None
    clock_out_time: datetime | None
    transmission_status: str | None


CorrectionStatus = Literal["pending", "endorsed_for_external_review", "rejected", "superseded"]


class CorrectionSupersession(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    proposal: CorrectionProposal
    supersession_reason: str = Field(min_length=1, max_length=1000)


class CorrectionSummary(BaseModel):
    case_id: uuid.UUID
    source_case_id: uuid.UUID
    revision: int
    review_status: CorrectionStatus
    created_at: datetime
    resolved_at: datetime | None


class CorrectionPage(BaseModel):
    items: list[CorrectionSummary]
    has_more: bool


class CorrectionCase(BaseModel):
    association_safety_status: AssociationSafetyStatus | None = None
    case_id: uuid.UUID
    source_case_id: uuid.UUID
    source_kind: Literal["recovery", "dispute"]
    revision: int = 1
    review_status: CorrectionStatus = "pending"
    previous_case_id: uuid.UUID | None = None
    superseded_by_case_id: uuid.UUID | None = None
    supersession_reason: str | None = None
    proposal: CorrectionProposal
    baseline: CorrectionBaseline
    requested_by_user_id: uuid.UUID
    requested_at: datetime
    decision: CorrectionDecision | None = None
    decided_by_user_id: uuid.UUID | None = None
    decided_at: datetime | None = None
    applied: Literal[False] = False


class CorrectionReceipt(BaseModel):
    case_id: uuid.UUID


class ReconciliationSource(BaseModel):
    association_safety_status: AssociationSafetyStatus | None = None
    source_case_id: uuid.UUID
    source_kind: Literal["recovery", "dispute"]
    closed: bool
    disposition: RecoveryDisposition | None
    correction_case_id: uuid.UUID | None
    correction_revision: int | None
    review_status: CorrectionStatus | None
    proposed_clock_in: datetime | None
    proposed_clock_out: datetime | None
    baseline_current: bool | None
    requested_by_user_id: uuid.UUID | None


class ReconciliationDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_reference: uuid.UUID
    snapshot_token: str = Field(pattern=r"^[a-f0-9]{64}$")
    outcome: Literal["selected_for_external_review", "no_candidate_selected"]
    selected_case_id: uuid.UUID | None = None
    rationale: str = Field(min_length=1, max_length=2000)
    review_only_acknowledged: Literal[True]

    @model_validator(mode="after")
    def selection_required(self) -> ReconciliationDecision:
        if (self.outcome == "selected_for_external_review") != (self.selected_case_id is not None):
            raise ValueError("Selection outcome must match the selected case")
        return self


class ReconciliationRecord(BaseModel):
    decision_id: uuid.UUID
    sequence: int
    recorded_by_user_id: uuid.UUID
    recorded_at: datetime
    decision: ReconciliationDecision
    current: bool


class ReconciliationSnapshot(BaseModel):
    visit_id: uuid.UUID
    baseline: CorrectionBaseline
    snapshot_token: str
    sources: list[ReconciliationSource]
    distinct_candidate_times: int
    blockers: list[str]
    eligible_case_ids: list[uuid.UUID]
    applied: Literal[False] = False


class ReconciliationView(ReconciliationSnapshot):
    latest_decision: ReconciliationRecord | None


class ReconciliationHistorySummary(BaseModel):
    decision_id: uuid.UUID
    sequence: int
    recorded_by_user_id: uuid.UUID
    recorded_at: datetime
    outcome: Literal["selected_for_external_review", "no_candidate_selected"]
    selected_case_id: uuid.UUID | None


class ReconciliationHistoryPage(BaseModel):
    items: list[ReconciliationHistorySummary]
    next_before_sequence: int | None


class ReconciliationHistoricalRecord(ReconciliationHistorySummary):
    decision: ReconciliationDecision
    snapshot: ReconciliationSnapshot
    applied: Literal[False] = False


class ReconciliationReceipt(BaseModel):
    decision_id: uuid.UUID


class CorrectionImpactTiming(BaseModel):
    recorded_clock_in: datetime | None
    recorded_clock_out: datetime | None
    proposed_clock_in: datetime | None
    proposed_clock_out: datetime | None
    recorded_duration_seconds: float | None
    proposed_duration_seconds: float | None
    duration_delta_seconds: float | None
    clock_in_delta_seconds: float | None
    clock_out_delta_seconds: float | None


class CorrectionImpactExposure(BaseModel):
    evv_record_present: bool
    transmission_status: str | None
    transmission_attempts: int
    last_transmission_at: datetime | None
    vendor_reference_present: bool
    transmitted_snapshot_present: bool
    exposure: Literal[
        "no_local_record",
        "local_record_no_transmission_evidence",
        "possible_external_exposure",
        "acknowledged",
    ]
    service_state: str | None
    payer_type: str | None
    service_type_code: str | None
    authorization_link_present: bool
    aggregator_mapping_present: bool
    aggregator_submission_sandbox_validated: bool | None
    financial_impact_assessed: Literal[False] = False
    external_records_verified: Literal[False] = False


class CorrectionImpactSnapshot(BaseModel):
    visit_id: uuid.UUID
    reconciliation_decision_id: uuid.UUID | None
    reconciliation_current: bool
    selected_case_id: uuid.UUID | None
    snapshot_token: str
    source_count: int
    timing: CorrectionImpactTiming
    exposure: CorrectionImpactExposure
    handoff_blockers: list[str]
    execution_blockers: list[str]
    execution_allowed: Literal[False] = False
    applied: Literal[False] = False


class CorrectionImpactHandoff(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_reference: uuid.UUID
    snapshot_token: str = Field(pattern=r"^[a-f0-9]{64}$")
    rationale: str = Field(min_length=1, max_length=2000)
    review_only_acknowledged: Literal[True]


class CorrectionImpactRecord(BaseModel):
    assessment_id: uuid.UUID
    sequence: int
    recorded_by_user_id: uuid.UUID
    recorded_at: datetime
    handoff: CorrectionImpactHandoff
    snapshot: CorrectionImpactSnapshot


class CorrectionImpactView(CorrectionImpactSnapshot):
    latest_handoff: CorrectionImpactRecord | None
    latest_handoff_current: bool


class CorrectionImpactHistorySummary(BaseModel):
    assessment_id: uuid.UUID
    sequence: int
    recorded_by_user_id: uuid.UUID
    recorded_at: datetime
    selected_case_id: uuid.UUID


class CorrectionImpactHistoryPage(BaseModel):
    items: list[CorrectionImpactHistorySummary]
    next_before_sequence: int | None


class CorrectionImpactReceipt(BaseModel):
    assessment_id: uuid.UUID


class EVVStatusOut(ORMModel):
    id: uuid.UUID
    scheduled_visit_id: uuid.UUID
    clock_in_time: datetime | None
    clock_out_time: datetime | None
    capture_method: str
    transmission_status: str
    transmission_attempts: int
    aggregator_key: str | None
    #: True only once the state aggregator has acknowledged — not merely received — the
    #: record (`07_Integration_Specifications.md` Section 2).
    is_compliant: bool


class MyVisitClientOut(BaseModel):
    """The client detail a caregiver needs in order to perform an assigned visit.

    Deliberately narrower than `ClientOut`. HIPAA's minimum-necessary rule
    (`08_Security_Architecture.md` Section 1) governs what this surface may carry: a caregiver
    needs the name to greet the right person, the address to get there, and coordinates
    because the geofence rule compares clock-in location against them. Date of birth is not
    required to deliver a personal-care visit, so it is not returned here even though the
    record holds it.
    """

    id: uuid.UUID
    legal_name: str
    address: str | None
    geo_lat: float | None
    geo_lng: float | None


class MyVisitOut(BaseModel):
    """One of the caller's own assigned visits, with everything the app needs offline.

    The EVV state travels with the visit so the app can restore an in-progress visit after a
    reload or a reinstall. Without it, a caregiver who clocked in and then lost the tab would
    have no way to tell whether their clock-in exists, which is the one question this surface
    must always be able to answer.
    """

    id: uuid.UUID
    care_plan_id: uuid.UUID
    scheduled_start: datetime
    scheduled_end: datetime
    status: str
    service_type_code: str | None
    service_state: str | None
    client: MyVisitClientOut
    authorized_tasks: list[Any]
    clock_in_time: datetime | None
    clock_out_time: datetime | None
    updated_at: datetime
    assignment_epoch: int


class ComplianceFindingOut(BaseModel):
    rule_key: str
    severity: str
    message: str
    details: dict[str, Any]


class ClockOutResponse(BaseModel):
    evv: EVVStatusOut
    compliance_findings: list[ComplianceFindingOut]


# --- Caregivers -----------------------------------------------------------------------


class CaregiverCreate(BaseModel):
    legal_name: str = Field(min_length=1, max_length=300)
    dob: date | None = None
    address: str | None = None
    geo_lat: float | None = Field(default=None, ge=-90, le=90)
    geo_lng: float | None = Field(default=None, ge=-180, le=180)
    app_user_id: uuid.UUID | None = None


class CaregiverOut(ORMModel):
    id: uuid.UUID
    legal_name: str
    employment_status: str
    exclusion_check_status: str
    exclusion_checked_at: datetime | None
    created_at: datetime


class AvailabilityWindow(BaseModel):
    start: AwareDatetime
    end: AwareDatetime
    available: bool

    @model_validator(mode="after")
    def validate_interval(self) -> AvailabilityWindow:
        if self.end <= self.start:
            raise ValueError("Availability interval must end after it starts")
        return self


class AvailabilityUpdate(BaseModel):
    windows: list[AvailabilityWindow] = Field(max_length=100)

    @model_validator(mode="after")
    def validate_windows(self) -> AvailabilityUpdate:
        ordered = sorted(self.windows, key=lambda window: window.start)
        if any(left.end > right.start for left, right in zip(ordered, ordered[1:], strict=False)):
            raise ValueError("Availability intervals must not overlap")
        self.windows = ordered
        return self


class AvailabilityReplace(AvailabilityUpdate):
    expected_windows: list[AvailabilityWindow] = Field(max_length=100)


class AssignmentRiskOut(BaseModel):
    visit_id: uuid.UUID
    caregiver_id: uuid.UUID
    scheduled_start: datetime
    scheduled_end: datetime
    reason: str


class AssignmentRiskPage(BaseModel):
    items: list[AssignmentRiskOut]
    scanned: int
    next_offset: int | None


class ExclusionCheckResult(BaseModel):
    """Result of an OIG LEIE / GSA SAM screening.

    Recorded through its own endpoint rather than a general caregiver PATCH: this field
    gates Medicaid-billed scheduling, so every change to it is a discrete, audited event.
    """

    status: Literal["cleared", "flagged"]
    vendor_key: str
    vendor_reference: str | None = None


class ScreeningOrderRequest(BaseModel):
    """Which checks to order from the background-check vendor.

    Empty means the onboarding bundle. Named explicitly rather than defaulted in the handler
    so an agency re-ordering only an exclusion check does not silently pay for a criminal
    history search it did not want.
    """

    checks: list[Literal["exclusion_list", "criminal_history", "sex_offender_registry"]] = Field(
        default_factory=list
    )


class ScreeningRequestOut(ORMModel):
    """An ordered screening and, once it resolves, its verdict.

    `result_payload` is deliberately included: a flagged result's match detail is what an
    administrator adjudicates against fair-hiring law, and hiding it behind a second endpoint
    would mean the decision gets made without it.
    """

    id: uuid.UUID
    caregiver_id: uuid.UUID
    vendor_key: str
    check_types: list[Any]
    vendor_request_id: str | None
    status: str
    result_payload: dict[str, Any]
    completed_at: datetime | None
    created_at: datetime


# --- Pagination -----------------------------------------------------------------------


class Page(BaseModel):
    page: int
    page_size: int
    total: int


class VisitPage(BaseModel):
    items: list[VisitOut]
    page: Page


class VisitSummaryOut(BaseModel):
    as_of: datetime
    total: int
    upcoming: int
    assigned: int
    daily_visits: list[int]


# --- Recruiting (Epic 1.2) --------------------------------------------------------------


class JobPostingCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = None
    required_credential_types: list[str] = Field(default_factory=list)
    service_state: str | None = Field(default=None, min_length=2, max_length=2)


class JobPostingOut(ORMModel):
    id: uuid.UUID
    title: str
    description: str | None
    required_credential_types: list[Any]
    service_state: str | None
    status: str
    created_at: datetime


class ApplicantCreate(BaseModel):
    """Normalized applicant intake.

    Deliberately has no field for date of birth, address, or any demographic attribute.
    The ranking model must not receive protected-class attributes or their proxies
    (`06_Compliance_and_Regulatory_Requirements.md` Section 5), and the most reliable way to
    guarantee that is not to collect them into the hiring record at all.
    """

    job_posting_id: uuid.UUID | None = None
    source: str = "direct"
    full_name: str = Field(min_length=1, max_length=300)
    email: EmailStr | None = None
    phone: str | None = None
    claimed_credentials: list[str] = Field(default_factory=list)
    availability: dict[str, Any] = Field(default_factory=dict)
    geo_lat: float | None = Field(default=None, ge=-90, le=90)
    geo_lng: float | None = Field(default=None, ge=-180, le=180)


class RankingFactorOut(BaseModel):
    factor: str
    weight: float
    rationale: str


class ApplicantOut(ORMModel):
    id: uuid.UUID
    job_posting_id: uuid.UUID | None
    source: str
    full_name: str
    email: str | None
    phone: str | None
    claimed_credentials: list[Any]
    pipeline_stage: str
    ranking_score: float | None
    #: Never empty when `ranking_score` is set — enforced in the database as well.
    ranking_factors: list[Any]
    ranking_model_version: str | None
    created_at: datetime
    #: False while the agency is in its ranking shadow period. When false the three ranking
    #: fields above are null and empty regardless of what is stored, and the list order is
    #: not derived from the model. Sent explicitly so a client can say "ranking is off"
    #: rather than having to infer it from three nulls, which also reads as "not scored yet".
    ranking_displayed: bool = True

    @classmethod
    def from_applicant(cls, applicant: Any, *, display_ranking: bool) -> ApplicantOut:
        """Build the response, withholding the model's output during a shadow period.

        The withholding happens here, at the boundary, rather than by not writing the score:
        the bias audit reads those columns, so they have to exist. What must not happen is
        the number reaching a person who decides who gets hired
        (`13_Phase_1_Launch_Plan.md` 6.3).
        """
        out = cls.model_validate(applicant)
        if display_ranking:
            return out
        return out.model_copy(
            update={
                "ranking_score": None,
                "ranking_factors": [],
                "ranking_model_version": None,
                "ranking_displayed": False,
            }
        )


class RankingDisplayOut(BaseModel):
    """Whether this agency shows AI ranking, and since when."""

    agency_id: uuid.UUID
    ranking_display_enabled: bool
    #: Null while the agency is still in its shadow period.
    enabled_at: datetime | None


class StageChange(BaseModel):
    stage: Literal["screened", "offer", "hired", "rejected"]


class FunnelStageOut(BaseModel):
    stage: str
    count: int
    conversion_from_previous: float | None


# --- Shift matching (Epic 1.4) ----------------------------------------------------------


class CaregiverSuggestionOut(BaseModel):
    caregiver_id: uuid.UUID
    caregiver_name: str
    score: float
    #: Inline reasoning. `09_UX_Design_and_User_Flows.md` principle 4 requires every AI
    #: suggestion to show why, never a bare number.
    factors: list[RankingFactorOut]
    warnings: list[str]


# --- Credentialing (Epic 1.3) -----------------------------------------------------------


class CredentialCreate(BaseModel):
    credential_type: str
    issuing_body: str | None = None
    credential_number: str | None = None
    issue_date: date | None = None
    expiration_date: date | None = None
    verification_status: Literal["pending", "verified", "expired", "rejected"] = "pending"


class CredentialOut(ORMModel):
    id: uuid.UUID
    caregiver_id: uuid.UUID
    credential_type: str
    issuing_body: str | None
    issue_date: date | None
    expiration_date: date | None
    verification_status: str


class ExpiringCredentialOut(BaseModel):
    credential_id: uuid.UUID
    caregiver_id: uuid.UUID
    caregiver_name: str
    credential_type: str
    expiration_date: date
    days_until_expiry: int
    bucket: int
    already_expired: bool


# --- Compliance reviews (06_Compliance Section 9) ----------------------------------------


class ReviewStatusOut(BaseModel):
    review_type: str
    last_performed_on: date | None
    last_outcome: str | None
    next_due_on: date | None
    is_overdue: bool
    #: Distinct from overdue, and more serious: this review has never been run at all.
    never_performed: bool


# --- Compliance exception queue (US-1.4.6) ------------------------------------------------


class ComplianceExceptionOut(ORMModel):
    id: uuid.UUID
    rule_key: str
    severity: str
    entity_type: str
    entity_id: uuid.UUID
    message: str
    details: dict[str, Any]
    created_at: datetime
    resolved_at: datetime | None


class ExceptionSummaryOut(BaseModel):
    total_open: int
    by_severity: dict[str, int]


class ResolveException(BaseModel):
    note: str | None = Field(default=None, max_length=2000)
    recovery_disposition: RecoveryDisposition | None = None


# --- Outbound webhooks (05_API_Specification.md Section 7) ---------------------------------


class WebhookSubscriptionCreate(BaseModel):
    url: str
    #: Which events to receive. Required and non-empty: a subscription that defaulted to
    #: "everything" because a field was omitted would be the wrong default for a system
    #: carrying health data, and one that defaulted to nothing would look broken.
    events: list[str] = Field(min_length=1)
    description: str | None = None


class WebhookSubscriptionOut(BaseModel):
    id: uuid.UUID
    url: str
    events: list[str]
    status: str
    description: str | None
    disabled_reason: str | None
    consecutive_failures: int
    last_success_at: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class WebhookSubscriptionCreated(WebhookSubscriptionOut):
    """The creation response, and the only one that ever contains the secret.

    Returned once and never readable again, which is why the field exists on this model and
    not on `WebhookSubscriptionOut`. A secret a list endpoint hands back is a secret that
    leaks through every screenshot, log, and cached response of that endpoint.
    """

    signing_secret: str


class WebhookSubscriptionUpdate(BaseModel):
    events: list[str] | None = None
    description: str | None = None
    #: `active` or `paused` only. Re-activating clears the failure count, which is what makes
    #: this the way to bring back a subscription the system disabled.
    status: str | None = None
    expected_status: Literal["active", "paused", "disabled"] | None = None
    expected_consecutive_failures: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def reviewed_status_change(self) -> WebhookSubscriptionUpdate:
        reviewed = self.expected_status is not None
        reviewed = reviewed or self.expected_consecutive_failures is not None
        if reviewed and (
            self.status is None
            or self.expected_status is None
            or self.expected_consecutive_failures is None
        ):
            raise ValueError("Reviewed status changes require both expected state fields")
        return self


class WebhookRequeueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_reference: uuid.UUID
    expected_attempts: int = Field(ge=1)
    expected_last_attempt_at: AwareDatetime
    rationale: str = Field(min_length=1, max_length=500)
    duplicate_delivery_acknowledged: Literal[True]


class WebhookRequeueReceipt(BaseModel):
    receipt_id: uuid.UUID
    delivery_id: uuid.UUID
    request_reference: uuid.UUID
    queued_at: AwareDatetime
    previous_attempts: int
    delivery_id_preserved: Literal[True] = True


class WebhookDeliveryOut(BaseModel):
    recovery_blocked: str | None = None
    recovery_receipt: WebhookRequeueReceipt | None = None
    id: uuid.UUID
    subscription_id: uuid.UUID
    event: str
    status: str
    attempts: int
    last_attempt_at: datetime | None
    next_attempt_at: datetime | None
    last_response_status: int | None
    last_error: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# --- Platform console (CareOS-global, not tenant-scoped) ------------------------------------
#
# None of these carry an `agency_id` taken from a request body either — but for the opposite
# reason to the rule at the top of this file. There, the tenant must come from the token. Here
# there is no tenant at all: the caller is a CareOS operator, the agency is named in the path
# for the two endpoints that act on one, and authorization comes from the operator's platform
# role rather than from membership of anything.


class PlatformLoginRequest(BaseModel):
    email: str
    password: str
    mfa_code: str | None = Field(default=None, max_length=32)


class PlatformOperatorOut(ORMModel):
    id: uuid.UUID
    email: str
    display_name: str
    role: PlatformRole
    status: str
    mfa_enrolled: bool
    created_at: datetime
    last_login_at: datetime | None
    sessions_revoked_at: datetime | None
    disabled_reason: str | None


class PlatformOperatorCreate(BaseModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=200)
    role: PlatformRole
    #: Provisional, like the tenant-side invite: set here so the account is usable before the
    #: managed identity provider is wired up, and deleted with the local password path.
    initial_password: str = Field(min_length=16)


class PlatformOperatorDisable(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class AgencyHealthOut(BaseModel):
    """One agency's operational state, as a CareOS operator sees it.

    Every field is a status, an identifier the agency registered under, a count, or a
    timestamp. There is no client, caregiver, applicant, or user named anywhere in it, and
    that is enforced a layer below this model: the database role behind these endpoints has no
    grant on any table those live in.
    """

    agency_id: uuid.UUID
    legal_name: str
    status: str
    suspended_at: datetime | None
    suspended_reason: str | None
    service_states: list[str]
    service_lines: list[str]
    created_at: datetime

    users_total: int
    users_active: int
    owner_admins_active: int
    users_missing_mfa: int
    caregivers_active: int
    clients_active: int

    visits_next_7d: int
    visits_unfilled_next_7d: int

    evv_pending: int
    evv_transmitted: int
    evv_acknowledged: int
    evv_rejected: int
    evv_oldest_pending_at: datetime | None

    exceptions_open_critical: int
    exceptions_open_warning: int
    exceptions_open_info: int

    credentials_expired: int
    credentials_expiring_30d: int

    last_user_login_at: datetime | None


class FleetSummaryOut(BaseModel):
    """Fleet-wide totals, computed from the same rows the list returns.

    Derived rather than queried separately, so the headline figure and the table underneath
    it can never disagree — which is the usual way a summary card starts lying.
    """

    agencies_total: int
    agencies_suspended: int
    agencies_with_rejected_evv: int
    agencies_with_stalled_evv: int
    agencies_with_critical_exceptions: int
    open_critical_exceptions: int


class FleetOut(BaseModel):
    summary: FleetSummaryOut
    agencies: list[AgencyHealthOut]


class SuspendAgencyRequest(BaseModel):
    """Why a tenant is being taken offline.

    Required, and long enough to be a sentence. It is shown to the agency on their own
    sign-in screen and written into their own audit trail, so "non-payment" with no context
    becomes a support call CareOS could have avoided.
    """

    reason: str = Field(min_length=10, max_length=500)


class ReinstateAgencyRequest(BaseModel):
    note: str = Field(min_length=3, max_length=500)


class PlatformAuditEntryOut(BaseModel):
    id: uuid.UUID
    action: str
    actor_display_name: str | None
    subject_agency_id: uuid.UUID | None
    subject_agency_name: str | None
    subject_operator_id: uuid.UUID | None
    details: dict[str, Any]
    source_ip: str | None
    occurred_at: datetime
