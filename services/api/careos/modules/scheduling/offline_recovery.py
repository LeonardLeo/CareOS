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


async def historical_visit(
    session: AsyncSession, principal: Principal, case: ComplianceException, original: AuditLog
) -> str | None:
    initial = (original.after_state or {})["report"]["visit_id"]
    if initial is not None:
        return initial
    linked = case.details.get("associated_visit_id")
    if linked is None:
        return None
    entry = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == ENTITY,
                AuditLog.entity_id == case.entity_id,
                AuditLog.action == AuditAction.evv_recovery_association_decided.value,
                AuditLog.after_state["outcome"].as_string() == "confirmed",
            )
        )
    ).scalar_one_or_none()
    state = (entry.after_state or {}) if entry else {}
    if entry is None or state.get("visit_id") != linked:
        raise ConflictError("Recovery association integrity check failed")
    request_id = state.get("decision", {}).get("request_id")
    requested = (
        (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.agency_id == principal.agency_id,
                    AuditLog.entity_type == ENTITY,
                    AuditLog.entity_id == case.entity_id,
                    AuditLog.action == AuditAction.evv_recovery_association_requested.value,
                    AuditLog.id == uuid.UUID(request_id),
                )
            )
        ).scalar_one_or_none()
        if request_id
        else None
    )
    if (
        requested is None
        or requested.actor_user_id == entry.actor_user_id
        or (requested.after_state or {}).get("visit_id") != linked
    ):
        raise ConflictError("Recovery association provenance check failed")
    return str(linked)


async def association_safety_status(
    session: AsyncSession, principal: Principal, case: ComplianceException
) -> str | None:
    """Validate the current safety pointer against its immutable audit event."""
    status = case.details.get("association_safety_status")
    event_id = case.details.get("association_safety_event_id")
    if status is None and event_id is None:
        return None
    if status not in {"pending", "upheld", "withdrawn"} or not event_id:
        raise ConflictError("Association safety state is inconsistent")
    action = (
        AuditAction.evv_association_hold_requested
        if status == "pending"
        else AuditAction.evv_association_hold_decided
    )
    event = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == ENTITY,
                AuditLog.entity_id == case.entity_id,
                AuditLog.id == uuid.UUID(event_id),
                AuditLog.action == action.value,
            )
        )
    ).scalar_one_or_none()
    if event is None or (event.after_state or {}).get("status") != status:
        raise ConflictError("Association safety audit is inconsistent")
    return str(status)


async def effective_visit(
    session: AsyncSession, principal: Principal, case: ComplianceException, original: AuditLog
) -> str | None:
    status = await association_safety_status(session, principal, case)
    if status in {"pending", "withdrawn"}:
        return None
    return await historical_visit(session, principal, case, original)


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
        visit = (
            await session.execute(
                select(ScheduledVisit)
                .where(
                    ScheduledVisit.id == uuid.UUID(payload["visit_id"]),
                    ScheduledVisit.agency_id == principal.agency_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if visit is None:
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
    await idempotency.complete(session, outcome.record, status=201, body={"case_id": str(case_id)})
    return case_id


async def read_case(
    session: AsyncSession, *, principal: Principal, case_id: uuid.UUID
) -> tuple[ComplianceException, AuditLog]:
    """Read the original report with a separate PHI-access audit event."""
    if principal.role not in WRITERS | {Role.auditor}:
        raise PermissionDeniedError("Offline recovery review is not permitted")
    case = (
        await session.execute(
            select(ComplianceException)
            .where(
                ComplianceException.id == case_id,
                ComplianceException.agency_id == principal.agency_id,
                ComplianceException.rule_key == RULE,
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if case is None:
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


async def list_cases(
    session: AsyncSession,
    *,
    principal: Principal,
    status: str,
    reference: str | None,
    offset: int,
    limit: int,
) -> tuple[list[tuple[ComplianceException, AuditLog]], bool]:
    """Only minimal report metadata, not investigation notes or device identifiers."""
    if principal.role not in WRITERS | {Role.auditor}:
        raise PermissionDeniedError("Offline recovery review is not permitted")
    query = (
        select(ComplianceException, AuditLog)
        .join(
            AuditLog,
            (AuditLog.entity_id == ComplianceException.entity_id)
            & (AuditLog.agency_id == ComplianceException.agency_id),
        )
        .where(
            ComplianceException.agency_id == principal.agency_id,
            ComplianceException.rule_key == RULE,
            AuditLog.entity_type == ENTITY,
            AuditLog.action == AuditAction.evv_recovery_reported.value,
        )
    )
    if status == "open":
        query = query.where(ComplianceException.resolved_at.is_(None))
    elif status == "closed":
        query = query.where(ComplianceException.resolved_at.is_not(None))
    if reference:
        query = query.where(
            AuditLog.after_state["report"]["office_reference"].as_string() == reference.lower()
        )
    result = await session.execute(
        query.order_by(ComplianceException.created_at.desc(), ComplianceException.id.desc())
        .offset(offset)
        .limit(limit + 1)
    )
    rows = [(case, entry) for case, entry in result.all()]
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_recovery_listed,
        entity_type=ENTITY,
        after_state={
            "status_filter": status,
            "reference_filter": bool(reference),
            "offset": offset,
            "returned": min(len(rows), limit),
        },
    )
    return rows[:limit], len(rows) > limit


async def history(
    session: AsyncSession, *, principal: Principal, case: ComplianceException
) -> tuple[list[AuditLog], bool]:
    if principal.role not in WRITERS | {Role.auditor} or case.agency_id != principal.agency_id:
        raise PermissionDeniedError("Offline recovery review is not permitted")
    result = await session.execute(
        select(AuditLog)
        .where(
            AuditLog.agency_id == principal.agency_id,
            AuditLog.entity_type == ENTITY,
            AuditLog.entity_id == case.entity_id,
            AuditLog.action == AuditAction.evv_recovery_event_recorded.value,
        )
        .order_by(AuditLog.after_state["sequence"].as_integer().desc(), AuditLog.id.desc())
        .limit(201)
    )
    rows = list(result.scalars().all())
    return rows[:200], len(rows) > 200


async def append_event(
    session: AsyncSession, *, principal: Principal, case_id: uuid.UUID, payload: dict[str, Any]
) -> AuditLog:
    """Record an external custody assertion, never accept or store an evidence file."""
    if principal.role not in WRITERS:
        raise PermissionDeniedError("Offline recovery reporting is not permitted")
    case = (
        await session.execute(
            select(ComplianceException)
            .where(
                ComplianceException.id == case_id,
                ComplianceException.agency_id == principal.agency_id,
                ComplianceException.rule_key == RULE,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Offline recovery case not found")
    # Locking the case serializes retries, transfers and administrative closure.
    query = select(AuditLog).where(
        AuditLog.agency_id == principal.agency_id,
        AuditLog.entity_type == ENTITY,
        AuditLog.entity_id == case.entity_id,
        AuditLog.action == AuditAction.evv_recovery_event_recorded.value,
    )
    previous = (
        await session.execute(
            query.where(
                AuditLog.after_state["event"]["event_reference"].as_string()
                == payload["event_reference"]
            )
        )
    ).scalar_one_or_none()
    if previous is not None:
        if (
            previous.actor_user_id != principal.user_id
            or (previous.after_state or {}).get("event") != payload
        ):
            raise ConflictError("Event reference already used with different content")
        return previous
    if case.resolved_at is not None:
        raise ConflictError("Closed recovery reports cannot receive new events")

    if payload["kind"] in {"external_artifact_registered", "external_transfer_recorded"}:
        artifacts = (
            await session.execute(
                query.where(
                    AuditLog.after_state["event"]["artifact_reference"].as_string()
                    == payload["artifact_reference"],
                    AuditLog.after_state["event"]["kind"].as_string()
                    == "external_artifact_registered",
                )
            )
        ).scalar_one_or_none()
        if payload["kind"] == "external_artifact_registered" and artifacts is not None:
            raise ConflictError("Artifact reference is already registered in this report")
        if payload["kind"] == "external_transfer_recorded":
            if artifacts is None:
                raise ConflictError("Register the external artifact before recording transfer")
            registered = (artifacts.after_state or {}).get("event", {})
            if registered.get("sha256") != payload["sha256"]:
                raise ConflictError("Reported transfer digest differs from registered digest")
            latest = (
                await session.execute(
                    query.where(
                        AuditLog.after_state["event"]["artifact_reference"].as_string()
                        == payload["artifact_reference"]
                    )
                    .order_by(AuditLog.after_state["sequence"].as_integer().desc())
                    .limit(1)
                )
            ).scalar_one()
            last_custodian = (latest.after_state or {})["event"]["custodian_reference"]
            if last_custodian != payload["previous_custodian_reference"]:
                raise ConflictError("Reported previous custodian does not match the latest record")

    # Row lock serializes this sequence across concurrent writers; transaction-start
    # timestamps alone cannot reliably represent custody order.
    sequence = int(case.details.get("recovery_event_count", 0)) + 1
    case.details = {**case.details, "recovery_event_count": sequence}
    return await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_recovery_event_recorded,
        entity_type=ENTITY,
        entity_id=case.entity_id,
        after_state={"event": payload, "sequence": sequence},
    )
