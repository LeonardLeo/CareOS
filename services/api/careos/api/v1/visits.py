"""Visits, assignment, and EVV clock-in/out (`05_API_Specification.md` Section 4).

The clock-in and clock-out endpoints are the highest-stakes surface in Phase 1. Three
properties they must keep:

* They require an `Idempotency-Key`, because the mobile app replays queued actions after
  working offline and a duplicate EVV transmission is a compliance problem.
* They are exempt from ordinary rate limiting (Section 9) — never throttle a legally
  time-sensitive action.
* They do not block on compliance problems. Findings are returned alongside a successful
  clock-out so the caregiver is never stuck in a client's home arguing with the app.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.api import schemas
from careos.api.deps import db_session
from careos.core import idempotency
from careos.core.audit import AuditAction, record_audit
from careos.core.crypto import decrypt_field
from careos.core.errors import (
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from careos.core.rbac import requires
from careos.core.security import Principal
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.compliance_rules import engine as rules_engine
from careos.modules.credentialing.models import Caregiver
from careos.modules.scheduling import (
    assignment_epoch,
    association_safety,
    correction_impact,
    correction_review,
    evidence_vault,
    exceptions_service,
    matching,
    offline_recovery,
    offline_review,
    reconciliation,
    recovery_association,
    recovery_integrity,
    risk,
    schedule_notices,
)
from careos.modules.scheduling import service as scheduling_service
from careos.modules.scheduling.models import (
    CaptureMethod,
    CarePlan,
    Client,
    EVVRecord,
    ScheduledVisit,
    TransmissionStatus,
    VisitStatus,
)


async def _maybe_raise_volume_anomaly(
    request: Request,
    session: AsyncSession,
    *,
    principal: Principal,
    visit: ScheduledVisit,
) -> None:
    """Open an exception when middleware flagged this clock action as anomalous volume.

    Lives next to the EVV write so it shares the request's transaction: a failed commit rolls
    the exception back with the clock-in, and a successful one surfaces both together. The
    visit's assigned caregiver is the entity — that is who a scheduler needs to investigate —
    even when the volume counter was keyed on the agency (an admin token with no caregiver_id).
    """
    if not getattr(request.state, "evv_volume_anomalous", False):
        return
    if visit.caregiver_id is None:
        return
    await scheduling_service.raise_evv_volume_anomaly(
        session,
        principal=principal,
        caregiver_id=visit.caregiver_id,
        agency_id=visit.agency_id,
        visit_id=visit.id,
    )


router = APIRouter(tags=["visits"])

#: Days of lookahead when `/my-visits` is called with no window. Wide enough that a caregiver
#: who opens the app on the train home has tomorrow cached, narrow enough that the response
#: stays a schedule rather than an employment history.
DEFAULT_MY_VISITS_LOOKAHEAD_DAYS = 6

#: Hard ceiling on an explicitly requested `/my-visits` window. The response is unpaginated
#: and carries client names and addresses, so the bound is what keeps its size predictable.
MAX_MY_VISITS_WINDOW_DAYS = 31


async def _load_visit(
    session: AsyncSession, visit_id: uuid.UUID, principal: Principal
) -> ScheduledVisit:
    visit = await session.get(ScheduledVisit, visit_id)
    if visit is None:
        raise NotFoundError("Visit not found")
    # Minimum-necessary access (HIPAA; `08_Security_Architecture.md` Section 1): a caregiver
    # may only reach visits assigned to them, not the agency's whole schedule.
    if principal.role is Role.caregiver and (
        principal.caregiver_id is None or visit.caregiver_id != principal.caregiver_id
    ):
        raise PermissionDeniedError("You can only access visits assigned to you")
    return visit


def _evv_status_out(record: EVVRecord) -> schemas.EVVStatusOut:
    return schemas.EVVStatusOut(
        id=record.id,
        scheduled_visit_id=record.scheduled_visit_id,
        clock_in_time=record.clock_in_time,
        clock_out_time=record.clock_out_time,
        capture_method=record.capture_method.value,
        transmission_status=record.transmission_status.value,
        transmission_attempts=record.transmission_attempts,
        aggregator_key=record.aggregator_key,
        is_compliant=record.transmission_status is TransmissionStatus.acknowledged,
    )


@router.get("/visits", response_model=schemas.VisitPage)
async def list_visits(
    principal: Principal = Depends(
        requires(
            Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.caregiver, Role.auditor
        )
    ),
    session: AsyncSession = Depends(db_session),
    status_filter: VisitStatus | None = Query(default=None, alias="status"),
    caregiver_id: uuid.UUID | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    overlap_window: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> schemas.VisitPage:
    filters = []
    if status_filter is not None:
        filters.append(ScheduledVisit.status == status_filter)
    if caregiver_id is not None:
        filters.append(ScheduledVisit.caregiver_id == caregiver_id)
    if date_from is not None:
        if overlap_window:
            lower = datetime.combine(date_from, datetime.min.time(), tzinfo=UTC)
            filters.append(ScheduledVisit.scheduled_end > lower)
        else:
            filters.append(
                func.date(func.timezone("UTC", ScheduledVisit.scheduled_start)) >= date_from
            )
    if date_to is not None:
        filters.append(func.date(func.timezone("UTC", ScheduledVisit.scheduled_start)) <= date_to)

    # A caregiver's list is narrowed to their own visits regardless of the query they sent.
    if principal.role is Role.caregiver:
        if principal.caregiver_id is None:
            raise PermissionDeniedError("Caregiver account is not linked to a caregiver record")
        filters.append(ScheduledVisit.caregiver_id == principal.caregiver_id)

    total = (
        await session.execute(select(func.count()).select_from(ScheduledVisit).where(*filters))
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(ScheduledVisit)
                .where(*filters)
                .order_by(ScheduledVisit.scheduled_start, ScheduledVisit.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )

    return schemas.VisitPage(
        items=[schemas.VisitOut.model_validate(v) for v in rows],
        page=schemas.Page(page=page, page_size=page_size, total=total),
    )


@router.get("/my-schedule-changes", response_model=schemas.ScheduleChangePage)
async def my_schedule_changes(
    principal: Principal = Depends(requires(Role.caregiver)),
    session: AsyncSession = Depends(db_session),
) -> schemas.ScheduleChangePage:
    result = await schedule_notices.list_unread(session, principal)
    return schemas.ScheduleChangePage.model_validate(result)


@router.post(
    "/my-schedule-changes/{notice_id}/acknowledge",
    response_model=schemas.ScheduleChangeReceipt,
)
async def acknowledge_schedule_change(
    notice_id: uuid.UUID,
    principal: Principal = Depends(requires(Role.caregiver)),
    session: AsyncSession = Depends(db_session),
) -> schemas.ScheduleChangeReceipt:
    result = await schedule_notices.acknowledge(session, principal, notice_id)
    return schemas.ScheduleChangeReceipt.model_validate(result)


@router.get("/my-visits", response_model=list[schemas.MyVisitOut])
async def my_visits(
    principal: Principal = Depends(requires(Role.caregiver)),
    session: AsyncSession = Depends(db_session),
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
) -> list[schemas.MyVisitOut]:
    """The caller's own visits, with the client detail needed to actually perform them.

    This exists because `GET /visits` cannot serve the caregiver app. A caregiver is not
    permitted on `GET /clients/{id}` — correctly, since that returns the full record — and
    `VisitOut` carries only a `care_plan_id`. Between them the app could tell a caregiver
    that they have a visit at 09:00 without being able to say for whom or where, which is
    not a schedule.

    Rather than widen the client endpoint, this returns the narrow projection in
    `MyVisitClientOut` for visits already assigned to the caller. Caregiver role only: the
    query is scoped by `principal.caregiver_id`, which no request field can influence, so
    "mine" is not something a caller can redefine.

    The whole window is returned unpaginated by design. The app stores these for offline use,
    and a page boundary in the middle of a caregiver's day would leave part of it unavailable
    exactly when connectivity is gone.

    That is only safe because the window is bounded. With no bounds this returned every visit
    the caregiver had ever been assigned — an unpaginated PHI response that grows for the life
    of the employment, and which the app rendered under a heading that said "Today". Omitting
    both bounds now means today plus a week of lookahead, which is what a day-at-a-time app
    with an offline cache actually needs, and an explicit window is capped at
    `MAX_MY_VISITS_WINDOW_DAYS`.
    """
    if principal.caregiver_id is None:
        # Unreachable through the role gate above, which is the point: a caregiver token
        # without a caregiver_id would silently match every visit with a NULL caregiver_id
        # — i.e. the agency's unassigned work — so this fails loudly instead.
        raise PermissionDeniedError("This caregiver account is not linked to a caregiver record")

    today = datetime.now(UTC).date()
    window_start = date_from if date_from is not None else today
    window_end = (
        date_to
        if date_to is not None
        else window_start + timedelta(days=DEFAULT_MY_VISITS_LOOKAHEAD_DAYS)
    )
    if window_end < window_start:
        raise ValidationError(
            "The end of the window is before its start",
            details={"from": window_start.isoformat(), "to": window_end.isoformat()},
        )
    span = (window_end - window_start).days + 1
    if span > MAX_MY_VISITS_WINDOW_DAYS:
        raise ValidationError(
            f"A schedule window may cover at most {MAX_MY_VISITS_WINDOW_DAYS} days",
            details={"requested_days": span, "limit": MAX_MY_VISITS_WINDOW_DAYS},
        )

    filters = [
        ScheduledVisit.caregiver_id == principal.caregiver_id,
        func.date(ScheduledVisit.scheduled_start) >= window_start,
        func.date(ScheduledVisit.scheduled_start) <= window_end,
    ]

    rows = (
        (
            await session.execute(
                select(
                    ScheduledVisit,
                    CarePlan,
                    Client,
                    EVVRecord,
                    assignment_epoch.assignment_epoch_expression(),
                )
                .join(CarePlan, CarePlan.id == ScheduledVisit.care_plan_id)
                .join(Client, Client.id == CarePlan.client_id)
                .outerjoin(EVVRecord, EVVRecord.scheduled_visit_id == ScheduledVisit.id)
                .where(*filters)
                .order_by(ScheduledVisit.scheduled_start)
            )
        )
        .unique()
        .all()
    )

    out = [
        schemas.MyVisitOut(
            id=visit.id,
            care_plan_id=visit.care_plan_id,
            scheduled_start=visit.scheduled_start,
            scheduled_end=visit.scheduled_end,
            status=visit.status.value,
            service_type_code=visit.service_type_code,
            service_state=visit.service_state,
            client=schemas.MyVisitClientOut(
                id=client.id,
                legal_name=client.legal_name,
                address=decrypt_field(client.address_encrypted),
                geo_lat=client.geo_lat,
                geo_lng=client.geo_lng,
            ),
            authorized_tasks=care_plan.authorized_tasks,
            clock_in_time=evv.clock_in_time if evv else None,
            clock_out_time=evv.clock_out_time if evv else None,
            updated_at=visit.updated_at,
            assignment_epoch=epoch,
        )
        for visit, care_plan, client, evv, epoch in rows
    ]

    # One audit row for the request rather than one per visit. The event being recorded is
    # "this caregiver opened their schedule", and the visit ids are in the details, so a
    # per-visit fan-out would add rows without adding facts.
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.caregiver_schedule_viewed,
        entity_type="caregiver",
        entity_id=principal.caregiver_id,
        after_state={"visit_ids": [str(v.id) for v in out], "visit_count": len(out)},
    )
    return out


# Registered before /visits/{visit_id}: FastAPI matches routes in declaration order, so a
# literal segment must be declared ahead of the parameterized one or "gaps" is parsed as
# a visit id and rejected as a malformed UUID.
@router.get("/visits/gaps", response_model=list[schemas.VisitOut])
async def open_gaps(
    principal: Principal = Depends(requires(Role.owner_admin, Role.scheduler)),
    session: AsyncSession = Depends(db_session),
    within_hours: int = Query(default=48, ge=1, le=24 * 30),
) -> list[schemas.VisitOut]:
    """Unfilled visits starting soon, soonest first (US-1.4.4)."""
    gaps = await matching.detect_gaps(session, within_hours=within_hours)
    return [schemas.VisitOut.model_validate(v) for v in gaps]


@router.get("/visits/summary", response_model=schemas.VisitSummaryOut)
async def visit_summary(
    principal: Principal = Depends(requires(Role.owner_admin, Role.scheduler)),
    session: AsyncSession = Depends(db_session),
) -> schemas.VisitSummaryOut:
    """Agency-wide counts, independent of the visit-list pagination.

    Coverage counts future open, assigned and confirmed visits. Cancelled, missed and
    completed visits do not require future staffing. The historical series counts
    non-cancelled visits by UTC scheduled start, including today and the prior 13 days.
    No client or caregiver identifiers leave the database in this response.
    """
    now = datetime.now(UTC)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    first = today - timedelta(days=13)
    eligible = ScheduledVisit.status.in_(
        (VisitStatus.open, VisitStatus.assigned, VisitStatus.confirmed)
    )
    future = (ScheduledVisit.scheduled_start >= now) & eligible
    non_cancelled = ScheduledVisit.status != VisitStatus.cancelled

    # All counts share one SQL statement and therefore one database snapshot.
    # The agency predicate is explicit as well as being enforced by tenant RLS.
    buckets = [
        func.count().filter(
            non_cancelled,
            ScheduledVisit.scheduled_start >= first + timedelta(days=offset),
            ScheduledVisit.scheduled_start < first + timedelta(days=offset + 1),
        )
        for offset in range(14)
    ]
    row = (
        await session.execute(
            select(
                func.count().filter(non_cancelled),
                func.count().filter(future),
                func.count().filter(future, ScheduledVisit.caregiver_id.is_not(None)),
                *buckets,
            )
            .select_from(ScheduledVisit)
            .where(ScheduledVisit.agency_id == principal.agency_id)
        )
    ).one()
    return schemas.VisitSummaryOut(
        as_of=now,
        total=row[0],
        upcoming=row[1],
        assigned=row[2],
        daily_visits=list(row[3:]),
    )


@router.get("/visits/assignment-risks", response_model=schemas.AssignmentRiskPage)
async def assignment_risks(
    principal: Principal = Depends(requires(Role.owner_admin, Role.scheduler)),
    session: AsyncSession = Depends(db_session),
    horizon_days: int = Query(default=14, ge=1, le=90),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> schemas.AssignmentRiskPage:
    """Recheck upcoming assignments against current gates without mutating care records.

    Pagination applies to scanned assignments, not just findings. A page with no findings
    may still have a next_offset. Availability without a recorded interval is not a failure.
    """
    now = datetime.now(UTC)
    rows = (
        await session.execute(
            select(ScheduledVisit, Caregiver)
            .join(Caregiver, Caregiver.id == ScheduledVisit.caregiver_id)
            .where(
                ScheduledVisit.agency_id == principal.agency_id,
                Caregiver.agency_id == principal.agency_id,
                ScheduledVisit.status.in_((VisitStatus.assigned, VisitStatus.confirmed)),
                ScheduledVisit.scheduled_start >= now,
                ScheduledVisit.scheduled_start < now + timedelta(days=horizon_days),
            )
            .order_by(ScheduledVisit.scheduled_start, ScheduledVisit.id)
            .offset(offset)
            .limit(limit + 1)
        )
    ).all()
    findings = []
    for visit, caregiver in rows[:limit]:
        reason = await risk.assignment_failure(session, visit=visit, caregiver=caregiver)
        if reason:
            findings.append(
                schemas.AssignmentRiskOut(
                    visit_id=visit.id,
                    caregiver_id=caregiver.id,
                    scheduled_start=visit.scheduled_start,
                    scheduled_end=visit.scheduled_end,
                    reason=reason,
                )
            )
    return schemas.AssignmentRiskPage(
        items=findings,
        scanned=min(len(rows), limit),
        next_offset=offset + limit if len(rows) > limit else None,
    )


@router.get("/visits/{visit_id}", response_model=schemas.VisitOut)
async def get_visit(
    visit_id: uuid.UUID,
    principal: Principal = Depends(
        requires(
            Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.caregiver, Role.auditor
        )
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.VisitOut:
    visit = await _load_visit(session, visit_id, principal)
    return schemas.VisitOut.model_validate(visit)


@router.post("/visits/{visit_id}/assign", response_model=schemas.VisitOut)
async def assign(
    visit_id: uuid.UUID,
    payload: schemas.AssignRequest,
    principal: Principal = Depends(requires(Role.owner_admin, Role.scheduler)),
    session: AsyncSession = Depends(db_session),
) -> schemas.VisitOut:
    """Assign a caregiver, subject to the hard compliance gates in the scheduling service.

    A caregiver without a cleared OIG/GSA exclusion check is refused outright for a
    publicly-funded visit (PRD US-1.3.2), returning `COMPLIANCE_GATE_FAILED`.
    """
    visit = await _load_visit(session, visit_id, principal)
    caregiver = await session.get(Caregiver, payload.caregiver_id)
    if caregiver is None:
        raise NotFoundError("Caregiver not found")

    visit = await scheduling_service.assign_caregiver(
        session,
        principal=principal,
        visit=visit,
        caregiver=caregiver,
        expected_unassigned=payload.expected_unassigned,
        expected_caregiver_id=payload.expected_caregiver_id,
        replacement_reason=payload.replacement_reason,
    )
    return schemas.VisitOut.model_validate(visit)


@router.post("/visits/{visit_id}/confirm", response_model=schemas.VisitOut)
async def confirm_assignment(
    visit_id: uuid.UUID,
    payload: schemas.ConfirmVisitRequest,
    principal: Principal = Depends(requires(Role.caregiver)),
    session: AsyncSession = Depends(db_session),
) -> schemas.VisitOut:
    visit = await _load_visit(session, visit_id, principal)
    visit = await scheduling_service.confirm_assignment(
        session, principal=principal, visit=visit, expected_updated_at=payload.expected_updated_at
    )
    return schemas.VisitOut.model_validate(visit)


@router.post("/visits/{visit_id}/clock-in", response_model=schemas.EVVStatusOut, status_code=201)
async def clock_in(
    visit_id: uuid.UUID,
    payload: schemas.ClockInRequest,
    request: Request,
    principal: Principal = Depends(requires(Role.caregiver, Role.scheduler, Role.owner_admin)),
    session: AsyncSession = Depends(db_session),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> schemas.EVVStatusOut:
    outcome = await idempotency.claim(
        session,
        principal=principal,
        key=idempotency_key,
        endpoint="visits.clock_in",
        payload={
            "visit_id": str(visit_id),
            **payload.model_dump(
                mode="json",
                exclude={"assignment_epoch"} if payload.assignment_epoch is None else set(),
            ),
        },
    )
    # Replays must still satisfy current visit access.
    visit = await _load_visit(session, visit_id, principal)
    if outcome.is_replay:
        return schemas.EVVStatusOut.model_validate(outcome.replayed_body)

    record = await scheduling_service.clock_in(
        session,
        principal=principal,
        visit=visit,
        timestamp=payload.timestamp,
        capture_method=CaptureMethod(payload.capture_method),
        lat=payload.geo.lat if payload.geo else None,
        lng=payload.geo.lng if payload.geo else None,
        client_local_uuid=payload.client_local_uuid,
        assignment_epoch=payload.assignment_epoch,
    )
    await _maybe_raise_volume_anomaly(request, session, principal=principal, visit=visit)

    body = _evv_status_out(record)
    assert outcome.record is not None
    await idempotency.complete(
        session, outcome.record, status=201, body=body.model_dump(mode="json")
    )
    return body


@router.post("/visits/{visit_id}/clock-out", response_model=schemas.ClockOutResponse)
async def clock_out(
    visit_id: uuid.UUID,
    payload: schemas.ClockOutRequest,
    request: Request,
    principal: Principal = Depends(requires(Role.caregiver, Role.scheduler, Role.owner_admin)),
    session: AsyncSession = Depends(db_session),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> schemas.ClockOutResponse:
    """Clock out, then evaluate compliance and queue EVV transmission.

    Compliance findings are returned but never block the clock-out. Transmission happens
    asynchronously — the record is left `pending` for the transmission worker, so an
    aggregator outage cannot stop a caregiver from finishing their visit.
    """
    outcome = await idempotency.claim(
        session,
        principal=principal,
        key=idempotency_key,
        endpoint="visits.clock_out",
        payload={
            "visit_id": str(visit_id),
            **payload.model_dump(
                mode="json",
                exclude={"assignment_epoch"} if payload.assignment_epoch is None else set(),
            ),
        },
    )
    # Replays must still satisfy current visit access.
    visit = await _load_visit(session, visit_id, principal)
    if outcome.is_replay:
        return schemas.ClockOutResponse.model_validate(outcome.replayed_body)

    record = await scheduling_service.clock_out(
        session,
        principal=principal,
        visit=visit,
        timestamp=payload.timestamp,
        lat=payload.geo.lat if payload.geo else None,
        lng=payload.geo.lng if payload.geo else None,
        client_local_uuid=payload.client_local_uuid,
        assignment_epoch=payload.assignment_epoch,
    )
    await _maybe_raise_volume_anomaly(request, session, principal=principal, visit=visit)

    findings = await scheduling_service.evaluate_visit_compliance(
        session, principal=principal, visit=visit
    )

    body = schemas.ClockOutResponse(
        evv=_evv_status_out(record),
        compliance_findings=[
            schemas.ComplianceFindingOut(
                rule_key=f.rule_key,
                severity=f.severity.value,
                message=f.message,
                details=f.details,
            )
            for f in findings
        ],
    )
    assert outcome.record is not None
    await idempotency.complete(
        session, outcome.record, status=200, body=body.model_dump(mode="json")
    )
    return body


@router.post(
    "/visits/{visit_id}/offline-evidence",
    response_model=schemas.OfflineEvidenceReceipt,
    status_code=202,
)
async def submit_offline_evidence(
    visit_id: uuid.UUID,
    payload: schemas.OfflineEvidenceRequest,
    principal: Principal = Depends(requires(Role.caregiver)),
    session: AsyncSession = Depends(db_session),
) -> schemas.OfflineEvidenceReceipt:
    receipt = await offline_review.submit(
        session,
        principal=principal,
        visit_id=visit_id,
        evidence=payload.model_dump(
            mode="json",
            exclude={"assignment_epoch"} if payload.assignment_epoch is None else set(),
        ),
        timestamp=payload.timestamp,
    )
    return schemas.OfflineEvidenceReceipt(receipt_id=receipt)


@router.get("/visits/{visit_id}/evv-status", response_model=schemas.EVVStatusOut)
async def evv_status(
    visit_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.caregiver, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.EVVStatusOut:
    visit = await _load_visit(session, visit_id, principal)
    record = (
        await session.execute(select(EVVRecord).where(EVVRecord.scheduled_visit_id == visit.id))
    ).scalar_one_or_none()
    if record is None:
        raise NotFoundError("No EVV record exists for this visit yet")
    return _evv_status_out(record)


@router.get("/visits/{visit_id}/compliance", response_model=list[schemas.ComplianceFindingOut])
async def visit_compliance(
    visit_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> list[schemas.ComplianceFindingOut]:
    """Evaluate the visit's compliance rules on demand, without changing it."""
    visit = await _load_visit(session, visit_id, principal)
    context = await scheduling_service.build_visit_rule_context(session, visit=visit)
    findings = rules_engine.evaluate("visit", context)
    return [
        schemas.ComplianceFindingOut(
            rule_key=f.rule_key,
            severity=f.severity.value,
            message=f.message,
            details=f.details,
        )
        for f in findings
    ]


@router.get(
    "/visits/{visit_id}/suggested-caregivers",
    response_model=list[schemas.CaregiverSuggestionOut],
)
async def suggested_caregivers(
    visit_id: uuid.UUID,
    principal: Principal = Depends(requires(Role.owner_admin, Role.scheduler)),
    session: AsyncSession = Depends(db_session),
    limit: int = Query(default=10, ge=1, le=50),
) -> list[schemas.CaregiverSuggestionOut]:
    """AI-ranked caregivers for this visit, with inline reasoning (US-1.4.2, US-1.4.4).

    Only caregivers who would actually pass the assignment gates are returned, so every
    suggestion is safe to offer in one tap.
    """
    visit = await _load_visit(session, visit_id, principal)
    suggestions = await matching.suggest_caregivers(session, visit=visit, limit=limit)

    # Ranking influences who is offered work, so surfacing suggestions is itself auditable.
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.shift_suggestions_generated,
        entity_type="scheduled_visit",
        entity_id=visit.id,
        after_state={
            "suggested_count": len(suggestions),
            "top_caregiver_id": (str(suggestions[0].caregiver_id) if suggestions else None),
        },
    )
    return [schemas.CaregiverSuggestionOut(**s.as_payload()) for s in suggestions]


@router.get("/compliance-exceptions", response_model=list[schemas.ComplianceExceptionOut])
async def list_compliance_exceptions(
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
    include_resolved: bool = Query(default=False),
    severity: str | None = Query(default=None),
) -> list[schemas.ComplianceExceptionOut]:
    """The exception queue (US-1.4.6).

    Most severe first, then oldest first within a severity — an exception that has sat for a
    week is a worse problem than one raised an hour ago, and newest-first would bury it.
    """
    rows = await exceptions_service.list_exceptions(
        session, include_resolved=include_resolved, severity=severity
    )
    return [schemas.ComplianceExceptionOut.model_validate(r) for r in rows]


@router.get("/compliance-exceptions/summary", response_model=schemas.ExceptionSummaryOut)
async def compliance_exception_summary(
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.ExceptionSummaryOut:
    summary = await exceptions_service.summarize(session)
    return schemas.ExceptionSummaryOut(
        total_open=summary.total_open, by_severity=summary.by_severity
    )


@router.post(
    "/offline-recovery-cases", response_model=schemas.OfflineRecoveryReceipt, status_code=201
)
async def create_offline_recovery_case(
    payload: schemas.OfflineRecoveryRequest,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.OfflineRecoveryReceipt:
    case_id = await offline_recovery.report(
        session, principal=principal, payload=payload.model_dump(mode="json")
    )
    return schemas.OfflineRecoveryReceipt(case_id=case_id)


@router.get("/offline-recovery-cases", response_model=schemas.OfflineRecoveryPage)
async def list_offline_recovery_cases(
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
    status: Literal["open", "closed", "all"] = Query(default="open"),
    reference: str | None = Query(default=None, max_length=80, pattern=r"^[A-Za-z0-9._-]+$"),
    offset: int = Query(default=0, ge=0, le=10000),
    limit: int = Query(default=50, ge=1, le=100),
) -> schemas.OfflineRecoveryPage:
    rows, has_more = await offline_recovery.list_cases(
        session, principal=principal, status=status, reference=reference, offset=offset, limit=limit
    )
    return schemas.OfflineRecoveryPage(
        items=[
            schemas.OfflineRecoverySummary(
                case_id=case.id,
                office_reference=(entry.after_state or {})["report"]["office_reference"],
                reason=(entry.after_state or {})["report"]["reason"],
                recorded_at=entry.occurred_at,
                resolved_at=case.resolved_at,
                disposition=case.details.get("recovery_disposition"),
            )
            for case, entry in rows
        ],
        has_more=has_more,
    )


def _recovery_event_out(entry: AuditLog) -> schemas.RecoveryEventOut:
    assert entry.actor_user_id is not None
    return schemas.RecoveryEventOut(
        sequence=(entry.after_state or {})["sequence"],
        event=schemas.RecoveryEventRequest.model_validate((entry.after_state or {})["event"]),
        recorded_by_user_id=entry.actor_user_id,
        recorded_at=entry.occurred_at,
    )


@router.post(
    "/offline-recovery-cases/{case_id}/events",
    response_model=schemas.RecoveryEventOut,
    status_code=201,
)
async def append_recovery_event(
    case_id: uuid.UUID,
    payload: schemas.RecoveryEventRequest,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.RecoveryEventOut:
    entry = await offline_recovery.append_event(
        session, principal=principal, case_id=case_id, payload=payload.model_dump(mode="json")
    )
    return _recovery_event_out(entry)


@router.post(
    "/offline-recovery-cases/{case_id}/synthetic-evidence",
    response_model=schemas.SyntheticEvidenceCopy,
    status_code=201,
)
async def store_synthetic_evidence(
    case_id: uuid.UUID,
    request: Request,
    artifact_reference: str = Query(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._-]+$"),
    custody_sequence: int = Query(ge=1),
    principal: Principal = Depends(requires(Role.owner_admin, Role.clinical_supervisor)),
    session: AsyncSession = Depends(db_session),
) -> schemas.SyntheticEvidenceCopy:
    secret = evidence_vault.key()
    content = await evidence_vault.read_bounded(request)
    result = await evidence_vault.store(
        session, principal, case_id, artifact_reference, custody_sequence, content, secret
    )
    return schemas.SyntheticEvidenceCopy.model_validate(result)


@router.post(
    "/offline-recovery-cases/{case_id}/synthetic-evidence/{copy_id}/verify",
    response_model=schemas.SyntheticEvidenceVerification,
)
async def verify_synthetic_evidence(
    case_id: uuid.UUID,
    copy_id: uuid.UUID,
    principal: Principal = Depends(requires(Role.owner_admin, Role.clinical_supervisor)),
    session: AsyncSession = Depends(db_session),
) -> schemas.SyntheticEvidenceVerification:
    result = await evidence_vault.verify(session, principal, case_id, copy_id, evidence_vault.key())
    return schemas.SyntheticEvidenceVerification.model_validate(result)


@router.get(
    "/offline-recovery-cases/{case_id}/integrity", response_model=schemas.RecoveryIntegrityView
)
async def recovery_integrity_view(
    case_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.RecoveryIntegrityView:
    result = await recovery_integrity.read(session, principal=principal, case_id=case_id)
    return schemas.RecoveryIntegrityView.model_validate(result)


@router.post(
    "/offline-recovery-cases/{case_id}/integrity",
    response_model=schemas.RecoveryDigestRecord,
    status_code=201,
)
async def observe_recovery_digest(
    case_id: uuid.UUID,
    payload: schemas.RecoveryDigestObservation,
    principal: Principal = Depends(requires(Role.owner_admin, Role.clinical_supervisor)),
    session: AsyncSession = Depends(db_session),
) -> schemas.RecoveryDigestRecord:
    result = await recovery_integrity.observe(
        session, principal=principal, case_id=case_id, payload=payload.model_dump(mode="json")
    )
    return schemas.RecoveryDigestRecord.model_validate(result)


@router.post(
    "/offline-recovery-cases/{case_id}/association",
    response_model=schemas.RecoveryAssociationReceipt,
    status_code=201,
)
async def request_recovery_association(
    case_id: uuid.UUID,
    payload: schemas.RecoveryAssociationRequest,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.RecoveryAssociationReceipt:
    request_id = await recovery_association.request(
        session, principal=principal, case_id=case_id, payload=payload.model_dump(mode="json")
    )
    return schemas.RecoveryAssociationReceipt(request_id=request_id)


@router.post(
    "/offline-recovery-cases/{case_id}/association/decision",
    response_model=schemas.RecoveryAssociationReceipt,
)
async def decide_recovery_association(
    case_id: uuid.UUID,
    payload: schemas.RecoveryAssociationDecision,
    principal: Principal = Depends(requires(Role.owner_admin, Role.clinical_supervisor)),
    session: AsyncSession = Depends(db_session),
) -> schemas.RecoveryAssociationReceipt:
    request_id = await recovery_association.decide(
        session, principal=principal, case_id=case_id, payload=payload.model_dump(mode="json")
    )
    return schemas.RecoveryAssociationReceipt(request_id=request_id)


@router.get(
    "/offline-recovery-cases/{case_id}/association/history",
    response_model=schemas.RecoveryAssociationHistoryPage,
)
async def recovery_association_history(
    case_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
    before_sequence: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
) -> schemas.RecoveryAssociationHistoryPage:
    result = await recovery_association.history(
        session,
        principal=principal,
        case_id=case_id,
        before_sequence=before_sequence,
        limit=limit,
    )
    return schemas.RecoveryAssociationHistoryPage.model_validate(result)


@router.get(
    "/offline-recovery-cases/{case_id}/integrity/history",
    response_model=schemas.RecoveryIntegrityHistoryPage,
)
async def recovery_integrity_history(
    case_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
    before_sequence: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
) -> schemas.RecoveryIntegrityHistoryPage:
    result = await recovery_integrity.history(
        session,
        principal=principal,
        case_id=case_id,
        before_sequence=before_sequence,
        limit=limit,
    )
    return schemas.RecoveryIntegrityHistoryPage.model_validate(result)


@router.post(
    "/offline-recovery-cases/{case_id}/association-hold",
    response_model=schemas.AssociationHoldReceipt,
    status_code=201,
)
async def request_association_hold(
    case_id: uuid.UUID,
    payload: schemas.AssociationHoldRequest,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.AssociationHoldReceipt:
    hold_id = await association_safety.request(
        session, principal=principal, case_id=case_id, payload=payload.model_dump(mode="json")
    )
    return schemas.AssociationHoldReceipt(hold_id=hold_id)


@router.post(
    "/offline-recovery-cases/{case_id}/association-hold/decision",
    response_model=schemas.AssociationHoldReceipt,
)
async def decide_association_hold(
    case_id: uuid.UUID,
    payload: schemas.AssociationHoldDecision,
    principal: Principal = Depends(requires(Role.owner_admin, Role.clinical_supervisor)),
    session: AsyncSession = Depends(db_session),
) -> schemas.AssociationHoldReceipt:
    hold_id = await association_safety.decide(
        session, principal=principal, case_id=case_id, payload=payload.model_dump(mode="json")
    )
    return schemas.AssociationHoldReceipt(hold_id=hold_id)


@router.get(
    "/offline-recovery-cases/{case_id}/association-hold/history",
    response_model=schemas.AssociationHoldPage,
)
async def association_hold_history(
    case_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
    before_sequence: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
) -> schemas.AssociationHoldPage:
    result = await association_safety.history(
        session,
        principal=principal,
        case_id=case_id,
        before_sequence=before_sequence,
        limit=limit,
    )
    return schemas.AssociationHoldPage.model_validate(result)


@router.get("/offline-recovery-cases/{case_id}", response_model=schemas.OfflineRecoveryCase)
async def read_offline_recovery_case(
    case_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.OfflineRecoveryCase:
    case, entry = await offline_recovery.read_case(session, principal=principal, case_id=case_id)
    state = entry.after_state or {}
    events, truncated = await offline_recovery.history(session, principal=principal, case=case)
    assert entry.actor_user_id is not None
    effective = await offline_recovery.effective_visit(session, principal, case, entry)
    association = await recovery_association.read(session, principal, case)
    hold = await association_safety.read(session, principal, case)
    return schemas.OfflineRecoveryCase(
        case_id=case.id,
        report=schemas.OfflineRecoveryRequest.model_validate(state["report"]),
        recorded_by_user_id=entry.actor_user_id,
        recorded_at=entry.occurred_at,
        resolved_at=case.resolved_at,
        resolution_note=case.details.get("resolution_note"),
        disposition=case.details.get("recovery_disposition"),
        events=[_recovery_event_out(event) for event in events],
        events_truncated=truncated,
        correction_case_id=case.details.get("correction_case_id"),
        effective_visit_id=uuid.UUID(effective) if effective else None,
        association_hold=schemas.AssociationHoldOut.model_validate(hold) if hold else None,
        association=(
            schemas.RecoveryAssociationOut.model_validate(association) if association else None
        ),
    )


@router.post(
    "/compliance-exceptions/{source_id}/correction",
    response_model=schemas.CorrectionReceipt,
    status_code=201,
)
async def request_correction(
    source_id: uuid.UUID,
    payload: schemas.CorrectionProposal,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.CorrectionReceipt:
    case_id = await correction_review.request(
        session, principal=principal, source_id=source_id, payload=payload.model_dump(mode="json")
    )
    return schemas.CorrectionReceipt(case_id=case_id)


@router.get("/correction-cases", response_model=schemas.CorrectionPage)
async def list_correction_cases(
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
    status: Literal[
        "current", "all", "pending", "endorsed_for_external_review", "rejected", "superseded"
    ] = Query(default="current"),
    reference: uuid.UUID | None = Query(default=None),
    offset: int = Query(default=0, ge=0, le=10000),
    limit: int = Query(default=50, ge=1, le=100),
) -> schemas.CorrectionPage:
    items, has_more = await correction_review.list_cases(
        session, principal=principal, status=status, reference=reference, offset=offset, limit=limit
    )
    return schemas.CorrectionPage(
        items=[schemas.CorrectionSummary.model_validate(item) for item in items],
        has_more=has_more,
    )


@router.post(
    "/correction-cases/{case_id}/supersede",
    response_model=schemas.CorrectionReceipt,
    status_code=201,
)
async def supersede_correction(
    case_id: uuid.UUID,
    payload: schemas.CorrectionSupersession,
    principal: Principal = Depends(requires(Role.owner_admin, Role.clinical_supervisor)),
    session: AsyncSession = Depends(db_session),
) -> schemas.CorrectionReceipt:
    next_id = await correction_review.supersede(
        session, principal=principal, case_id=case_id, payload=payload.model_dump(mode="json")
    )
    return schemas.CorrectionReceipt(case_id=next_id)


@router.get(
    "/visits/{visit_id}/correction-reconciliation", response_model=schemas.ReconciliationView
)
async def read_reconciliation(
    visit_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.ReconciliationView:
    result = await reconciliation.read(session, principal=principal, visit_id=visit_id)
    return schemas.ReconciliationView.model_validate(result)


@router.post(
    "/visits/{visit_id}/correction-reconciliation",
    response_model=schemas.ReconciliationReceipt,
    status_code=201,
)
async def record_reconciliation(
    visit_id: uuid.UUID,
    payload: schemas.ReconciliationDecision,
    principal: Principal = Depends(requires(Role.owner_admin, Role.clinical_supervisor)),
    session: AsyncSession = Depends(db_session),
) -> schemas.ReconciliationReceipt:
    decision_id = await reconciliation.record(
        session, principal=principal, visit_id=visit_id, payload=payload.model_dump(mode="json")
    )
    return schemas.ReconciliationReceipt(decision_id=decision_id)


@router.get(
    "/visits/{visit_id}/correction-reconciliation/history",
    response_model=schemas.ReconciliationHistoryPage,
)
async def reconciliation_history(
    visit_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
    before_sequence: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
) -> schemas.ReconciliationHistoryPage:
    result = await reconciliation.history(
        session,
        principal=principal,
        visit_id=visit_id,
        before_sequence=before_sequence,
        limit=limit,
    )
    return schemas.ReconciliationHistoryPage.model_validate(result)


@router.get(
    "/visits/{visit_id}/correction-reconciliation/history/{decision_id}",
    response_model=schemas.ReconciliationHistoricalRecord,
)
async def reconciliation_historical_record(
    visit_id: uuid.UUID,
    decision_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.ReconciliationHistoricalRecord:
    result = await reconciliation.historical_record(
        session, principal=principal, visit_id=visit_id, decision_id=decision_id
    )
    return schemas.ReconciliationHistoricalRecord.model_validate(result)


@router.get("/visits/{visit_id}/correction-impact", response_model=schemas.CorrectionImpactView)
async def read_correction_impact(
    visit_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.CorrectionImpactView:
    result = await correction_impact.read(session, principal=principal, visit_id=visit_id)
    return schemas.CorrectionImpactView.model_validate(result)


@router.post(
    "/visits/{visit_id}/correction-impact",
    response_model=schemas.CorrectionImpactReceipt,
    status_code=201,
)
async def record_correction_impact(
    visit_id: uuid.UUID,
    payload: schemas.CorrectionImpactHandoff,
    principal: Principal = Depends(requires(Role.owner_admin, Role.clinical_supervisor)),
    session: AsyncSession = Depends(db_session),
) -> schemas.CorrectionImpactReceipt:
    assessment_id = await correction_impact.record(
        session, principal=principal, visit_id=visit_id, payload=payload.model_dump(mode="json")
    )
    return schemas.CorrectionImpactReceipt(assessment_id=assessment_id)


@router.get(
    "/visits/{visit_id}/correction-impact/history",
    response_model=schemas.CorrectionImpactHistoryPage,
)
async def correction_impact_history_page(
    visit_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
    before_sequence: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
) -> schemas.CorrectionImpactHistoryPage:
    result = await correction_impact.history(
        session,
        principal=principal,
        visit_id=visit_id,
        before_sequence=before_sequence,
        limit=limit,
    )
    return schemas.CorrectionImpactHistoryPage.model_validate(result)


@router.get(
    "/visits/{visit_id}/correction-impact/history/{assessment_id}",
    response_model=schemas.CorrectionImpactRecord,
)
async def correction_impact_history(
    visit_id: uuid.UUID,
    assessment_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.CorrectionImpactRecord:
    result = await correction_impact.historical(
        session, principal=principal, visit_id=visit_id, assessment_id=assessment_id
    )
    return schemas.CorrectionImpactRecord.model_validate(result)


@router.get("/correction-cases/{case_id}", response_model=schemas.CorrectionCase)
async def read_correction(
    case_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.CorrectionCase:
    result = await correction_review.read(session, principal=principal, case_id=case_id)
    return schemas.CorrectionCase.model_validate(result)


@router.post("/correction-cases/{case_id}/decision", response_model=schemas.CorrectionReceipt)
async def decide_correction(
    case_id: uuid.UUID,
    payload: schemas.CorrectionDecision,
    principal: Principal = Depends(requires(Role.owner_admin, Role.clinical_supervisor)),
    session: AsyncSession = Depends(db_session),
) -> schemas.CorrectionReceipt:
    await correction_review.decide(
        session, principal=principal, case_id=case_id, payload=payload.model_dump(mode="json")
    )
    return schemas.CorrectionReceipt(case_id=case_id)


@router.get(
    "/compliance-exceptions/{exception_id}/offline-evidence",
    response_model=schemas.OfflineEvidenceReview,
)
async def read_offline_evidence(
    exception_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.OfflineEvidenceReview:
    case, entry = await offline_review.read_case(
        session, principal=principal, exception_id=exception_id
    )
    state = entry.after_state or {}
    return schemas.OfflineEvidenceReview(
        receipt_id=case.entity_id,
        visit_id=uuid.UUID(state["visit_id"]),
        caregiver_id=uuid.UUID(state["caregiver_id"]),
        submitted_at=entry.occurred_at,
        evidence=schemas.OfflineEvidenceRequest.model_validate(state["evidence"]),
        received_assignment_epoch=state.get("current_assignment_epoch"),
        correction_case_id=case.details.get("correction_case_id"),
        resolved_at=case.resolved_at,
        resolution_note=case.details.get("resolution_note"),
    )


@router.post(
    "/compliance-exceptions/{exception_id}/resolve",
    response_model=schemas.ComplianceExceptionOut,
)
async def resolve_compliance_exception(
    exception_id: uuid.UUID,
    payload: schemas.ResolveException,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.ComplianceExceptionOut:
    """Resolve an exception — an audited act by a named person, not a silent dismissal."""
    resolved = await exceptions_service.resolve_exception(
        session,
        principal=principal,
        exception_id=exception_id,
        note=payload.note,
        recovery_disposition=payload.recovery_disposition,
    )
    return schemas.ComplianceExceptionOut.model_validate(resolved)
