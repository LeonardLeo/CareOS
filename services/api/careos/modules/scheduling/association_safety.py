"""Safety hold and independent withdrawal of a historical recovery visit link."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.core.audit import AuditAction, record_audit
from careos.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from careos.core.security import Principal
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling import offline_recovery, recovery_association
from careos.modules.scheduling.models import ComplianceException


async def _original(
    session: AsyncSession, principal: Principal, case: ComplianceException
) -> AuditLog:
    return (
        await session.execute(
            recovery_association._entries(principal, case, AuditAction.evv_recovery_reported)
        )
    ).scalar_one()


async def _hold(
    session: AsyncSession, principal: Principal, case: ComplianceException, hold_id: uuid.UUID
) -> AuditLog:
    entry = (
        await session.execute(
            recovery_association._entries(
                principal, case, AuditAction.evv_association_hold_requested
            ).where(AuditLog.id == hold_id)
        )
    ).scalar_one_or_none()
    if entry is None:
        raise NotFoundError("Association hold not found")
    return entry


async def _decision(
    session: AsyncSession, principal: Principal, case: ComplianceException, hold_id: uuid.UUID
) -> AuditLog | None:
    return (
        await session.execute(
            recovery_association._entries(
                principal, case, AuditAction.evv_association_hold_decided
            ).where(AuditLog.after_state["decision"]["hold_id"].as_string() == str(hold_id))
        )
    ).scalar_one_or_none()


async def request(
    session: AsyncSession, *, principal: Principal, case_id: uuid.UUID, payload: dict[str, Any]
) -> uuid.UUID:
    if principal.role not in offline_recovery.WRITERS:
        raise PermissionDeniedError("Association safety hold is not permitted")
    case = await recovery_association._case(session, principal, case_id)
    prior = (
        await session.execute(
            recovery_association._entries(
                principal, case, AuditAction.evv_association_hold_requested
            ).where(
                AuditLog.after_state["request"]["request_reference"].as_string()
                == payload["request_reference"]
            )
        )
    ).scalar_one_or_none()
    if prior is not None:
        if (
            prior.actor_user_id == principal.user_id
            and (prior.after_state or {}).get("request") == payload
        ):
            return prior.id
        raise ConflictError("Hold reference already used")
    status = await offline_recovery.association_safety_status(session, principal, case)
    if status in {"pending", "withdrawn"}:
        raise ConflictError("Association already held or withdrawn")
    original = await _original(session, principal, case)
    visit_id = await offline_recovery.historical_visit(session, principal, case, original)
    if not visit_id:
        raise ConflictError("No historical visit association to dispute")
    # Source then visit lock: the hold serializes with downstream reconciliation.
    await recovery_association._visit(session, principal, uuid.UUID(visit_id), lock=True)
    sequence = int(case.details.get("association_hold_count", 0)) + 1
    entry = await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_association_hold_requested,
        entity_type=offline_recovery.ENTITY,
        entity_id=case.entity_id,
        after_state={
            "request": payload,
            "visit_id": visit_id,
            "sequence": sequence,
            "status": "pending",
            "applied": False,
        },
    )
    case.details = {
        **case.details,
        "association_hold_count": sequence,
        "association_latest_hold_id": str(entry.id),
        "association_safety_status": "pending",
        "association_safety_event_id": str(entry.id),
    }
    return entry.id


async def decide(
    session: AsyncSession, *, principal: Principal, case_id: uuid.UUID, payload: dict[str, Any]
) -> uuid.UUID:
    if principal.role not in recovery_association.REVIEWERS:
        raise PermissionDeniedError("Association hold decision is not permitted")
    case = await recovery_association._case(session, principal, case_id)
    hold_id = uuid.UUID(payload["hold_id"])
    entry = await _hold(session, principal, case, hold_id)
    if entry.actor_user_id == principal.user_id:
        raise PermissionDeniedError("A different staff member must resolve this hold")
    prior = await _decision(session, principal, case, hold_id)
    if prior is not None:
        if (
            prior.actor_user_id == principal.user_id
            and (prior.after_state or {}).get("decision") == payload
        ):
            return hold_id
        raise ConflictError("Hold already decided")
    status = await offline_recovery.association_safety_status(session, principal, case)
    if status != "pending" or case.details.get("association_latest_hold_id") != str(hold_id):
        raise ConflictError("Hold is not current")
    state = entry.after_state or {}
    original = await _original(session, principal, case)
    if (
        await offline_recovery.historical_visit(session, principal, case, original)
        != state["visit_id"]
    ):
        raise ConflictError("Historical link changed")
    await recovery_association._visit(session, principal, uuid.UUID(state["visit_id"]), lock=True)
    decision = await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_association_hold_decided,
        entity_type=offline_recovery.ENTITY,
        entity_id=case.entity_id,
        after_state={
            "decision": payload,
            "visit_id": state["visit_id"],
            "status": payload["outcome"],
            "identity_verified": False,
            "applied": False,
        },
    )
    case.details = {
        **case.details,
        "association_safety_status": payload["outcome"],
        "association_safety_event_id": str(decision.id),
    }
    return hold_id


async def _view(
    session: AsyncSession, principal: Principal, case: ComplianceException, entry: AuditLog
) -> dict[str, Any]:
    state = entry.after_state or {}
    decision = await _decision(session, principal, case, entry.id)
    result = (decision.after_state or {}) if decision else {}
    return {
        "hold_id": entry.id,
        "sequence": state["sequence"],
        "visit_id": state["visit_id"],
        "status": result.get("status", "pending"),
        "request": state["request"],
        "requested_by_user_id": entry.actor_user_id,
        "requested_at": entry.occurred_at,
        "decision": result.get("decision"),
        "decided_by_user_id": decision.actor_user_id if decision else None,
        "decided_at": decision.occurred_at if decision else None,
    }


async def _audit_read(
    session: AsyncSession, principal: Principal, case: ComplianceException
) -> None:
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_association_hold_viewed,
        entity_type=offline_recovery.ENTITY,
        entity_id=case.entity_id,
    )


async def read(
    session: AsyncSession, principal: Principal, case: ComplianceException
) -> dict[str, Any] | None:
    hold_id = case.details.get("association_latest_hold_id")
    if not hold_id:
        return None
    entry = await _hold(session, principal, case, uuid.UUID(hold_id))
    result = await _view(session, principal, case, entry)
    await _audit_read(session, principal, case)
    return result


async def history(
    session: AsyncSession,
    *,
    principal: Principal,
    case_id: uuid.UUID,
    before_sequence: int | None,
    limit: int,
) -> dict[str, Any]:
    case, _ = await offline_recovery.read_case(session, principal=principal, case_id=case_id)
    query = recovery_association._entries(
        principal, case, AuditAction.evv_association_hold_requested
    )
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
    await _audit_read(session, principal, case)
    return {
        "items": items,
        "next_before_sequence": items[-1]["sequence"] if len(entries) > limit else None,
    }
