"""Independent review of proposed clock times; no EVV or financial mutation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.core.audit import AuditAction, record_audit
from careos.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from careos.core.idempotency import hash_request
from careos.core.security import Principal
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling import offline_recovery, offline_review
from careos.modules.scheduling.assignment_epoch import current_epoch
from careos.modules.scheduling.models import ComplianceException, EVVRecord, ScheduledVisit

RULE = "evv.correction_review_required"
ENTITY = "evv_correction_proposal"
REQUESTERS = offline_recovery.WRITERS
REVIEWERS = frozenset({Role.owner_admin, Role.clinical_supervisor})
READERS = REQUESTERS | {Role.auditor}


async def _locked_case(
    session: AsyncSession, principal: Principal, case_id: uuid.UUID
) -> ComplianceException:
    case = (
        await session.execute(
            select(ComplianceException)
            .where(
                ComplianceException.agency_id == principal.agency_id,
                ComplianceException.id == case_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Review case not found")
    return case


async def _entry(
    session: AsyncSession,
    principal: Principal,
    entity_id: uuid.UUID,
    action: AuditAction,
) -> AuditLog | None:
    return (
        await session.execute(
            select(AuditLog).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == ENTITY,
                AuditLog.entity_id == entity_id,
                AuditLog.action == action.value,
            )
        )
    ).scalar_one_or_none()


async def _baseline(
    session: AsyncSession, principal: Principal, visit_id: uuid.UUID
) -> tuple[dict[str, Any], str]:
    # Same visit-first order as clock mutations; EVV worker updates are also serialized
    # by the record lock. The snapshot is never used to write a replacement record.
    visit = (
        await session.execute(
            select(ScheduledVisit)
            .where(
                ScheduledVisit.agency_id == principal.agency_id,
                ScheduledVisit.id == visit_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if visit is None:
        raise NotFoundError("Visit not found")
    evv = (
        await session.execute(
            select(EVVRecord)
            .where(
                EVVRecord.agency_id == principal.agency_id,
                EVVRecord.scheduled_visit_id == visit_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    snapshot = {
        "visit_id": str(visit.id),
        "caregiver_id": str(visit.caregiver_id) if visit.caregiver_id else None,
        "assignment_epoch": await current_epoch(session, visit),
        "visit_status": visit.status.value,
        "scheduled_start": visit.scheduled_start.isoformat(),
        "scheduled_end": visit.scheduled_end.isoformat(),
        "evv_id": str(evv.id) if evv else None,
        "clock_in_time": evv.clock_in_time.isoformat() if evv and evv.clock_in_time else None,
        "clock_out_time": evv.clock_out_time.isoformat() if evv and evv.clock_out_time else None,
        "transmission_status": evv.transmission_status.value if evv else None,
    }
    # Include otherwise undisplayed EVV details in the change detector. Never expose raw
    # coordinates, vendor payloads or the digest through the review response.
    fingerprint = hash_request(
        {
            "snapshot": snapshot,
            "care_plan_id": str(visit.care_plan_id),
            "evv": (
                {column.name: getattr(evv, column.name) for column in EVVRecord.__table__.columns}
                if evv
                else None
            ),
        }
    )
    return snapshot, fingerprint


async def request(
    session: AsyncSession,
    *,
    principal: Principal,
    source_id: uuid.UUID,
    payload: dict[str, Any],
) -> uuid.UUID:
    if principal.role not in REQUESTERS:
        raise PermissionDeniedError("Correction request is not permitted")
    source = await _locked_case(session, principal, source_id)
    if source.rule_key not in {offline_recovery.RULE, offline_review.RULE}:
        raise NotFoundError("Eligible evidence review case not found")
    if source.resolved_at is None:
        raise ConflictError("Document the source investigation outcome first")
    if (
        source.rule_key == offline_recovery.RULE
        and source.details.get("recovery_disposition") != "referred_for_correction"
    ):
        raise ConflictError("Recovery case must be referred for separate correction review")
    # The source link is server-derived from the immutable report, not supplied by staff.
    source_action = (
        AuditAction.evv_recovery_reported
        if source.rule_key == offline_recovery.RULE
        else AuditAction.evv_offline_submitted
    )
    original = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_id == source.entity_id,
                AuditLog.entity_type == source.entity_type,
                AuditLog.action == source_action.value,
            )
        )
    ).scalar_one_or_none()
    if original is None:
        raise ConflictError("Original evidence report is unavailable")
    original_state = original.after_state or {}
    visit_ref = (
        original_state.get("report", {}).get("visit_id")
        if source.rule_key == offline_recovery.RULE
        else original_state.get("visit_id")
    )
    if not visit_ref:
        raise ConflictError("No independently identified visit is linked to this report")
    existing = await _entry(session, principal, source.id, AuditAction.evv_correction_requested)
    if existing is not None:
        state = existing.after_state or {}
        if existing.actor_user_id != principal.user_id or state.get("proposal") != payload:
            raise ConflictError("A correction review already exists for this source")
        return uuid.UUID(state["case_id"])
    if datetime.fromisoformat(payload["proposed_clock_out"]) > datetime.now(UTC) + timedelta(
        minutes=5
    ):
        raise ConflictError("Proposed care times cannot be in the future")
    snapshot, fingerprint = await _baseline(session, principal, uuid.UUID(visit_ref))
    if snapshot["clock_in_time"] and snapshot["clock_out_time"]:
        same_in = datetime.fromisoformat(snapshot["clock_in_time"]) == datetime.fromisoformat(
            payload["proposed_clock_in"]
        )
        same_out = datetime.fromisoformat(snapshot["clock_out_time"]) == datetime.fromisoformat(
            payload["proposed_clock_out"]
        )
        if same_in and same_out:
            raise ConflictError("Proposed times already match accepted EVV")
    case = ComplianceException(
        agency_id=principal.agency_id,
        rule_key=RULE,
        severity="critical",
        entity_type=ENTITY,
        entity_id=source.id,
        message="Proposed EVV time correction requires independent review.",
        details={"review_status": "pending", "source_case_id": str(source.id)},
    )
    session.add(case)
    await session.flush()
    source.details = {**source.details, "correction_case_id": str(case.id)}
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_correction_requested,
        entity_type=ENTITY,
        entity_id=source.id,
        after_state={
            "case_id": str(case.id),
            "source_kind": "recovery" if source.rule_key == offline_recovery.RULE else "dispute",
            "proposal": payload,
            "baseline": snapshot,
            "fingerprint": fingerprint,
        },
    )
    return case.id


async def read(
    session: AsyncSession, *, principal: Principal, case_id: uuid.UUID
) -> dict[str, Any]:
    if principal.role not in READERS:
        raise PermissionDeniedError("Correction review is not permitted")
    case = await session.get(ComplianceException, case_id)
    if case is None or case.agency_id != principal.agency_id or case.rule_key != RULE:
        raise NotFoundError("Correction review not found")
    requested = await _entry(
        session, principal, case.entity_id, AuditAction.evv_correction_requested
    )
    if requested is None:
        raise NotFoundError("Correction proposal not found")
    decided = await _entry(session, principal, case.entity_id, AuditAction.evv_correction_decided)
    state = requested.after_state or {}
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_correction_viewed,
        entity_type=ENTITY,
        entity_id=case.entity_id,
    )
    return {
        "case_id": case.id,
        "source_case_id": case.entity_id,
        "source_kind": state["source_kind"],
        "proposal": state["proposal"],
        "baseline": state["baseline"],
        "requested_by_user_id": requested.actor_user_id,
        "requested_at": requested.occurred_at,
        "decision": (decided.after_state or {})["decision"] if decided else None,
        "decided_by_user_id": decided.actor_user_id if decided else None,
        "decided_at": decided.occurred_at if decided else None,
        "applied": False,
    }


async def decide(
    session: AsyncSession,
    *,
    principal: Principal,
    case_id: uuid.UUID,
    payload: dict[str, Any],
) -> None:
    if principal.role not in REVIEWERS:
        raise PermissionDeniedError("Independent correction review is not permitted")
    case = await _locked_case(session, principal, case_id)
    if case.rule_key != RULE:
        raise NotFoundError("Correction review not found")
    requested = await _entry(
        session, principal, case.entity_id, AuditAction.evv_correction_requested
    )
    if requested is None:
        raise NotFoundError("Correction proposal not found")
    if requested.actor_user_id == principal.user_id:
        raise PermissionDeniedError("A different staff member must review this proposal")
    previous = await _entry(session, principal, case.entity_id, AuditAction.evv_correction_decided)
    if previous is not None:
        if (
            previous.actor_user_id == principal.user_id
            and (previous.after_state or {}).get("decision") == payload
        ):
            return
        raise ConflictError("Correction review already has a decision")
    if case.resolved_at is not None:
        raise ConflictError("Correction case has been closed")
    state = requested.after_state or {}
    if payload["outcome"] == "endorsed_for_external_review":
        _, current = await _baseline(session, principal, uuid.UUID(state["baseline"]["visit_id"]))
        if current != state["fingerprint"]:
            raise ConflictError("Visit or EVV changed since proposal; do not endorse stale review")
    case.resolved_at = datetime.now(UTC)
    case.resolved_by_user_id = principal.user_id
    case.details = {**case.details, "review_status": payload["outcome"]}
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_correction_decided,
        entity_type=ENTITY,
        entity_id=case.entity_id,
        after_state={"decision": payload, "applied": False},
    )
