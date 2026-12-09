"""Staff-assisted recovery reports, distinct from authenticated EVV or device evidence."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.core import idempotency
from careos.core.audit import AuditAction, record_audit
from careos.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from careos.core.security import Principal
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling.models import ComplianceException, ScheduledVisit

RULE = "evv.offline_recovery_required"
ENTITY = "offline_recovery_report"
WRITERS = frozenset({Role.owner_admin, Role.scheduler, Role.clinical_supervisor})


async def report(
    session: AsyncSession, *, principal: Principal, payload: dict[str, Any]
) -> uuid.UUID:
    """Record a report without changing a visit, attributing identity or accepting EVV."""
    if principal.role not in WRITERS:
        raise PermissionDeniedError("Offline recovery reporting is not permitted")

    # The office reference is a stable, agency-scoped retry key. Case and audit creation
    # share the idempotency transaction. Do not use device references as identity credentials.
    reference = payload["office_reference"].lower()
    normalized = {**payload, "office_reference": reference}
    outcome = await idempotency.claim(
        session,
        principal=principal,
        key=reference,
        endpoint="offline_recovery.report",
        payload=normalized,
    )
    if outcome.is_replay:
        assert outcome.replayed_body is not None
        return uuid.UUID(outcome.replayed_body["case_id"])

    if payload["visit_id"] is not None:
        visit = await session.get(ScheduledVisit, uuid.UUID(payload["visit_id"]))
        if visit is None or visit.agency_id != principal.agency_id:
            raise NotFoundError("Visit not found")

    # Protect the immutable report even if the ordinary idempotency cache is later retired.
    report_id = uuid.uuid5(
        uuid.NAMESPACE_URL, f"careos:offline-recovery:{principal.agency_id}:{reference}"
    )
    existing = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == ENTITY,
                AuditLog.entity_id == report_id,
                AuditLog.action == AuditAction.evv_recovery_reported.value,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        state = existing.after_state or {}
        if state.get("report") != normalized:
            raise ConflictError("Office reference already identifies a different recovery report")
        case_id = uuid.UUID(state["case_id"])
    else:
        case = ComplianceException(
            agency_id=principal.agency_id,
            rule_key=RULE,
            severity="critical",
            entity_type=ENTITY,
            entity_id=report_id,
            message="Staff reported offline evidence requiring assisted recovery.",
            details={"report_status": "unverified", "reason": payload["reason"]},
        )
        session.add(case)
        await session.flush()
        case_id = case.id
        await record_audit(
            session,
            principal=principal,
            agency_id=principal.agency_id,
            action=AuditAction.evv_recovery_reported,
            entity_type=ENTITY,
            entity_id=report_id,
            after_state={"report": normalized, "case_id": str(case_id)},
        )

    assert outcome.record is not None
    await idempotency.complete(
        session, outcome.record, status=201, body={"case_id": str(case_id)}
    )
    return case_id


async def read_case(
    session: AsyncSession, *, principal: Principal, case_id: uuid.UUID
) -> tuple[ComplianceException, AuditLog]:
    """Read the original report with a separate PHI-access audit event."""
    if principal.role not in WRITERS | {Role.auditor}:
        raise PermissionDeniedError("Offline recovery review is not permitted")
    case = await session.get(ComplianceException, case_id)
    if case is None or case.agency_id != principal.agency_id or case.rule_key != RULE:
        raise NotFoundError("Offline recovery case not found")
    entry = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == ENTITY,
                AuditLog.entity_id == case.entity_id,
                AuditLog.action == AuditAction.evv_recovery_reported.value,
            )
        )
    ).scalar_one_or_none()
    if entry is None:
        raise NotFoundError("Offline recovery report not found")
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_recovery_viewed,
        entity_type=ENTITY,
        entity_id=case.entity_id,
    )
    return case, entry
