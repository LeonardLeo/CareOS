"""Audit trail writer — the one way anything gets into `audit_log`.

`08_Security_Architecture.md` Section 4 requires an attributable, immutable record of every
clinically or financially significant action, plus PHI reads. Two design choices make that
hold in practice:

**The audit row is written in the caller's transaction.** It is not queued, not emitted to a
log shipper, not written by a background worker. If the business change commits, its audit
row commits with it; if the change rolls back, so does the row. There is no window in which
one exists without the other.

**Actions are declared, not free-typed.** `AuditAction` is a closed set, so a typo cannot
quietly produce an action name that later audit queries filter out and nobody notices.
"""

from __future__ import annotations

import enum
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from careos.core.context import current_request_id, current_source_ip
from careos.core.security import Principal
from careos.modules.audit.models import AuditLog


class AuditAction(enum.StrEnum):
    """Auditable actions. Add here before use; do not pass a bare string."""

    agency_created = "agency.created"
    agency_updated = "agency.updated"
    #: A CareOS platform operator taking this agency offline, or putting it back. Written
    #: into the agency's *own* trail as well as the platform's, because the agency has to be
    #: able to see in its own records that this happened and what reason was given — an
    #: action taken on a tenant from outside it is exactly the one that must not be invisible
    #: from inside. `actor_user_id` is null: the actor is not one of this agency's users, and
    #: the details carry the operator's identity instead.
    agency_suspended = "agency.suspended"
    agency_reinstated = "agency.reinstated"
    user_invited = "user.invited"
    user_role_changed = "user.role_changed"
    user_login_succeeded = "user.login_succeeded"
    user_login_failed = "user.login_failed"
    #: An administrator cutting off a user's access, which also causes the caregiver app to
    #: wipe locally cached PHI (`08_Security_Architecture.md` Section 6). Auditable in its own
    #: right: it is the evidence that offboarding actually happened.
    user_sessions_revoked = "user.sessions_revoked"
    mfa_enrolment_started = "user.mfa_enrolment_started"
    mfa_enrolled = "user.mfa_enrolled"
    mfa_reset = "user.mfa_reset"
    user_disabled = "user.disabled"
    user_enabled = "user.enabled"
    caregiver_terminated = "caregiver.terminated"

    client_created = "client.created"
    client_viewed = "client.viewed"
    care_plan_created = "care_plan.created"
    care_plan_updated = "care_plan.updated"

    visits_generated = "visit.generated"
    visit_generation_previewed = "visit.generation_previewed"
    rota_template_saved = "rota.template_saved"
    rota_template_viewed = "rota.template_viewed"
    rota_assignment_previewed = "rota.assignment_previewed"
    rota_assignment_applied = "rota.assignment_applied"
    rota_assignment_history_viewed = "rota.assignment_history_viewed"
    rota_edit_viewed = "rota.edit_viewed"
    rota_edit_applied = "rota.edit_applied"
    visit_cancelled = "visit.cancelled"
    visit_assigned = "visit.assigned"
    visit_confirmed = "visit.confirmed"
    visit_clock_in = "visit.clock_in"
    visit_clock_out = "visit.clock_out"
    #: A caregiver opening their own schedule. It returns client names and addresses, so it is
    #: a PHI read even though the caregiver is entitled to see it for their assigned visits.
    caregiver_schedule_viewed = "visit.caregiver_schedule_viewed"

    evv_transmitted = "evv.transmitted"
    evv_acknowledged = "evv.acknowledged"
    evv_rejected = "evv.rejected"
    evv_offline_submitted = "evv.offline_submitted"
    evv_offline_viewed = "evv.offline_viewed"
    evv_recovery_reported = "evv.recovery_reported"
    evv_recovery_viewed = "evv.recovery_viewed"
    evv_recovery_listed = "evv.recovery_listed"
    evv_recovery_event_recorded = "evv.recovery_event_recorded"
    evv_correction_requested = "evv.correction_requested"
    evv_correction_viewed = "evv.correction_viewed"
    evv_correction_decided = "evv.correction_decided"
    evv_correction_superseded = "evv.correction_superseded"
    evv_correction_listed = "evv.correction_listed"
    evv_reconciliation_viewed = "evv.reconciliation_viewed"
    evv_reconciliation_recorded = "evv.reconciliation_recorded"
    evv_reconciliation_history_viewed = "evv.reconciliation_history_viewed"
    evv_recovery_association_requested = "evv.recovery_association_requested"
    evv_recovery_association_decided = "evv.recovery_association_decided"
    evv_recovery_association_viewed = "evv.recovery_association_viewed"
    evv_association_hold_requested = "evv.association_hold_requested"
    evv_association_hold_decided = "evv.association_hold_decided"
    evv_association_hold_viewed = "evv.association_hold_viewed"
    evv_recovery_digest_observed = "evv.recovery_digest_observed"
    evv_recovery_integrity_viewed = "evv.recovery_integrity_viewed"
    evv_evidence_copy_stored = "evv.evidence_copy_stored"
    evv_evidence_copy_verified = "evv.evidence_copy_verified"
    evv_correction_impact_viewed = "evv.correction_impact_viewed"
    evv_correction_impact_recorded = "evv.correction_impact_recorded"
    evv_correction_impact_history_viewed = "evv.correction_impact_history_viewed"

    caregiver_created = "caregiver.created"
    caregiver_availability_updated = "caregiver.availability_updated"
    credential_added = "credential.added"
    credential_verified = "credential.verified"
    exclusion_check_recorded = "caregiver.exclusion_check_recorded"
    #: A search ordered from a background-check vendor. Audited on its own because it sends
    #: a caregiver's identity data to a subprocessor — the disclosure happens at the order,
    #: not at the result.
    screening_ordered = "caregiver.screening_ordered"
    #: A vendor verdict applied to the caregiver record. Separate from
    #: `exclusion_check_recorded`, which is an administrator typing in what they saw on the
    #: OIG website; this one is the vendor's answer, and an auditor needs to tell them apart.
    screening_completed = "caregiver.screening_completed"

    job_posting_created = "job_posting.created"
    applicant_ingested = "applicant.ingested"
    applicants_ranked = "applicant.ranked"
    applicant_stage_changed = "applicant.stage_changed"
    applicant_hired = "applicant.hired"
    #: Recorded when a scheduler is shown AI-ranked caregiver suggestions. Ranking influences
    #: who gets offered work, so the suggestion event is auditable in its own right.
    shift_suggestions_generated = "visit.suggestions_generated"
    #: The end of an agency's ranking shadow period — the moment model output starts reaching
    #: the people who decide who gets hired. Carries the bias audit it was granted on, which
    #: is what makes "the audit came first" checkable after the fact rather than asserted.
    ranking_display_enabled = "agency.ranking_display_enabled"

    #: A full-agency data export. Audited because the archive is a plaintext PHI extract of
    #: everything the agency holds — the single largest disclosure this system can perform, and
    #: the first thing an auditor asks to see a record of.
    agency_data_exported = "agency.data_exported"

    #: A subscription decides where a stream of this agency's events is sent, so creating or
    #: changing one is a security-relevant act, not a preference.
    webhook_subscription_created = "webhook_subscription.created"
    webhook_subscription_updated = "webhook_subscription.updated"
    webhook_delivery_requeued = "webhook_delivery.requeued"
    webhook_alert_raised = "webhook.alert_raised"
    webhook_alert_resolved = "webhook.alert_resolved"

    compliance_exception_raised = "compliance_exception.raised"
    compliance_exception_resolved = "compliance_exception.resolved"
    workforce_alert_raised = "workforce.alert_raised"
    workforce_alert_resolved = "workforce.alert_resolved"
    caregiver_schedule_change_issued = "caregiver.schedule_change_issued"
    caregiver_schedule_change_acknowledged = "caregiver.schedule_change_acknowledged"
    caregiver_schedule_change_history_viewed = "caregiver.schedule_change_history_viewed"
    caregiver_schedule_change_backfill_reviewed = "caregiver.schedule_change_backfill_reviewed"


#: Actions that constitute access to another person's PHI and are therefore recorded even
#: though they change nothing — HIPAA's audit-control requirement covers reads.
_PHI_READ_ACTIONS: frozenset[AuditAction] = frozenset(
    {
        AuditAction.client_viewed,
        AuditAction.visit_generation_previewed,
        AuditAction.rota_template_viewed,
        AuditAction.rota_assignment_previewed,
        AuditAction.rota_assignment_history_viewed,
        AuditAction.rota_edit_viewed,
        AuditAction.caregiver_schedule_viewed,
        AuditAction.caregiver_schedule_change_history_viewed,
        AuditAction.caregiver_schedule_change_backfill_reviewed,
        AuditAction.evv_offline_viewed,
        AuditAction.evv_recovery_viewed,
        AuditAction.evv_recovery_association_viewed,
        AuditAction.evv_association_hold_viewed,
        AuditAction.evv_recovery_integrity_viewed,
        AuditAction.evv_evidence_copy_verified,
        AuditAction.evv_recovery_listed,
        AuditAction.evv_correction_viewed,
        AuditAction.evv_correction_listed,
        AuditAction.evv_reconciliation_viewed,
        AuditAction.evv_reconciliation_history_viewed,
        AuditAction.evv_correction_impact_viewed,
        AuditAction.evv_correction_impact_history_viewed,
    }
)


async def record_audit(
    session: AsyncSession,
    *,
    principal: Principal | None,
    agency_id: uuid.UUID,
    action: AuditAction,
    entity_type: str,
    entity_id: uuid.UUID | None = None,
    before_state: dict[str, Any] | None = None,
    after_state: dict[str, Any] | None = None,
) -> AuditLog:
    """Append one audit row to the caller's open transaction.

    `principal` may be None for pre-authentication events or explicitly attributed
    system-worker actions. Worker actions must identify their source in after_state.
    """
    entry = AuditLog(
        agency_id=agency_id,
        actor_user_id=principal.user_id if principal else None,
        action=action.value,
        entity_type=entity_type,
        entity_id=entity_id,
        before_state=before_state,
        after_state=after_state,
        is_phi_access=action in _PHI_READ_ACTIONS,
        request_id=current_request_id(),
        source_ip=current_source_ip(),
    )
    session.add(entry)
    # Flush rather than commit: the row must land in the same transaction as the change it
    # describes, and committing here would break that atomicity.
    await session.flush()
    return entry


def diff_state(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Reduce a before/after pair to just the fields that changed.

    Audit rows on wide entities are mostly noise otherwise, and noise is what stops people
    reading audit logs during an investigation.
    """
    changed = {}
    for key in set(before) | set(after):
        old, new = before.get(key), after.get(key)
        if old != new:
            changed[key] = {"before": old, "after": new}
    return changed
