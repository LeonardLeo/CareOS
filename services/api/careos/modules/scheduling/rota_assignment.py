"""Versioned weekly planning preferences, explicit review and safe batch assignment.

Templates are immutable plan-scoped configuration events, not automatic jobs. No
existing assignment is replaced; an eligible batch uses the ordinary assignment gate.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.core.audit import AuditAction, record_audit
from careos.core.errors import (
    ComplianceGateError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from careos.core.idempotency import hash_request
from careos.core.security import Principal
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.credentialing.models import Caregiver, Credential
from careos.modules.scheduling import service
from careos.modules.scheduling.availability import availability_for
from careos.modules.scheduling.models import (
    CarePlan,
    Client,
    EVVRecord,
    ScheduledVisit,
    VisitStatus,
)
from careos.modules.scheduling.recurrence_time import plan_timezone, resolve_wall_time

ENTITY = "care_plan_rota"
MAX_VISITS = 100
WRITERS = frozenset({Role.owner_admin, Role.scheduler})
READERS = WRITERS | {Role.clinical_supervisor, Role.auditor}


def _permit(principal: Principal, *, write: bool) -> None:
    if principal.role not in (WRITERS if write else READERS):
        raise PermissionDeniedError("Rota planning operation is not permitted")


async def _plan(
    session: AsyncSession, principal: Principal, plan_id: uuid.UUID, *, lock: bool
) -> CarePlan:
    query = select(CarePlan).where(
        CarePlan.id == plan_id, CarePlan.agency_id == principal.agency_id
    )
    if lock:
        query = query.with_for_update()
    plan = (
        await session.execute(query.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if plan is None:
        raise NotFoundError("Care plan not found")
    return plan


async def _lock_client(session: AsyncSession, principal: Principal, plan: CarePlan) -> None:
    client = (
        await session.execute(
            select(Client.id)
            .where(Client.id == plan.client_id, Client.agency_id == principal.agency_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if client is None:
        raise NotFoundError("Care plan client not found")


async def _client_conflicts(
    session: AsyncSession, principal: Principal, plan: CarePlan, visits: list[ScheduledVisit]
) -> list[ScheduledVisit]:
    if not visits:
        return []
    rows = list(
        (
            await session.execute(
                select(ScheduledVisit)
                .join(CarePlan, CarePlan.id == ScheduledVisit.care_plan_id)
                .where(
                    ScheduledVisit.agency_id == principal.agency_id,
                    CarePlan.agency_id == principal.agency_id,
                    CarePlan.client_id == plan.client_id,
                    CarePlan.id != plan.id,
                    ScheduledVisit.status.notin_([VisitStatus.cancelled, VisitStatus.missed]),
                    ScheduledVisit.scheduled_start < max(v.scheduled_end for v in visits),
                    ScheduledVisit.scheduled_end > min(v.scheduled_start for v in visits),
                )
                .order_by(ScheduledVisit.scheduled_start, ScheduledVisit.id)
                .limit(1001)
            )
        ).scalars()
    )
    if len(rows) > 1000:
        raise ConflictError("Cross-plan visit review exceeds supported bound")
    return rows


def _events(principal: Principal, plan_id: uuid.UUID, action: AuditAction) -> Select[AuditLog]:
    return select(AuditLog).where(
        AuditLog.agency_id == principal.agency_id,
        AuditLog.entity_type == ENTITY,
        AuditLog.entity_id == plan_id,
        AuditLog.action == action.value,
    )


async def _latest(
    session: AsyncSession, principal: Principal, plan_id: uuid.UUID
) -> AuditLog | None:
    return (
        await session.execute(
            _events(principal, plan_id, AuditAction.rota_template_saved)
            .order_by(AuditLog.after_state["version"].as_integer().desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def _template(entry: AuditLog) -> dict[str, Any]:
    state = entry.after_state or {}
    return {
        "version": state["version"],
        "template_id": entry.id,
        "template": state["template"],
        "recorded_at": entry.occurred_at,
        "recorded_by_user_id": entry.actor_user_id,
    }


async def _read_audit(
    session: AsyncSession, principal: Principal, plan_id: uuid.UUID, action: AuditAction
) -> None:
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=action,
        entity_type=ENTITY,
        entity_id=plan_id,
    )


async def read_template(
    session: AsyncSession, principal: Principal, plan_id: uuid.UUID
) -> dict[str, Any] | None:
    _permit(principal, write=False)
    await _plan(session, principal, plan_id, lock=False)
    entry = await _latest(session, principal, plan_id)
    await _read_audit(session, principal, plan_id, AuditAction.rota_template_viewed)
    return _template(entry) if entry else None


async def template_history(
    session: AsyncSession,
    principal: Principal,
    plan_id: uuid.UUID,
    before_version: int | None,
    limit: int,
) -> dict[str, Any]:
    _permit(principal, write=False)
    await _plan(session, principal, plan_id, lock=False)
    query = _events(principal, plan_id, AuditAction.rota_template_saved)
    if before_version is not None:
        query = query.where(AuditLog.after_state["version"].as_integer() < before_version)
    entries = list(
        (
            await session.execute(
                query.order_by(AuditLog.after_state["version"].as_integer().desc()).limit(limit + 1)
            )
        ).scalars()
    )
    items = [_template(entry) for entry in entries[:limit]]
    await _read_audit(session, principal, plan_id, AuditAction.rota_template_viewed)
    return {
        "items": items,
        "next_before_version": items[-1]["version"] if len(entries) > limit else None,
    }


async def _replay(
    session: AsyncSession,
    principal: Principal,
    plan_id: uuid.UUID,
    action: AuditAction,
    payload: dict[str, Any],
    key: str,
) -> AuditLog | None:
    entry = (
        await session.execute(
            _events(principal, plan_id, action).where(
                AuditLog.after_state[key]["request_reference"].as_string()
                == payload["request_reference"]
            )
        )
    ).scalar_one_or_none()
    if entry is not None and (
        entry.actor_user_id != principal.user_id or (entry.after_state or {}).get(key) != payload
    ):
        raise ConflictError("Rota request reference already used")
    return entry


async def save_template(
    session: AsyncSession, principal: Principal, plan_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    _permit(principal, write=True)
    plan = await _plan(session, principal, plan_id, lock=True)
    replay = await _replay(
        session, principal, plan_id, AuditAction.rota_template_saved, payload, "template"
    )
    if replay:
        return _template(replay)
    current = await _latest(session, principal, plan_id)
    version = (current.after_state or {})["version"] if current else 0
    if payload["expected_version"] != version:
        raise ConflictError("Rota template changed; refresh before saving")
    start = date.fromisoformat(payload["effective_start"])
    end = date.fromisoformat(payload["effective_end"])
    if start < plan.effective_start or (plan.effective_end and end > plan.effective_end):
        raise ValidationError("Template dates must fall within the care plan")
    ids = {uuid.UUID(rule["caregiver_id"]) for rule in payload["rules"]}
    if ids:
        found = set(
            (
                await session.execute(
                    select(Caregiver.id).where(
                        Caregiver.agency_id == principal.agency_id, Caregiver.id.in_(ids)
                    )
                )
            ).scalars()
        )
        if found != ids:
            raise NotFoundError("Preferred caregiver not found")
    entry = await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.rota_template_saved,
        entity_type=ENTITY,
        entity_id=plan_id,
        after_state={"version": version + 1, "template": payload},
    )
    return _template(entry)


async def _snapshot(
    session: AsyncSession,
    principal: Principal,
    plan: CarePlan,
    start: date,
    end: date,
    *,
    lock: bool,
) -> tuple[dict[str, Any], dict[uuid.UUID, ScheduledVisit], dict[uuid.UUID, Caregiver]]:
    if end == date.max or end < start or (end - start).days > 30:
        raise ValidationError("Assignment review requires a window of at most 31 days")
    entry = await _latest(session, principal, plan.id)
    if entry is None:
        raise ConflictError("Save a rota template before reviewing assignments")
    state = entry.after_state or {}
    template = state["template"]
    rules = {rule["weekday"]: uuid.UUID(rule["caregiver_id"]) for rule in template["rules"]}
    zone = plan_timezone(plan.visit_frequency_rule)
    first = resolve_wall_time(datetime.combine(start, datetime.min.time()), zone)
    last = resolve_wall_time(datetime.combine(end + timedelta(days=1), datetime.min.time()), zone)
    query = (
        select(ScheduledVisit)
        .where(
            ScheduledVisit.agency_id == principal.agency_id,
            ScheduledVisit.care_plan_id == plan.id,
            ScheduledVisit.scheduled_start >= first,
            ScheduledVisit.scheduled_start < last,
        )
        .order_by(ScheduledVisit.id)
        .limit(MAX_VISITS + 1)
    )
    if lock:
        query = query.with_for_update()
    visits = list(
        (await session.execute(query.execution_options(populate_existing=True))).scalars()
    )
    if len(visits) > MAX_VISITS:
        raise ConflictError("Assignment review exceeds 100 visits; choose a shorter window")
    client_conflicts = await _client_conflicts(session, principal, plan, visits)
    # All visit locks precede caregiver locks; match the ordinary visit->caregiver order.
    caregivers_query = (
        select(Caregiver)
        .where(
            Caregiver.agency_id == principal.agency_id,
            Caregiver.id.in_(set(rules.values())),
        )
        .order_by(Caregiver.id)
    )
    if lock:
        caregivers_query = caregivers_query.with_for_update()
    caregivers = {
        c.id: c
        for c in (
            await session.execute(caregivers_query.execution_options(populate_existing=True))
        ).scalars()
    }
    credentials = list(
        (
            await session.execute(
                select(Credential)
                .where(
                    Credential.agency_id == principal.agency_id,
                    Credential.caregiver_id.in_(caregivers.keys()),
                )
                .order_by(Credential.id)
                .limit(2001)
            )
        ).scalars()
    )
    if len(credentials) > 2000:
        raise ConflictError("Credential review exceeds supported bound")
    evv_ids = set(
        (
            await session.execute(
                select(EVVRecord.scheduled_visit_id).where(
                    EVVRecord.agency_id == principal.agency_id,
                    EVVRecord.scheduled_visit_id.in_([v.id for v in visits]),
                )
            )
        ).scalars()
    )
    now = datetime.now(UTC)
    items: list[dict[str, Any]] = []
    candidates: dict[uuid.UUID, list[ScheduledVisit]] = {}
    for visit in sorted(visits, key=lambda v: (v.scheduled_start, v.id)):
        day = visit.scheduled_start.astimezone(zone).date()
        caregiver_id = rules.get(day.weekday())
        row: dict[str, Any] = {
            "visit_id": str(visit.id),
            "start": visit.scheduled_start.isoformat(),
            "end": visit.scheduled_end.isoformat(),
            "caregiver_id": str(caregiver_id) if caregiver_id else None,
            "actual_caregiver_id": str(visit.caregiver_id) if visit.caregiver_id else None,
            "state": "eligible",
            "reason": None,
            "conflicting_visit_id": None,
        }
        if visit.status != VisitStatus.open or visit.caregiver_id is not None:
            row["state"] = "preserved"
        elif visit.id in evv_ids:
            row["state"] = "recorded_evv"
        elif visit.scheduled_start <= now:
            row["state"] = "past"
        elif (
            not (
                date.fromisoformat(template["effective_start"])
                <= day
                <= date.fromisoformat(template["effective_end"])
            )
            or day < plan.effective_start
            or (plan.effective_end and day > plan.effective_end)
        ):
            row["state"] = "outside_template"
        elif caregiver_id is None:
            row["state"] = "no_rule"
        elif caregiver_id not in caregivers:
            row["state"] = "missing_caregiver"
        else:
            caregiver = caregivers[caregiver_id]
            availability = availability_for(caregiver, visit)
            if availability != "confirmed":
                row["state"] = (
                    "unavailable" if availability == "unavailable" else "unknown_availability"
                )
            else:
                try:
                    await service.assert_assignable(session, caregiver=caregiver, visit=visit)
                except ComplianceGateError as exc:
                    row["state"] = "compliance_blocked"
                    row["reason"] = exc.message
                if row["state"] == "eligible":
                    conflict = await service.find_overlapping_visit(
                        session, caregiver_id=caregiver_id, visit=visit
                    )
                    if conflict:
                        row["state"] = "overlapping_visit"
                        row["conflicting_visit_id"] = str(conflict)
                    else:
                        overlapping_client = next(
                            (
                                other.id
                                for other in client_conflicts
                                if other.scheduled_start < visit.scheduled_end
                                and other.scheduled_end > visit.scheduled_start
                            ),
                            None,
                        )
                        if overlapping_client:
                            row["state"] = "client_overlap"
                            row["conflicting_visit_id"] = str(overlapping_client)
                        else:
                            candidates.setdefault(caregiver_id, []).append(visit)
        items.append(row)
    # Mark all internally competing candidates rather than selecting an arbitrary winner.
    conflicts: set[uuid.UUID] = set()
    for group in candidates.values():
        for index, left in enumerate(group):
            for right in group[index + 1 :]:
                if right.scheduled_start >= left.scheduled_end:
                    break
                conflicts.update((left.id, right.id))
    for row in items:
        if uuid.UUID(row["visit_id"]) in conflicts:
            row["state"] = "batch_overlap"
    counts: dict[str, int] = {}
    for row in items:
        counts[row["state"]] = counts.get(row["state"], 0) + 1
    token = hash_request(
        {
            "plan_id": str(plan.id),
            "plan_updated_at": plan.updated_at.isoformat(),
            "template_id": str(entry.id),
            "window": [start.isoformat(), end.isoformat()],
            "timezone": zone.key,
            "items": items,
            "visits": [
                {
                    "id": str(v.id),
                    "updated_at": v.updated_at.isoformat(),
                    "status": v.status.value,
                    "caregiver_id": str(v.caregiver_id) if v.caregiver_id else None,
                    "tasks": v.required_tasks,
                    "payer": v.payer_type,
                }
                for v in visits
            ],
            "caregivers": [
                {"id": str(c.id), "updated_at": c.updated_at.isoformat()}
                for c in caregivers.values()
            ],
            "client_conflicts": [
                {
                    "id": str(v.id),
                    "start": v.scheduled_start.isoformat(),
                    "end": v.scheduled_end.isoformat(),
                    "status": v.status.value,
                    "updated_at": v.updated_at.isoformat(),
                }
                for v in client_conflicts
            ],
            "credentials": [
                {
                    "id": str(c.id),
                    "caregiver_id": str(c.caregiver_id),
                    "type": c.credential_type,
                    "verification": c.verification_status.value,
                    "issue_date": c.issue_date.isoformat() if c.issue_date else None,
                    "expiry": c.expiration_date.isoformat() if c.expiration_date else None,
                }
                for c in credentials
            ],
        }
    )
    view = {
        "care_plan_id": str(plan.id),
        "template_version": state["version"],
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "snapshot_token": token,
        "items": items,
        "counts": counts,
        "timezone": zone.key,
    }
    return view, {visit.id: visit for visit in visits}, caregivers


async def preview(
    session: AsyncSession, principal: Principal, plan_id: uuid.UUID, start: date, end: date
) -> dict[str, Any]:
    _permit(principal, write=False)
    plan = await _plan(session, principal, plan_id, lock=False)
    view, _, _ = await _snapshot(session, principal, plan, start, end, lock=False)
    await _read_audit(session, principal, plan_id, AuditAction.rota_assignment_previewed)
    return view


def _receipt(entry: AuditLog) -> dict[str, Any]:
    state = entry.after_state or {}
    return {
        "batch_id": entry.id,
        "template_version": state["template_version"],
        "assigned_visit_ids": state["assigned_visit_ids"],
        "skipped_count": state["skipped_count"],
    }


def _batch_summary(entry: AuditLog) -> dict[str, Any]:
    state = entry.after_state or {}
    return {
        **_receipt(entry),
        "sequence": state["sequence"],
        "recorded_at": entry.occurred_at,
        "recorded_by_user_id": entry.actor_user_id,
    }


async def batch_history(
    session: AsyncSession,
    principal: Principal,
    plan_id: uuid.UUID,
    before_sequence: int | None,
    limit: int,
) -> dict[str, Any]:
    _permit(principal, write=False)
    await _plan(session, principal, plan_id, lock=False)
    query = _events(principal, plan_id, AuditAction.rota_assignment_applied)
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
    items = [_batch_summary(entry) for entry in entries[:limit]]
    await _read_audit(session, principal, plan_id, AuditAction.rota_assignment_history_viewed)
    return {
        "items": items,
        "next_before_sequence": items[-1]["sequence"] if len(entries) > limit else None,
    }


async def batch_detail(
    session: AsyncSession, principal: Principal, plan_id: uuid.UUID, batch_id: uuid.UUID
) -> dict[str, Any]:
    _permit(principal, write=False)
    await _plan(session, principal, plan_id, lock=False)
    entry = (
        await session.execute(
            _events(principal, plan_id, AuditAction.rota_assignment_applied).where(
                AuditLog.id == batch_id
            )
        )
    ).scalar_one_or_none()
    if entry is None:
        raise NotFoundError("Rota assignment batch not found")
    state = entry.after_state or {}
    await _read_audit(session, principal, plan_id, AuditAction.rota_assignment_history_viewed)
    return {**_batch_summary(entry), "snapshot": state["snapshot"], "request": state["request"]}


async def apply(
    session: AsyncSession, principal: Principal, plan_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    _permit(principal, write=True)
    plan = await _plan(session, principal, plan_id, lock=True)
    replay = await _replay(
        session, principal, plan_id, AuditAction.rota_assignment_applied, payload, "request"
    )
    if replay:
        return _receipt(replay)
    # Serialize with generation on other plans belonging to this client.
    await _lock_client(session, principal, plan)
    view, visits, caregivers = await _snapshot(
        session,
        principal,
        plan,
        date.fromisoformat(payload["window_start"]),
        date.fromisoformat(payload["window_end"]),
        lock=True,
    )
    if payload["snapshot_token"] != view["snapshot_token"]:
        raise ConflictError("Rota assignment preview changed; review current eligibility")
    assigned = []
    for item in view["items"]:
        if item["state"] != "eligible":
            continue
        visit = visits[uuid.UUID(item["visit_id"])]
        if visit.scheduled_start <= datetime.now(UTC):
            raise ConflictError("A reviewed visit has started; refresh the preview")
        await service.assign_caregiver(
            session,
            principal=principal,
            visit=visit,
            caregiver=caregivers[uuid.UUID(item["caregiver_id"])],
            expected_unassigned=True,
        )
        assigned.append(str(visit.id))
    if not assigned:
        raise ConflictError("No eligible unfilled visits to assign")
    last = (
        await session.execute(
            _events(principal, plan_id, AuditAction.rota_assignment_applied)
            .order_by(AuditLog.after_state["sequence"].as_integer().desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    sequence = (last.after_state or {}).get("sequence", 0) + 1 if last else 1
    entry = await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.rota_assignment_applied,
        entity_type=ENTITY,
        entity_id=plan_id,
        after_state={
            "request": payload,
            "sequence": sequence,
            "template_version": view["template_version"],
            "assigned_visit_ids": assigned,
            "skipped_count": len(view["items"]) - len(assigned),
            "snapshot": view,
        },
    )
    return _receipt(entry)
