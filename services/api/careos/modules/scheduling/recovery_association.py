"""Independent administrative association of originally unlinked recovery reports."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.core.audit import AuditAction, record_audit
from careos.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from careos.core.idempotency import hash_request
from careos.core.security import Principal
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling import offline_recovery
from careos.modules.scheduling.models import ComplianceException, ScheduledVisit

REVIEWERS = frozenset({Role.owner_admin, Role.clinical_supervisor})


def _entries(
    principal: Principal, case: ComplianceException, action: AuditAction
) -> Select[AuditLog]:
    return select(AuditLog).where(
        AuditLog.agency_id == principal.agency_id,
        AuditLog.entity_type == offline_recovery.ENTITY,
        AuditLog.entity_id == case.entity_id,
        AuditLog.action == action.value,
    )


async def _case(
    session: AsyncSession, principal: Principal, case_id: uuid.UUID
) -> ComplianceException:
    case = (
        await session.execute(
            select(ComplianceException)
            .where(
                ComplianceException.id == case_id,
                ComplianceException.agency_id == principal.agency_id,
                ComplianceException.rule_key == offline_recovery.RULE,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Recovery case not found")
    return case


async def _visit(
    session: AsyncSession, principal: Principal, visit_id: uuid.UUID, *, lock: bool
) -> ScheduledVisit:
    query = select(ScheduledVisit).where(
        ScheduledVisit.id == visit_id, ScheduledVisit.agency_id == principal.agency_id
    )
    if lock:
        query = query.with_for_update()
    visit = (
        await session.execute(query.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if visit is None:
        raise NotFoundError("Candidate visit not found")
    return visit


def _fingerprint(visit: ScheduledVisit) -> str:
    return hash_request(
        {
            "visit_id": str(visit.id),
            "care_plan_id": str(visit.care_plan_id),
            "caregiver_id": str(visit.caregiver_id),
            "scheduled_start": visit.scheduled_start.isoformat(),
            "scheduled_end": visit.scheduled_end.isoformat(),
            "updated_at": visit.updated_at.isoformat(),
        }
    )


async def request(
    session: AsyncSession, *, principal: Principal, case_id: uuid.UUID, payload: dict[str, Any]
) -> uuid.UUID:
    if principal.role not in offline_recovery.WRITERS:
        raise PermissionDeniedError("Association request is not permitted")
    case = await _case(session, principal, case_id)
    previous = (
        await session.execute(
            _entries(principal, case, AuditAction.evv_recovery_association_requested).where(
                AuditLog.after_state["request"]["request_reference"].as_string()
                == payload["request_reference"]
            )
        )
    ).scalar_one_or_none()
    if previous is not None:
        if (
            previous.actor_user_id == principal.user_id
            and (previous.after_state or {}).get("request") == payload
        ):
            return previous.id
        raise ConflictError("Association request reference already used")
    original = (
        await session.execute(_entries(principal, case, AuditAction.evv_recovery_reported))
    ).scalar_one()
    if case.resolved_at is not None or case.details.get("correction_case_id"):
        raise ConflictError("Only open recovery reports can be associated")
    if await offline_recovery.effective_visit(session, principal, case, original):
        raise ConflictError("An existing visit association cannot be replaced")
    if case.details.get("association_pending_id"):
        raise ConflictError("A candidate association already awaits review")
    visit = await _visit(session, principal, uuid.UUID(payload["visit_id"]), lock=True)
    sequence = int(case.details.get("association_request_count", 0)) + 1
    entry = await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_recovery_association_requested,
        entity_type=offline_recovery.ENTITY,
        entity_id=case.entity_id,
        after_state={
            "request": payload,
            "sequence": sequence,
            "visit_id": str(visit.id),
            "fingerprint": _fingerprint(visit),
            "scheduled_start": visit.scheduled_start.isoformat(),
            "scheduled_end": visit.scheduled_end.isoformat(),
        },
    )
    case.details = {
        **case.details,
        "association_request_count": sequence,
        "association_pending_id": str(entry.id),
        "association_latest_id": str(entry.id),
        "association_candidate_visit_id": str(visit.id),
    }
    return entry.id


async def decide(
    session: AsyncSession, *, principal: Principal, case_id: uuid.UUID, payload: dict[str, Any]
) -> uuid.UUID:
    if principal.role not in REVIEWERS:
        raise PermissionDeniedError("Association decision is not permitted")
    case = await _case(session, principal, case_id)
    request_id = uuid.UUID(payload["request_id"])
    requested = (
        await session.execute(
            _entries(principal, case, AuditAction.evv_recovery_association_requested).where(
                AuditLog.id == request_id
            )
        )
    ).scalar_one_or_none()
    if requested is None:
        raise NotFoundError("Association request not found")
    if requested.actor_user_id == principal.user_id:
        raise PermissionDeniedError("A different staff member must review this association")
    prior = (
        await session.execute(
            _entries(principal, case, AuditAction.evv_recovery_association_decided).where(
                AuditLog.after_state["decision"]["request_id"].as_string() == str(request_id)
            )
        )
    ).scalar_one_or_none()
    if prior is not None:
        if (
            prior.actor_user_id == principal.user_id
            and (prior.after_state or {}).get("decision") == payload
        ):
            return request_id
        raise ConflictError("Association request already decided")
    if (
        case.resolved_at is not None
        or case.details.get("association_pending_id") != str(request_id)
    ):
        raise ConflictError("Association request is not current")
    state = requested.after_state or {}
    try:
        visit = await _visit(session, principal, uuid.UUID(state["visit_id"]), lock=True)
    except NotFoundError:
        if payload["outcome"] == "confirmed":
            raise ConflictError(
                "Candidate visit unavailable; reject and submit a fresh association"
            ) from None
        visit = None
    if payload["outcome"] == "confirmed" and (
        visit is None or _fingerprint(visit) != state["fingerprint"]
    ):
        raise ConflictError("Candidate visit changed; reject and submit a fresh association")
    details = {**case.details}
    details.pop("association_pending_id", None)
    details.pop("association_candidate_visit_id", None)
    if payload["outcome"] == "confirmed":
        assert visit is not None
        details["associated_visit_id"] = str(visit.id)
    case.details = details
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_recovery_association_decided,
        entity_type=offline_recovery.ENTITY,
        entity_id=case.entity_id,
        after_state={
            "decision": payload,
            "outcome": payload["outcome"],
            "visit_id": state["visit_id"],
            "identity_verified": False,
            "applied": False,
        },
    )
    return request_id


async def read(
    session: AsyncSession, principal: Principal, case: ComplianceException
) -> dict[str, Any] | None:
    latest = case.details.get("association_latest_id")
    if not latest:
        return None
    requested = (
        await session.execute(
            _entries(principal, case, AuditAction.evv_recovery_association_requested).where(
                AuditLog.id == uuid.UUID(latest)
            )
        )
    ).scalar_one()
    return await _view(session, principal, case, requested)


async def _view(
    session: AsyncSession, principal: Principal, case: ComplianceException, requested: AuditLog
) -> dict[str, Any]:
    state = requested.after_state or {}
    decision = (
        await session.execute(
            _entries(principal, case, AuditAction.evv_recovery_association_decided).where(
                AuditLog.after_state["decision"]["request_id"].as_string() == str(requested.id)
            )
        )
    ).scalar_one_or_none()
    try:
        visit = await _visit(session, principal, uuid.UUID(state["visit_id"]), lock=False)
    except NotFoundError:
        visit = None
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_recovery_association_viewed,
        entity_type=offline_recovery.ENTITY,
        entity_id=case.entity_id,
    )
    return {
        "request_id": requested.id,
        "sequence": state["sequence"],
        "request": state["request"],
        "requested_by_user_id": requested.actor_user_id,
        "requested_at": requested.occurred_at,
        "candidate_scheduled_start": state["scheduled_start"],
        "candidate_scheduled_end": state["scheduled_end"],
        "candidate_current": visit is not None and _fingerprint(visit) == state["fingerprint"],
        "decision": (decision.after_state or {})["decision"] if decision else None,
        "decided_by_user_id": decision.actor_user_id if decision else None,
        "decided_at": decision.occurred_at if decision else None,
    }


async def history(
    session: AsyncSession,
    *,
    principal: Principal,
    case_id: uuid.UUID,
    before_sequence: int | None,
    limit: int,
) -> dict[str, Any]:
    case, _ = await offline_recovery.read_case(session, principal=principal, case_id=case_id)
    query = _entries(principal, case, AuditAction.evv_recovery_association_requested)
    if before_sequence is not None:
        query = query.where(AuditLog.after_state["sequence"].as_integer() < before_sequence)
    entries = list(
        (
            await session.execute(
                query.order_by(AuditLog.after_state["sequence"].as_integer().desc()).limit(
                    limit + 1
                )
            )
        ).scalars()
    )
    items = [await _view(session, principal, case, entry) for entry in entries[:limit]]
    return {
        "items": items,
        "next_before_sequence": items[-1]["sequence"] if len(entries) > limit else None,
    }
