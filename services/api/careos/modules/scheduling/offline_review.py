"""Quarantine disputed offline evidence without modifying visits or accepted EVV."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.core.audit import AuditAction, record_audit
from careos.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from careos.core.idempotency import hash_request
from careos.core.security import Principal
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling.assignment_epoch import current_epoch
from careos.modules.scheduling.models import ComplianceException, ScheduledVisit

RULE = "evv.offline_assignment_dispute"


async def submit(
    session: AsyncSession,
    *,
    principal: Principal,
    visit_id: uuid.UUID,
    evidence: dict[str, Any],
    timestamp: datetime,
) -> uuid.UUID:
    """Accept a claim from a historically assigned caregiver for human review only."""
    if principal.role is not Role.caregiver or principal.caregiver_id is None:
        raise PermissionDeniedError("Offline evidence submission is not permitted")
    visit = (
        await session.execute(
            select(ScheduledVisit)
            .where(ScheduledVisit.id == visit_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if visit is None or visit.agency_id != principal.agency_id:
        raise NotFoundError("Visit not found")

    caregiver_id = str(principal.caregiver_id)
    receipt = uuid.uuid5(
        uuid.NAMESPACE_URL,
        f"careos:offline-review:{principal.agency_id}:{caregiver_id}:"
        f"{visit_id}:{evidence['client_local_uuid']}",
    )
    fingerprint = hash_request(evidence)
    prior = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == "offline_evv_submission",
                AuditLog.entity_id == receipt,
                AuditLog.action == AuditAction.evv_offline_submitted.value,
            )
        )
    ).scalar_one_or_none()
    if prior is not None:
        if (
            prior.actor_user_id != principal.user_id
            or (prior.after_state or {}).get("fingerprint") != fingerprint
        ):
            raise ConflictError("Offline submission reference already used")
        return receipt

    # A restored caregiver may still hold evidence from an older assignment. A current
    # assignment without any replacement is not a fallback route for normal clock actions.
    is_current = visit.caregiver_id == principal.caregiver_id
    epoch = await current_epoch(session, visit)
    captured_epoch = evidence.get("assignment_epoch")
    if captured_epoch is not None and captured_epoch > epoch:
        raise ConflictError("Reported assignment generation is ahead of the server history")
    if is_current and (epoch == 0 or captured_epoch == epoch):
        raise ConflictError("Use the normal clock endpoint for a current assignment")
    previous_assignment = (
        await session.execute(
            select(AuditLog.id)
            .where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == "scheduled_visit",
                AuditLog.entity_id == visit_id,
                or_(
                    AuditLog.action == AuditAction.visit_assigned.value,
                    and_(
                        AuditLog.action == AuditAction.visit_cancelled.value,
                        AuditLog.after_state["replacement_visit_id"].as_string().is_not(None),
                        AuditLog.after_state["status"].as_string() == "cancelled",
                        AuditLog.after_state["caregiver_id"].as_string().is_(None),
                    ),
                ),
                AuditLog.before_state["caregiver_id"].as_string() == caregiver_id,
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if previous_assignment is None and not is_current:
        raise PermissionDeniedError("Offline evidence submission is not permitted")
    if timestamp > datetime.now(UTC) + timedelta(minutes=5):
        raise ConflictError("Capture timestamp is in the future")

    # Preserve the exact submitted evidence in the append-only audit trail. The queue
    # contains only the minimum review summary; no automatic acceptance or transmission.
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_offline_submitted,
        entity_type="offline_evv_submission",
        entity_id=receipt,
        after_state={
            "fingerprint": fingerprint,
            "visit_id": str(visit_id),
            "caregiver_id": caregiver_id,
            "evidence": evidence,
            "previous_assignment_audit_id": (
                str(previous_assignment) if previous_assignment is not None else None
            ),
            "current_assignment_epoch": epoch,
        },
    )
    session.add(
        ComplianceException(
            agency_id=principal.agency_id,
            rule_key=RULE,
            severity="critical",
            entity_type="offline_evv_submission",
            entity_id=receipt,
            message="Caregiver submitted disputed offline evidence. Review before accepting care.",
            details={
                "visit_id": str(visit_id),
                "submitted_by_caregiver_id": caregiver_id,
                "captured_at": timestamp.isoformat(),
                "action_kind": evidence["kind"],
                "receipt_id": str(receipt),
                "evidence_status": "unverified",
            },
        )
    )
    await session.flush()
    return receipt


async def read_case(
    session: AsyncSession, *, principal: Principal, exception_id: uuid.UUID
) -> tuple[ComplianceException, AuditLog]:
    if principal.role not in {
        Role.owner_admin,
        Role.scheduler,
        Role.clinical_supervisor,
        Role.auditor,
    }:
        raise PermissionDeniedError("Offline evidence review is not permitted")
    case = await session.get(ComplianceException, exception_id)
    if case is None or case.agency_id != principal.agency_id or case.rule_key != RULE:
        raise NotFoundError("Offline evidence case not found")
    entry = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == "offline_evv_submission",
                AuditLog.entity_id == case.entity_id,
                AuditLog.action == AuditAction.evv_offline_submitted.value,
            )
        )
    ).scalar_one_or_none()
    if entry is None:
        raise NotFoundError("Offline evidence receipt not found")
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_offline_viewed,
        entity_type="offline_evv_submission",
        entity_id=case.entity_id,
    )
    return case, entry
