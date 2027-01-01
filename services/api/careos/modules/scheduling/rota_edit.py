"""Reviewed edits of future visits, with a distinct caregiver replacement mode.

Moves preserve the cancelled original. Caregiver replacements retain visit
identity and timing, use the ordinary assignment gate, and require a new
confirmation. EVV and protected references are never edited.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.core.audit import AuditAction, record_audit
from careos.core.errors import (
    ComplianceGateError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from careos.core.idempotency import hash_request
from careos.core.security import Principal
from careos.modules.audit.models import AuditLog
from careos.modules.credentialing.models import Caregiver, Credential
from careos.modules.scheduling import assignment_epoch, rota_assignment, schedule_notices, service
from careos.modules.scheduling.availability import availability_for
from careos.modules.scheduling.models import CarePlan, EVVRecord, ScheduledVisit, VisitStatus
from careos.modules.scheduling.recurrence_time import plan_timezone, resolve_wall_time

ENTITY = "care_plan_rota_edit"


def _row(visit: ScheduledVisit) -> dict[str, Any]:
    return {
        "visit_id": str(visit.id),
        "start": visit.scheduled_start.isoformat(),
        "end": visit.scheduled_end.isoformat(),
        "status": visit.status.value,
        "updated_at": visit.updated_at.isoformat(),
        "caregiver_id": str(visit.caregiver_id) if visit.caregiver_id else None,
    }


def _blocked(visit: ScheduledVisit, evv: set[uuid.UUID], now: datetime) -> str | None:
    if visit.id in evv:
        return "recorded_evv"
    if visit.status != VisitStatus.open or visit.caregiver_id is not None:
        return "protected_status"
    if visit.scheduled_start <= now:
        return "past"
    if visit.authorization_id is not None or visit.client_local_uuid is not None:
        return "protected_reference"
    return None


def _replacement_blocked(visit: ScheduledVisit, evv: set[uuid.UUID], now: datetime) -> str | None:
    if visit.id in evv:
        return "recorded_evv"
    if visit.status not in {VisitStatus.assigned, VisitStatus.confirmed}:
        return "protected_status"
    if visit.caregiver_id is None:
        return "protected_status"
    if visit.scheduled_start <= now:
        return "past"
    if visit.authorization_id is not None or visit.client_local_uuid is not None:
        return "protected_reference"
    return None


async def _evv_ids(session: AsyncSession, ids: list[uuid.UUID]) -> set[uuid.UUID]:
    return set(
        (
            await session.execute(
                select(EVVRecord.scheduled_visit_id).where(EVVRecord.scheduled_visit_id.in_(ids))
            )
        ).scalars()
    )


async def _audit_read(session: AsyncSession, principal: Principal, plan_id: uuid.UUID) -> None:
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.rota_edit_viewed,
        entity_type=ENTITY,
        entity_id=plan_id,
    )


async def candidates(
    session: AsyncSession, principal: Principal, plan_id: uuid.UUID, start: date, end: date
) -> dict[str, Any]:
    rota_assignment._permit(principal, write=False)
    plan = await rota_assignment._plan(session, principal, plan_id, lock=False)
    if end < start or end == date.max or (end - start).days > 30:
        raise ValidationError("Select a window of at most 31 days")
    zone = plan_timezone(plan.visit_frequency_rule)
    first = resolve_wall_time(datetime.combine(start, datetime.min.time()), zone)
    last = resolve_wall_time(datetime.combine(end + timedelta(days=1), datetime.min.time()), zone)
    rows = list(
        (
            await session.execute(
                select(ScheduledVisit)
                .where(
                    ScheduledVisit.agency_id == principal.agency_id,
                    ScheduledVisit.care_plan_id == plan_id,
                    ScheduledVisit.scheduled_start >= first,
                    ScheduledVisit.scheduled_start < last,
                )
                .order_by(ScheduledVisit.scheduled_start, ScheduledVisit.id)
                .limit(201)
            )
        ).scalars()
    )
    if len(rows) > 200:
        raise ConflictError("Edit window exceeds 200 visits; choose a shorter window")
    evv = await _evv_ids(session, [row.id for row in rows])
    now = datetime.now(UTC)
    await _audit_read(session, principal, plan_id)
    return {
        "timezone": zone.key,
        "items": [
            {
                **_row(row),
                "blocked": _blocked(row, evv, now),
                "replacement_blocked": _replacement_blocked(row, evv, now),
            }
            for row in rows
        ],
    }


async def _snapshot(
    session: AsyncSession,
    principal: Principal,
    plan: CarePlan,
    payload: dict[str, Any],
    *,
    lock: bool,
) -> tuple[dict[str, Any], dict[uuid.UUID, ScheduledVisit]]:
    ids = [uuid.UUID(item["visit_id"]) for item in payload["edits"]]
    query = (
        select(ScheduledVisit)
        .where(
            ScheduledVisit.agency_id == principal.agency_id,
            ScheduledVisit.care_plan_id == plan.id,
            ScheduledVisit.id.in_(ids),
        )
        .order_by(ScheduledVisit.id)
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update()
    visits = {row.id: row for row in (await session.execute(query)).scalars()}
    if set(visits) != set(ids):
        raise NotFoundError("Selected visit not found in this care plan")
    evv = await _evv_ids(session, ids)
    now = datetime.now(UTC)
    if payload["edits"][0].get("replacement_caregiver_id"):
        return await _replacement_snapshot(
            session, principal, plan, payload, visits, evv, lock=lock
        )
    zone = plan_timezone(plan.visit_frequency_rule)
    items = []
    targets: list[tuple[uuid.UUID, datetime, datetime]] = []
    for edit in payload["edits"]:
        visit = visits[uuid.UUID(edit["visit_id"])]
        releasing = edit.get("expected_caregiver_id") is not None
        blocker = _replacement_blocked(visit, evv, now) if releasing else _blocked(visit, evv, now)
        if releasing and str(visit.caregiver_id) != edit["expected_caregiver_id"]:
            blocker = blocker or "assignment_changed"
        raw = edit["replacement_start"]
        try:
            start = datetime.fromisoformat(raw).astimezone(UTC) if raw else None
        except (ValueError, OverflowError) as exc:
            raise ValidationError("Replacement outside supported date range") from exc
        end = None
        if start is not None:
            if abs(start - visit.scheduled_start) > timedelta(days=31):
                raise ValidationError("Replacement must be within 31 days of the original")
            try:
                end = start + (visit.scheduled_end - visit.scheduled_start)
                local_day = start.astimezone(zone).date()
            except OverflowError as exc:
                raise ValidationError("Replacement outside supported date range") from exc
            if (
                start <= now
                or local_day < plan.effective_start
                or (plan.effective_end is not None and local_day > plan.effective_end)
            ):
                blocker = blocker or "outside_plan"
            if start == visit.scheduled_start:
                blocker = blocker or "same_start"
            if blocker is None and plan.visit_frequency_rule.get("rrule"):
                occurrences = service._materialize_occurrences(
                    plan.visit_frequency_rule,
                    service.GenerationWindow(local_day, local_day),
                    plan.effective_start,
                )
                if start in occurrences:
                    blocker = "recurrence_slot"
            targets.append((visit.id, start, end))
        items.append(
            {
                **_row(visit),
                "replacement_start": start.isoformat() if start else None,
                "replacement_end": end.isoformat() if end else None,
                "assignment_released": releasing,
                "assignment_epoch": (
                    await assignment_epoch.current_epoch(session, visit) if releasing else None
                ),
                "blocked": blocker,
            }
        )

    collisions: list[ScheduledVisit] = []
    if targets:
        collisions = list(
            (
                await session.execute(
                    select(ScheduledVisit)
                    .join(CarePlan, CarePlan.id == ScheduledVisit.care_plan_id)
                    .where(
                        ScheduledVisit.agency_id == principal.agency_id,
                        CarePlan.agency_id == principal.agency_id,
                        CarePlan.client_id == plan.client_id,
                        ScheduledVisit.scheduled_start < max(end for _, _, end in targets),
                        ScheduledVisit.scheduled_end > min(start for _, start, _ in targets),
                    )
                    .order_by(ScheduledVisit.id)
                    .limit(2001)
                    .execution_options(populate_existing=True)
                )
            ).scalars()
        )
        if len(collisions) > 2000:
            raise ConflictError("Replacement review exceeds the overlap limit")
    blocked_ids: set[uuid.UUID] = set()
    for visit_id, start, end in targets:
        for other in collisions:
            # Never reuse an existing occurrence start, even if cancelled. Preserve recurrence
            # identity; don't let a replacement make the original ambiguous on regeneration.
            exact = other.care_plan_id == plan.id and other.scheduled_start == start
            active = (
                other.id not in visits
                and other.status not in {VisitStatus.cancelled, VisitStatus.missed}
                and other.scheduled_start < end
                and other.scheduled_end > start
            )
            if exact or active:
                blocked_ids.add(visit_id)
        for other_id, other_start, other_end in targets:
            if other_id != visit_id and other_start < end and other_end > start:
                blocked_ids.add(visit_id)
    for item in items:
        if uuid.UUID(item["visit_id"]) in blocked_ids:
            item["blocked"] = item["blocked"] or "overlap"
    token = hash_request(
        {
            "plan_id": str(plan.id),
            "plan_updated_at": plan.updated_at.isoformat(),
            "timezone": zone.key,
            "request": payload,
            "items": items,
            "collisions": [_row(row) for row in collisions],
            "source_metadata": [
                {
                    "visit_id": str(row.id),
                    "tasks": row.required_tasks,
                    "service_type_code": row.service_type_code,
                    "state": row.service_state,
                    "payer": row.payer_type,
                }
                for row in visits.values()
            ],
        }
    )
    return {
        "snapshot_token": token,
        "timezone": zone.key,
        "items": items,
        "can_apply": all(item["blocked"] is None for item in items),
    }, visits


async def _replacement_snapshot(
    session: AsyncSession,
    principal: Principal,
    plan: CarePlan,
    payload: dict[str, Any],
    visits: dict[uuid.UUID, ScheduledVisit],
    evv: set[uuid.UUID],
    *,
    lock: bool,
) -> tuple[dict[str, Any], dict[uuid.UUID, ScheduledVisit]]:
    zone = plan_timezone(plan.visit_frequency_rule)
    ids = {uuid.UUID(item["replacement_caregiver_id"]) for item in payload["edits"]}
    query = (
        select(Caregiver)
        .where(Caregiver.agency_id == principal.agency_id, Caregiver.id.in_(ids))
        .order_by(Caregiver.id)
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update()
    caregivers = {row.id: row for row in (await session.execute(query)).scalars()}
    if set(caregivers) != ids:
        raise NotFoundError("Replacement caregiver not found")
    credentials = list(
        (
            await session.execute(
                select(Credential)
                .where(
                    Credential.agency_id == principal.agency_id,
                    Credential.caregiver_id.in_(ids),
                )
                .order_by(Credential.id)
                .limit(2001)
            )
        ).scalars()
    )
    if len(credentials) > 2000:
        raise ConflictError("Credential review exceeds supported bound")
    now = datetime.now(UTC)
    items: list[dict[str, Any]] = []
    proposed: dict[uuid.UUID, list[ScheduledVisit]] = {}
    for edit in payload["edits"]:
        visit = visits[uuid.UUID(edit["visit_id"])]
        target = caregivers[uuid.UUID(edit["replacement_caregiver_id"])]
        blocked = _replacement_blocked(visit, evv, now)
        if str(visit.caregiver_id) != edit["expected_caregiver_id"]:
            blocked = blocked or "assignment_changed"
        day = visit.scheduled_start.astimezone(zone).date()
        if day < plan.effective_start or (plan.effective_end and day > plan.effective_end):
            blocked = blocked or "outside_plan"
        if not blocked:
            availability = availability_for(target, visit)
            if availability != "confirmed":
                blocked = "unavailable" if availability == "unavailable" else "unknown_availability"
        if not blocked:
            try:
                await service.assert_assignable(session, caregiver=target, visit=visit)
            except ComplianceGateError:
                blocked = "compliance_blocked"
        if not blocked:
            # Conservative: do not assume another proposed replacement frees a booking.
            # This deliberately excludes swaps and cycles.
            conflict = await service.find_overlapping_visit(
                session, caregiver_id=target.id, visit=visit
            )
            if conflict is not None:
                blocked = "overlap"
            else:
                proposed.setdefault(target.id, []).append(visit)
        items.append(
            {
                **_row(visit),
                "replacement_start": None,
                "replacement_end": None,
                "replacement_caregiver_id": str(target.id),
                "assignment_epoch": await assignment_epoch.current_epoch(session, visit),
                "blocked": blocked,
            }
        )
    competing: set[uuid.UUID] = set()
    for group in proposed.values():
        ordered = sorted(group, key=lambda row: (row.scheduled_start, row.id))
        for i, left in enumerate(ordered):
            for right in ordered[i + 1 :]:
                if right.scheduled_start >= left.scheduled_end:
                    break
                competing.update((left.id, right.id))
    for item in items:
        if uuid.UUID(item["visit_id"]) in competing:
            item["blocked"] = "batch_overlap"
    token = hash_request(
        {
            "plan": str(plan.id),
            "revision": plan.updated_at.isoformat(),
            "timezone": zone.key,
            "request": payload,
            "items": items,
            "caregivers": [
                {
                    "id": str(row.id),
                    "revision": row.updated_at.isoformat(),
                    "availability": row.availability_windows,
                }
                for row in caregivers.values()
            ],
            "credentials": [
                {
                    "id": str(row.id),
                    "caregiver_id": str(row.caregiver_id),
                    "type": row.credential_type,
                    "verification": row.verification_status.value,
                    "issue": row.issue_date,
                    "expiry": row.expiration_date,
                }
                for row in credentials
            ],
        }
    )
    return {
        "snapshot_token": token,
        "timezone": zone.key,
        "items": items,
        "can_apply": all(item["blocked"] is None for item in items),
    }, visits


async def preview(
    session: AsyncSession, principal: Principal, plan_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    rota_assignment._permit(principal, write=False)
    plan = await rota_assignment._plan(session, principal, plan_id, lock=False)
    view, _ = await _snapshot(session, principal, plan, payload, lock=False)
    await _audit_read(session, principal, plan_id)
    return view


async def receipt(
    session: AsyncSession, principal: Principal, plan_id: uuid.UUID, batch_id: uuid.UUID
) -> dict[str, Any]:
    rota_assignment._permit(principal, write=False)
    await rota_assignment._plan(session, principal, plan_id, lock=False)
    entry = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == ENTITY,
                AuditLog.entity_id == plan_id,
                AuditLog.action == AuditAction.rota_edit_applied.value,
                AuditLog.id == batch_id,
            )
        )
    ).scalar_one_or_none()
    if entry is None:
        raise NotFoundError("Rota edit receipt not found")
    await _audit_read(session, principal, plan_id)
    return {"batch_id": str(entry.id), **(entry.after_state or {})}


async def apply(
    session: AsyncSession, principal: Principal, plan_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    rota_assignment._permit(principal, write=True)
    plan = await rota_assignment._plan(session, principal, plan_id, lock=True)
    previous = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == ENTITY,
                AuditLog.entity_id == plan_id,
                AuditLog.action == AuditAction.rota_edit_applied.value,
                AuditLog.after_state["request"]["request_reference"].as_string()
                == payload["request_reference"],
            )
        )
    ).scalar_one_or_none()
    if previous is not None:
        state = previous.after_state or {}
        recorded = state.get("request") or {}

        # Older cancellation receipts predate the optional replacement fields.
        def without_nulls(request: dict[str, Any]) -> dict[str, Any]:
            return {
                **{key: value for key, value in request.items() if value is not None},
                "edits": [
                    {key: value for key, value in item.items() if value is not None}
                    for item in request.get("edits", [])
                ],
            }

        same_request = without_nulls(recorded) == without_nulls(payload)
        if previous.actor_user_id != principal.user_id or not same_request:
            raise ConflictError("Rota edit request reference already used")
        return {"batch_id": str(previous.id), **state}
    await rota_assignment._lock_client(session, principal, plan)
    request = {"edits": payload["edits"], "rationale": payload["rationale"]}
    view, visits = await _snapshot(session, principal, plan, request, lock=True)
    if view["snapshot_token"] != payload["snapshot_token"] or not view["can_apply"]:
        raise ConflictError("Rota edit changed or is blocked; review the current schedule")
    replacements = []
    for item in view["items"]:
        visit = visits[uuid.UUID(item["visit_id"])]
        if visit.scheduled_start <= datetime.now(UTC):
            raise ConflictError("A selected visit has started; review again")
        if item.get("replacement_caregiver_id"):
            target = await session.get(Caregiver, uuid.UUID(item["replacement_caregiver_id"]))
            if target is None:
                raise NotFoundError("Replacement caregiver not found")
            await service.assign_caregiver(
                session,
                principal=principal,
                visit=visit,
                caregiver=target,
                expected_caregiver_id=uuid.UUID(item["caregiver_id"]),
                replacement_reason=payload["rationale"],
            )
            replacements.append(
                {
                    "visit_id": str(visit.id),
                    "replacement_visit_id": None,
                    "replacement_caregiver_id": str(target.id),
                }
            )
            continue
        prior_status = visit.status.value
        released_id = str(visit.caregiver_id) if item.get("assignment_released") else None
        if released_id:
            # Clearing the assignment prevents stale offline actions against the
            # cancelled identity. The old caregiver remains in the immutable receipt.
            visit.caregiver_id = None
        visit.status = VisitStatus.cancelled
        replacement_id = None
        if item["replacement_start"]:
            start = datetime.fromisoformat(item["replacement_start"])
            if start <= datetime.now(UTC):
                raise ConflictError("A replacement time has passed; review again")
            replacement = ScheduledVisit(
                agency_id=principal.agency_id,
                care_plan_id=plan_id,
                scheduled_start=start,
                scheduled_end=start + (visit.scheduled_end - visit.scheduled_start),
                status=VisitStatus.open,
                service_type_code=visit.service_type_code,
                service_state=visit.service_state,
                payer_type=visit.payer_type,
                required_tasks=visit.required_tasks,
            )
            session.add(replacement)
            await session.flush()
            replacement_id = str(replacement.id)
        cancellation_audit = await record_audit(
            session,
            principal=principal,
            agency_id=principal.agency_id,
            action=AuditAction.visit_cancelled,
            entity_type="scheduled_visit",
            entity_id=visit.id,
            before_state={
                "status": prior_status,
                "caregiver_id": released_id,
                "scheduled_start": visit.scheduled_start.isoformat(),
                "scheduled_end": visit.scheduled_end.isoformat(),
            },
            after_state={
                "status": "cancelled",
                "replacement_visit_id": replacement_id,
                "caregiver_id": None,
                "rationale": payload["rationale"],
            },
        )
        if released_id:
            await schedule_notices.issue(
                session,
                principal=principal,
                caregiver_id=uuid.UUID(released_id),
                visit_id=visit.id,
                start=visit.scheduled_start,
                end=visit.scheduled_end,
                kind="assignment_released",
                source_audit_id=cancellation_audit.id,
            )
        replacements.append(
            {
                "visit_id": str(visit.id),
                "replacement_visit_id": replacement_id,
                "released_caregiver_id": released_id,
            }
        )
    last = (
        await session.execute(
            select(AuditLog)
            .where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == ENTITY,
                AuditLog.entity_id == plan_id,
                AuditLog.action == AuditAction.rota_edit_applied.value,
            )
            .order_by(AuditLog.after_state["sequence"].as_integer().desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    sequence = (last.after_state or {}).get("sequence", 0) + 1 if last else 1
    state = {
        "request": payload,
        "snapshot": view,
        "changes": replacements,
        "sequence": sequence,
        "actor_user_id": str(principal.user_id),
    }
    entry = await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.rota_edit_applied,
        entity_type=ENTITY,
        entity_id=plan_id,
        after_state=state,
    )
    return {"batch_id": str(entry.id), **state}


async def history(
    session: AsyncSession,
    principal: Principal,
    plan_id: uuid.UUID,
    before_sequence: int | None,
    limit: int,
) -> dict[str, Any]:
    rota_assignment._permit(principal, write=False)
    await rota_assignment._plan(session, principal, plan_id, lock=False)
    query = select(AuditLog).where(
        AuditLog.agency_id == principal.agency_id,
        AuditLog.entity_type == ENTITY,
        AuditLog.entity_id == plan_id,
        AuditLog.action == AuditAction.rota_edit_applied.value,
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
    items = [
        {
            "batch_id": str(entry.id),
            "sequence": (entry.after_state or {})["sequence"],
            "recorded_at": entry.occurred_at,
            "count": len((entry.after_state or {})["changes"]),
        }
        for entry in entries[:limit]
    ]
    await _audit_read(session, principal, plan_id)
    return {
        "items": items,
        "next_before_sequence": items[-1]["sequence"] if len(entries) > limit else None,
    }
