"""Scheduling and EVV domain logic.

Everything compliance-critical in Phase 1 lives here rather than in the routers, so the
gates hold regardless of which surface calls them — admin web, caregiver mobile, or a
future bulk import.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any

from dateutil.rrule import rrulestr
from sqlalchemy import select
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
from careos.core.ratelimit import get_rate_limiter
from careos.core.security import Principal
from careos.integrations.evv import registry
from careos.integrations.evv.base import EVVPayload, TransmissionOutcome
from careos.modules.agency.models import Role
from careos.modules.compliance_rules import engine as rules_engine
from careos.modules.compliance_rules.engine import Finding, Severity
from careos.modules.credentialing.models import (
    Caregiver,
    Credential,
    EmploymentStatus,
    ExclusionCheckStatus,
)
from careos.modules.reference.models import PayerServiceCodeRef
from careos.modules.scheduling import schedule_notices
from careos.modules.scheduling.assignment_epoch import require_current_epoch
from careos.modules.scheduling.availability import availability_for
from careos.modules.scheduling.models import (
    CaptureMethod,
    CarePlan,
    Client,
    ComplianceException,
    EVVRecord,
    ScheduledVisit,
    TransmissionStatus,
    VisitStatus,
)
from careos.modules.scheduling.recurrence_time import plan_timezone, resolve_wall_time

#: Payer types whose visits are publicly funded, and therefore subject to the OIG/GSA
#: exclusion gate in PRD US-1.3.2.
PUBLICLY_FUNDED_PAYER_TYPES = frozenset({"medicaid_waiver", "medicare_advantage"})

#: Cap on visits materialized in a single call, so a malformed recurrence rule cannot
#: generate an unbounded number of rows.
MAX_GENERATED_VISITS = 500

#: Bound the number of historical occurrences inspected while preserving the plan anchor.
MAX_SCANNED_OCCURRENCES = 100_000

#: Volume abuse signal from `05_API_Specification.md` Section 9. Clock-in/out are never
#: refused for this — the exception is how a human learns about it.
ANOMALOUS_VOLUME_RULE = "evv.anomalous_volume"


# --------------------------------------------------------------------------------------
# Compliance gates
# --------------------------------------------------------------------------------------


def required_credential_types(visit: ScheduledVisit) -> set[str]:
    """Use the visit's task snapshot, not a subsequently edited care plan."""
    required: set[str] = set()
    for task in visit.required_tasks or []:
        if not isinstance(task, dict) or "required_credential" not in task:
            continue
        code = task["required_credential"]
        if not isinstance(code, str) or not code.strip():
            raise ComplianceGateError("Visit has an invalid mandatory credential requirement")
        required.add(code.strip().upper())
    return required


def credential_covers_visit(
    credential: Credential, visit: ScheduledVisit, zone: tzinfo = UTC
) -> bool:
    """Conservatively require coverage in both UTC and the explicit plan timezone."""
    start = visit.scheduled_start.astimezone(UTC)
    end = visit.scheduled_end.astimezone(UTC) - timedelta(microseconds=1)
    first = min(start.date(), start.astimezone(zone).date())
    last = max(end.date(), end.astimezone(zone).date())
    return (
        credential.is_valid_on(first)
        and credential.is_valid_on(last)
        and (credential.issue_date is None or credential.issue_date <= first)
    )


async def assert_assignable(
    session: AsyncSession,
    *,
    caregiver: Caregiver,
    visit: ScheduledVisit,
) -> None:
    """Hard gate: may this caregiver be assigned to this visit?

    PRD US-1.3.2 is unambiguous that the exclusion-list check is "a hard system gate, not a
    warning". Assigning an excluded individual to a Medicaid-billed visit exposes the agency
    to recoupment and false-claims liability, so this raises rather than flags.

    Credential expiry is checked against the visit's service date, not today: assigning
    someone to a visit three weeks out whose certification lapses next week is exactly the
    error this is meant to catch.
    """
    if caregiver.employment_status not in {EmploymentStatus.active, EmploymentStatus.onboarding}:
        raise ComplianceGateError(
            "Caregiver is not in an active employment status",
            details={"employment_status": caregiver.employment_status.value},
        )

    if availability_for(caregiver, visit) == "unavailable":
        raise ComplianceGateError("Caregiver is recorded as unavailable during this visit")

    payer_type = visit.payer_type
    if payer_type in PUBLICLY_FUNDED_PAYER_TYPES and not caregiver.is_exclusion_cleared:
        raise ComplianceGateError(
            "Caregiver cannot be scheduled for a publicly-funded visit until the OIG/GSA "
            "exclusion check has cleared",
            details={
                "exclusion_check_status": caregiver.exclusion_check_status.value,
                "payer_type": payer_type,
                "rule": "PRD US-1.3.2",
            },
        )

    plan = await session.get(CarePlan, visit.care_plan_id)
    if plan is None or plan.agency_id != visit.agency_id:
        raise NotFoundError("Visit care plan not found")
    zone = plan_timezone(plan.visit_frequency_rule)
    utc_date = visit.scheduled_start.astimezone(UTC).date()
    service_date = visit.scheduled_start.astimezone(zone).date()
    credential_start_check = max(utc_date, service_date)
    credentials = (
        (await session.execute(select(Credential).where(Credential.caregiver_id == caregiver.id)))
        .scalars()
        .all()
    )

    # Collect (type, expiry) pairs rather than the ORM objects, so the not-None narrowing
    # happens once here instead of being re-asserted where the detail payload is built.
    expired: list[tuple[str, date]] = [
        (c.credential_type, c.expiration_date)
        for c in credentials
        if c.expiration_date is not None and c.expiration_date < credential_start_check
    ]
    if expired:
        raise ComplianceGateError(
            "Caregiver holds credentials that expire before this visit's service date",
            details={
                "service_date": service_date.isoformat(),
                "expired_credentials": [
                    {"type": credential_type, "expires": expires.isoformat()}
                    for credential_type, expires in expired
                ],
            },
        )

    required = required_credential_types(visit)
    valid = {
        credential.credential_type.upper()
        for credential in credentials
        if credential_covers_visit(credential, visit, zone)
    }
    missing = sorted(required - valid)
    if missing:
        raise ComplianceGateError(
            "Caregiver lacks verified credentials required for this visit",
            details={"missing_credentials": missing, "service_date": service_date.isoformat()},
        )


# --------------------------------------------------------------------------------------
# Visit generation
# --------------------------------------------------------------------------------------


@dataclass(slots=True)
class GenerationWindow:
    start: date
    end: date


def _materialize_occurrences(
    rule: dict[str, Any], window: GenerationWindow, plan_start: date
) -> list[datetime]:
    """Expand a recurrence rule into concrete start datetimes.

    Accepts an iCalendar RRULE string, which is what `care_plan.visit_frequency_rule` holds
    (`04_Data_Model_and_Schema.md` describes it as "RRULE-style"). Using the standard rather
    than a bespoke frequency format means weekly-on-Mon/Wed/Fri and every-other-week
    schedules — both common in home care — need no special handling.
    """
    rrule_text = rule.get("rrule")
    if not rrule_text:
        raise ConflictError(
            "Care plan has no recurrence rule, so visits cannot be generated",
            details={"expected": "visit_frequency_rule.rrule (an iCalendar RRULE string)"},
        )

    zone = plan_timezone(rule)
    local = zone.key != "UTC"
    if local and (
        not isinstance(rrule_text, str)
        or "\n" in rrule_text
        or "\r" in rrule_text
        or not rrule_text.upper().removeprefix("RRULE:").startswith("FREQ=")
    ):
        raise ConflictError("Local recurrence requires one RRULE anchored to the care plan")
    if window.end < window.start:
        raise ValidationError("Visit generation window ends before it starts")
    if window.end < plan_start:
        return []

    try:
        start_hour = int(rule.get("start_hour", 9))
        start_minute = int(rule.get("start_minute", 0))
        clock = datetime.min.time().replace(hour=start_hour, minute=start_minute)
        # Anchor recurrence to the care plan, not to the requested generation window.
        # Otherwise COUNT and INTERVAL silently restart whenever the scheduler changes dates.
        # Local recurrence is expanded in wall-clock time before conversion to UTC.
        recurrence_zone = None if local else UTC
        dtstart = datetime.combine(plan_start, clock, tzinfo=recurrence_zone)
        window_start = datetime.combine(
            max(window.start, plan_start), datetime.min.time(), recurrence_zone
        )
        window_end = datetime.combine(window.end, datetime.max.time(), recurrence_zone)
        recurrence = rrulestr(rrule_text, dtstart=dtstart)
        occurrences: list[datetime] = []
        for index, occurrence in enumerate(recurrence):
            if occurrence > window_end:
                break
            # A historical, high-frequency rule must not monopolise a request.
            if index >= MAX_SCANNED_OCCURRENCES:
                raise ConflictError(
                    "Recurrence expansion exceeded the scan limit",
                    details={"limit": MAX_SCANNED_OCCURRENCES},
                )
            if occurrence >= window_start:
                occurrences.append(resolve_wall_time(occurrence, zone) if local else occurrence)
                if len(occurrences) > MAX_GENERATED_VISITS:
                    raise ConflictError(
                        "Recurrence rule exceeds the visit limit for a single call",
                        details={"limit": MAX_GENERATED_VISITS},
                    )
    except (ValueError, TypeError, OverflowError) as exc:
        raise ConflictError(
            f"Care plan recurrence rule is not valid: {exc}",
            details={"rrule": rrule_text},
        ) from exc

    return sorted(occurrences)


async def _generation_preview(
    session: AsyncSession,
    care_plan: CarePlan,
    client: Client,
    window: GenerationWindow,
    duration_minutes: int,
) -> dict[str, Any]:
    if window.end < window.start:
        raise ValidationError("Visit generation window ends before it starts")
    if not 1 <= duration_minutes <= 1440:
        raise ValidationError("Visit duration must be between 1 and 1440 minutes")
    effective = window
    if care_plan.effective_end is not None:
        effective = GenerationWindow(window.start, min(window.end, care_plan.effective_end))
    starts = (
        _materialize_occurrences(
            care_plan.visit_frequency_rule, effective, care_plan.effective_start
        )
        if effective.start <= effective.end
        else []
    )
    zone = plan_timezone(care_plan.visit_frequency_rule)
    duration = timedelta(minutes=duration_minutes)
    existing: list[ScheduledVisit] = []
    other_plan_visits: list[ScheduledVisit] = []
    if starts:
        existing = list(
            (
                await session.execute(
                    select(ScheduledVisit)
                    .where(
                        ScheduledVisit.agency_id == care_plan.agency_id,
                        ScheduledVisit.care_plan_id == care_plan.id,
                        ScheduledVisit.scheduled_start < starts[-1] + duration,
                        ScheduledVisit.scheduled_end > starts[0],
                    )
                    .order_by(ScheduledVisit.scheduled_start, ScheduledVisit.id)
                    .limit(2001)
                )
            ).scalars()
        )
    if starts:
        other_plan_visits = list(
            (
                await session.execute(
                    select(ScheduledVisit)
                    .join(CarePlan, CarePlan.id == ScheduledVisit.care_plan_id)
                    .where(
                        ScheduledVisit.agency_id == care_plan.agency_id,
                        CarePlan.agency_id == care_plan.agency_id,
                        CarePlan.client_id == client.id,
                        CarePlan.id != care_plan.id,
                        ScheduledVisit.status.notin_([VisitStatus.cancelled, VisitStatus.missed]),
                        ScheduledVisit.scheduled_start < starts[-1] + duration,
                        ScheduledVisit.scheduled_end > starts[0],
                    )
                    .order_by(ScheduledVisit.scheduled_start, ScheduledVisit.id)
                    .limit(2001)
                )
            ).scalars()
        )
    if len(existing) > 2000 or len(other_plan_visits) > 2000:
        raise ConflictError("Generation review exceeds existing-visit limit; use a shorter window")
    by_start: dict[datetime, list[ScheduledVisit]] = {}
    for visit in existing:
        by_start.setdefault(visit.scheduled_start, []).append(visit)
    missing = [start for start in starts if start not in by_start]
    planned_conflicts: set[datetime] = set()
    for left, right in zip(missing, missing[1:], strict=False):
        if left + duration > right:
            planned_conflicts.update((left, right))
    items: list[dict[str, Any]] = []
    conflicts = 0
    for start in starts:
        end = start + duration
        exact = by_start.get(start, [])
        overlaps = [
            str(visit.id)
            for visit in existing
            if visit.status != VisitStatus.cancelled
            and visit.scheduled_start != start
            and visit.scheduled_start < end
            and visit.scheduled_end > start
        ]
        # Simultaneous care can be legitimate. Hold new overlapping visits for review.
        if not exact:
            overlaps.extend(
                str(visit.id)
                for visit in other_plan_visits
                if visit.scheduled_start < end and visit.scheduled_end > start
            )
        # Detect collisions among not-yet-created recurrence occurrences too.
        planned_overlap = start in planned_conflicts
        if len(exact) > 1:
            state = "conflict"
        elif exact:
            visit = exact[0]
            if visit.status == VisitStatus.cancelled:
                state = "cancelled"
            elif visit.scheduled_end != end:
                state = "duration_changed"
            else:
                state = "existing"
        elif overlaps or planned_overlap:
            state = "conflict"
        else:
            state = "new"
        if state == "conflict":
            conflicts += 1
        items.append(
            {
                "start": start.isoformat(),
                "end": end.isoformat(),
                "state": state,
                "existing_visit_id": str(exact[0].id) if len(exact) == 1 else None,
                "existing_status": exact[0].status.value if len(exact) == 1 else None,
                "existing_end": exact[0].scheduled_end.isoformat() if len(exact) == 1 else None,
                "overlap_visit_ids": overlaps[:20],
                "overlap_count": len(overlaps),
                "planned_overlap": planned_overlap,
            }
        )
    code_known = True
    if care_plan.default_service_type_code is not None:
        code_known = (
            await session.execute(
                select(PayerServiceCodeRef.code).where(
                    PayerServiceCodeRef.code == care_plan.default_service_type_code,
                    PayerServiceCodeRef.state_code == client.service_state,
                    PayerServiceCodeRef.payer_type == client.primary_payer_type,
                )
            )
        ).scalar_one_or_none() is not None
    blockers = []
    if not code_known:
        blockers.append("unknown_service_code")
    if conflicts:
        blockers.append("overlapping_occurrences")
    counts = {
        state: sum(item["state"] == state for item in items)
        for state in ("new", "existing", "cancelled", "duration_changed", "conflict")
    }
    token = hash_request(
        {
            "plan_id": str(care_plan.id),
            "plan_updated_at": care_plan.updated_at.isoformat(),
            "client_id": str(client.id),
            "service_state": client.service_state,
            "payer_type": client.primary_payer_type,
            "rule": care_plan.visit_frequency_rule,
            "effective_start": care_plan.effective_start.isoformat(),
            "effective_end": (
                care_plan.effective_end.isoformat() if care_plan.effective_end else None
            ),
            "service_type_code": care_plan.default_service_type_code,
            "tasks": care_plan.authorized_tasks,
            "window": [window.start.isoformat(), window.end.isoformat()],
            "duration_minutes": duration_minutes,
            "existing": [
                {
                    "id": str(visit.id),
                    "start": visit.scheduled_start.isoformat(),
                    "end": visit.scheduled_end.isoformat(),
                    "status": visit.status.value,
                    "updated_at": visit.updated_at.isoformat(),
                }
                for visit in [*existing, *other_plan_visits]
            ],
            "items": items,
            "blockers": blockers,
        }
    )
    return {
        "care_plan_id": str(care_plan.id),
        "window_start": window.start,
        "window_end": window.end,
        "duration_minutes": duration_minutes,
        "snapshot_token": token,
        "items": items,
        "counts": counts,
        "blockers": blockers,
        "timezone": zone.key,
    }


async def preview_generation(
    session: AsyncSession,
    *,
    principal: Principal,
    care_plan: CarePlan,
    window: GenerationWindow,
    duration_minutes: int,
) -> dict[str, Any]:
    if principal.role not in {
        Role.owner_admin,
        Role.scheduler,
        Role.clinical_supervisor,
        Role.auditor,
    }:
        raise PermissionDeniedError("Visit generation preview is not permitted")
    if care_plan.agency_id != principal.agency_id:
        raise NotFoundError("Care plan not found")
    client = await session.get(Client, care_plan.client_id)
    if client is None or client.agency_id != principal.agency_id:
        raise NotFoundError("Care plan client not found")
    result = await _generation_preview(session, care_plan, client, window, duration_minutes)
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.visit_generation_previewed,
        entity_type="care_plan",
        entity_id=care_plan.id,
        after_state={"counts": result["counts"], "blockers": result["blockers"]},
    )
    return result


async def generate_visits(
    session: AsyncSession,
    *,
    principal: Principal,
    care_plan: CarePlan,
    window: GenerationWindow,
    duration_minutes: int,
    preview_token: str | None = None,
) -> list[ScheduledVisit]:
    """Materialize `scheduled_visit` rows from a care plan's recurrence rule.

    Visits inherit the plan's service code and the client's state and payer type at
    generation time. That denormalization is deliberate — see `ScheduledVisit`'s docstring.
    """
    # Serialize generation for this plan through the tenant-scoped transaction.
    # A second request cannot inspect existing visits until the first has committed.
    locked_plan = (
        await session.execute(
            select(CarePlan)
            .where(CarePlan.id == care_plan.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if locked_plan is None or locked_plan.agency_id != principal.agency_id:
        raise NotFoundError("Care plan not found")
    care_plan = locked_plan

    # Share the client lock with recurring assignment review across care plans.
    client = (
        await session.execute(
            select(Client)
            .where(Client.id == care_plan.client_id, Client.agency_id == principal.agency_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if client is None:
        raise NotFoundError("Care plan references a client that does not exist")

    # Validate the service-code triple before inserting. `scheduled_visit` has a composite
    # foreign key into `payer_service_code_ref`, so an unconfigured code would otherwise
    # surface as a database integrity error and a 500 — when it is really a correctable
    # configuration problem the scheduler should be told about plainly.
    if care_plan.default_service_type_code is not None:
        known_code = (
            await session.execute(
                select(PayerServiceCodeRef.code).where(
                    PayerServiceCodeRef.code == care_plan.default_service_type_code,
                    PayerServiceCodeRef.state_code == client.service_state,
                    PayerServiceCodeRef.payer_type == client.primary_payer_type,
                )
            )
        ).scalar_one_or_none()
        if known_code is None:
            raise ValidationError(
                f"Service code {care_plan.default_service_type_code!r} is not configured for "
                f"{client.primary_payer_type} in {client.service_state}",
                details={
                    "service_type_code": care_plan.default_service_type_code,
                    "state": client.service_state,
                    "payer_type": client.primary_payer_type,
                    "remediation": (
                        "Add the code to payer_service_code_ref for this state and payer "
                        "type. Codes and rates vary by state and waiver program "
                        "(06_Compliance_and_Regulatory_Requirements.md Section 4)."
                    ),
                },
            )

    preview = await _generation_preview(session, care_plan, client, window, duration_minutes)
    if preview["timezone"] != "UTC" and preview_token is None:
        raise ConflictError("Local-time visit generation requires a reviewed preview")
    if preview_token is not None and preview_token != preview["snapshot_token"]:
        raise ConflictError("Visit generation preview changed; review the current schedule again")
    if preview["blockers"]:
        raise ConflictError("Overlapping occurrences block visit generation; review the schedule")

    created: list[ScheduledVisit] = []
    for item in preview["items"]:
        if item["state"] != "new":
            continue
        start = datetime.fromisoformat(item["start"])
        visit = ScheduledVisit(
            agency_id=care_plan.agency_id,
            care_plan_id=care_plan.id,
            scheduled_start=start,
            scheduled_end=start + timedelta(minutes=duration_minutes),
            status=VisitStatus.open,
            service_type_code=care_plan.default_service_type_code,
            service_state=client.service_state,
            payer_type=client.primary_payer_type,
            required_tasks=care_plan.authorized_tasks,
        )
        session.add(visit)
        created.append(visit)

    await session.flush()
    await record_audit(
        session,
        principal=principal,
        agency_id=care_plan.agency_id,
        action=AuditAction.visits_generated,
        entity_type="care_plan",
        entity_id=care_plan.id,
        after_state={
            "generated_count": len(created),
            "preview_confirmed": preview_token is not None,
            "preview_counts": preview["counts"],
            "window": [window.start.isoformat(), window.end.isoformat()],
        },
    )
    return created


async def _lock_visit(
    session: AsyncSession, *, visit: ScheduledVisit, principal: Principal
) -> ScheduledVisit:
    """Serialize visit state changes and re-check caregiver access after acquiring the lock."""
    locked = (
        await session.execute(
            select(ScheduledVisit)
            .where(ScheduledVisit.id == visit.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if locked is None or locked.agency_id != principal.agency_id:
        raise NotFoundError("Visit not found")
    if principal.role is Role.caregiver and (
        principal.caregiver_id is None or locked.caregiver_id != principal.caregiver_id
    ):
        raise PermissionDeniedError("You can only access visits assigned to you")
    return locked


async def confirm_assignment(
    session: AsyncSession,
    *,
    principal: Principal,
    visit: ScheduledVisit,
    expected_updated_at: datetime,
) -> ScheduledVisit:
    """Record the assigned caregiver's acknowledgment of the current visit revision."""
    if principal.role is not Role.caregiver:
        raise PermissionDeniedError("Only the assigned caregiver can confirm a visit")
    visit = await _lock_visit(session, visit=visit, principal=principal)
    if visit.updated_at != expected_updated_at:
        raise ConflictError("The assignment has changed. Refresh your schedule.")
    if visit.status is VisitStatus.confirmed:
        return visit
    if visit.status is not VisitStatus.assigned or visit.scheduled_end <= datetime.now(UTC):
        raise ConflictError("This visit cannot be confirmed")
    visit.status = VisitStatus.confirmed
    await session.flush()
    await record_audit(
        session,
        principal=principal,
        agency_id=visit.agency_id,
        action=AuditAction.visit_confirmed,
        entity_type="scheduled_visit",
        entity_id=visit.id,
        before_state={"status": "assigned"},
        after_state={"status": "confirmed", "caregiver_id": str(visit.caregiver_id)},
    )
    return visit


async def find_overlapping_visit(
    session: AsyncSession, *, caregiver_id: uuid.UUID, visit: ScheduledVisit
) -> uuid.UUID | None:
    """Find a conflicting visit using the same rule as assignment and matching."""
    return (
        (
            await session.execute(
                select(ScheduledVisit.id)
                .where(
                    ScheduledVisit.caregiver_id == caregiver_id,
                    ScheduledVisit.id != visit.id,
                    ScheduledVisit.status.notin_([VisitStatus.cancelled, VisitStatus.missed]),
                    ScheduledVisit.scheduled_start < visit.scheduled_end,
                    ScheduledVisit.scheduled_end > visit.scheduled_start,
                )
                .order_by(ScheduledVisit.scheduled_start, ScheduledVisit.id)
                .limit(1)
            )
        )
        .scalars()
        .first()
    )


async def assign_caregiver(
    session: AsyncSession,
    *,
    principal: Principal,
    visit: ScheduledVisit,
    caregiver: Caregiver,
    expected_unassigned: bool = False,
    expected_caregiver_id: uuid.UUID | None = None,
    replacement_reason: str | None = None,
) -> ScheduledVisit:
    """Assign a caregiver to a visit, after the compliance gates pass."""
    # Lock visit first, then caregiver. Concurrent assignments of distinct visits to the
    # same caregiver must share a lock before checking overlap.
    visit = await _lock_visit(session, visit=visit, principal=principal)
    if expected_unassigned and visit.caregiver_id not in {None, caregiver.id}:
        raise ConflictError("This visit has already been assigned. Refresh the schedule.")
    if expected_caregiver_id is not None and visit.caregiver_id != expected_caregiver_id:
        raise ConflictError("The assigned caregiver has changed. Refresh the schedule.")
    replacing = visit.caregiver_id is not None and visit.caregiver_id != caregiver.id
    if replacing:
        if expected_caregiver_id is None or not (replacement_reason or "").strip():
            raise ConflictError("Replacement requires the current caregiver and a reason")
        if visit.scheduled_start <= datetime.now(UTC):
            raise ConflictError("An already-started visit cannot be reassigned here")
        evv_id = (
            await session.execute(
                select(EVVRecord.id).where(EVVRecord.scheduled_visit_id == visit.id)
            )
        ).scalar_one_or_none()
        if evv_id is not None:
            raise ConflictError("A visit with recorded EVV cannot be reassigned")
    locked_caregiver = (
        await session.execute(
            select(Caregiver)
            .where(Caregiver.id == caregiver.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if locked_caregiver is None or locked_caregiver.agency_id != principal.agency_id:
        raise NotFoundError("Caregiver not found")
    caregiver = locked_caregiver
    if visit.status not in {VisitStatus.open, VisitStatus.assigned, VisitStatus.confirmed}:
        raise ConflictError(
            "Cannot assign a caregiver to a visit in this status",
            details={"status": visit.status.value},
        )
    await assert_assignable(session, caregiver=caregiver, visit=visit)

    # A replay must not downgrade a confirmed visit or write another audit entry.
    if visit.caregiver_id == caregiver.id and visit.status in {
        VisitStatus.assigned,
        VisitStatus.confirmed,
    }:
        return visit

    # Double-booking check. A caregiver physically cannot be in two homes at once, and a
    # schedule that claims otherwise produces two EVV records the state will reject.
    overlapping = await find_overlapping_visit(session, caregiver_id=caregiver.id, visit=visit)
    if overlapping is not None:
        raise ConflictError(
            "Caregiver is already assigned to an overlapping visit",
            details={"conflicting_visit_id": str(overlapping)},
        )

    previous_caregiver = visit.caregiver_id
    before = {
        "caregiver_id": str(visit.caregiver_id) if visit.caregiver_id else None,
        "status": visit.status.value,
        "scheduled_start": visit.scheduled_start.isoformat(),
        "scheduled_end": visit.scheduled_end.isoformat(),
    }
    visit.caregiver_id = caregiver.id
    visit.status = VisitStatus.assigned
    await session.flush()

    assignment_audit = await record_audit(
        session,
        principal=principal,
        agency_id=visit.agency_id,
        action=AuditAction.visit_assigned,
        entity_type="scheduled_visit",
        entity_id=visit.id,
        before_state=before,
        after_state={
            "caregiver_id": str(caregiver.id),
            "status": visit.status.value,
            **(
                {"replacement_reason": replacement_reason.strip()}
                if replacing and replacement_reason
                else {}
            ),
        },
    )
    if replacing and previous_caregiver is not None:
        await schedule_notices.issue(
            session,
            principal=principal,
            caregiver_id=previous_caregiver,
            visit_id=visit.id,
            start=visit.scheduled_start,
            end=visit.scheduled_end,
            kind="assignment_replaced",
            source_audit_id=assignment_audit.id,
        )
    return visit


# --------------------------------------------------------------------------------------
# Clock in / out and EVV transmission
# --------------------------------------------------------------------------------------


async def clock_in(
    session: AsyncSession,
    *,
    principal: Principal,
    visit: ScheduledVisit,
    timestamp: datetime,
    capture_method: CaptureMethod,
    lat: float | None = None,
    lng: float | None = None,
    client_local_uuid: str | None = None,
    assignment_epoch: int | None = None,
) -> EVVRecord:
    """Record a clock-in, creating the visit's EVV record.

    Clock-in is never refused for a compliance reason. `02_Product_Requirements_Document.md`
    US-1.4.3 and the availability NFR treat this as a legally time-sensitive action, and
    `05_API_Specification.md` Section 9 exempts it even from rate limiting. A caregiver
    standing in a client's home must always be able to record that they are there; problems
    with the visit surface as compliance exceptions afterwards, not as a blocked clock-in.
    """
    visit = await _lock_visit(session, visit=visit, principal=principal)
    await require_current_epoch(
        session, visit=visit, principal=principal, captured_epoch=assignment_epoch
    )
    if visit.status is VisitStatus.cancelled:
        raise ConflictError("Cancelled visit; preserve offline evidence for office review")
    if visit.caregiver_id is None:
        raise ConflictError("Cannot clock in to a visit with no assigned caregiver")

    existing = (
        await session.execute(select(EVVRecord).where(EVVRecord.scheduled_visit_id == visit.id))
    ).scalar_one_or_none()

    if existing is not None:
        # The mobile app replays queued actions on reconnect. A replay carrying the same
        # locally-generated UUID is the same clock-in, not a second one.
        if client_local_uuid and existing.client_local_uuid == client_local_uuid:
            return existing
        raise ConflictError(
            "This visit already has a clock-in recorded",
            details={"evv_record_id": str(existing.id)},
        )

    record = EVVRecord(
        agency_id=visit.agency_id,
        scheduled_visit_id=visit.id,
        clock_in_time=timestamp,
        clock_in_lat=lat,
        clock_in_lng=lng,
        capture_method=capture_method,
        transmission_status=TransmissionStatus.pending,
        client_local_uuid=client_local_uuid,
    )
    session.add(record)
    visit.status = VisitStatus.in_progress
    await session.flush()

    await record_audit(
        session,
        principal=principal,
        agency_id=visit.agency_id,
        action=AuditAction.visit_clock_in,
        entity_type="evv_record",
        entity_id=record.id,
        after_state={
            "visit_id": str(visit.id),
            "clock_in_time": timestamp.isoformat(),
            "capture_method": capture_method.value,
        },
    )
    return record


async def clock_out(
    session: AsyncSession,
    *,
    principal: Principal,
    visit: ScheduledVisit,
    timestamp: datetime,
    lat: float | None = None,
    lng: float | None = None,
    client_local_uuid: str | None = None,
    assignment_epoch: int | None = None,
) -> EVVRecord:
    """Record a clock-out and mark the visit complete.

    Transmission is deliberately *not* done here. It is a network call to a third party and
    must not sit between the caregiver and a completed clock-out — see
    :func:`transmit_evv_record`, which the queue worker drives.
    """
    visit = await _lock_visit(session, visit=visit, principal=principal)
    await require_current_epoch(
        session, visit=visit, principal=principal, captured_epoch=assignment_epoch
    )
    record = (
        await session.execute(select(EVVRecord).where(EVVRecord.scheduled_visit_id == visit.id))
    ).scalar_one_or_none()
    if record is None:
        raise ConflictError("Cannot clock out of a visit with no recorded clock-in")

    if record.clock_out_time is not None:
        if client_local_uuid and record.client_local_uuid == client_local_uuid:
            return record
        raise ConflictError(
            "This visit already has a clock-out recorded",
            details={"evv_record_id": str(record.id)},
        )
    if record.clock_in_time and timestamp < record.clock_in_time:
        raise ConflictError("Clock-out time precedes clock-in time")

    record.clock_out_time = timestamp
    record.clock_out_lat = lat
    record.clock_out_lng = lng
    visit.status = VisitStatus.completed
    await session.flush()

    await record_audit(
        session,
        principal=principal,
        agency_id=visit.agency_id,
        action=AuditAction.visit_clock_out,
        entity_type="evv_record",
        entity_id=record.id,
        after_state={"visit_id": str(visit.id), "clock_out_time": timestamp.isoformat()},
    )
    return record


async def build_evv_payload(
    session: AsyncSession, *, visit: ScheduledVisit, record: EVVRecord
) -> EVVPayload:
    """Assemble the six federally required elements for transmission."""
    care_plan = await session.get(CarePlan, visit.care_plan_id)
    if care_plan is None:
        raise NotFoundError("Visit references a care plan that does not exist")
    client = await session.get(Client, care_plan.client_id)
    caregiver = await session.get(Caregiver, visit.caregiver_id) if visit.caregiver_id else None
    if client is None or caregiver is None:
        raise NotFoundError("Visit is missing its client or caregiver record")

    if record.clock_in_time is None or record.clock_out_time is None:
        raise ConflictError("EVV record is incomplete; both clock-in and clock-out are required")

    # Element 4 — location. Coordinates where we have them; otherwise the documented reason
    # they are absent, which is what makes a telephony capture a compliant record rather
    # than an incomplete one.
    if record.clock_in_lat is not None and record.clock_in_lng is not None:
        location = {
            "coordinates": {
                "lat": float(record.clock_in_lat),
                "lng": float(record.clock_in_lng),
            },
            "capture_method": record.capture_method.value,
        }
    else:
        location = {
            "absence_reason": (
                "telephony_capture"
                if record.capture_method is CaptureMethod.telephony
                else "manual_exception"
            ),
            "capture_method": record.capture_method.value,
        }

    return EVVPayload(
        visit_id=visit.id,
        agency_id=visit.agency_id,
        state_code=(visit.service_state or client.service_state),
        service_type_code=visit.service_type_code or "",
        client_id=client.id,
        client_name=client.legal_name,
        service_date=record.clock_in_time.date().isoformat(),
        location=location,
        caregiver_id=caregiver.id,
        caregiver_name=caregiver.legal_name,
        service_start=record.clock_in_time,
        service_end=record.clock_out_time,
        capture_method=record.capture_method.value,
    )


async def transmit_evv_record(
    session: AsyncSession,
    *,
    principal: Principal | None,
    visit: ScheduledVisit,
    record: EVVRecord,
) -> EVVRecord:
    """Transmit one EVV record to the state aggregator and record the outcome.

    Called by the transmission worker, not by the clock-out request path. Failures are
    recorded rather than raised: a transient aggregator outage must leave a retryable row,
    not lose the visit.
    """
    payload = await build_evv_payload(session, visit=visit, record=record)
    adapter = await registry.resolve_for_state(session, payload.state_code)

    result = await adapter.submit(payload)

    record.transmission_attempts += 1
    record.last_transmission_at = datetime.now(UTC)
    record.aggregator_key = adapter.adapter_key
    record.aggregator_response_payload = result.raw_response
    # Written once, at transmission time: this is what the state saw, and it must not drift
    # as the underlying rows change.
    if record.six_element_snapshot is None:
        record.six_element_snapshot = payload.as_canonical_snapshot()

    if result.outcome is TransmissionOutcome.accepted:
        record.transmission_status = TransmissionStatus.acknowledged
        action = AuditAction.evv_acknowledged
    elif result.outcome is TransmissionOutcome.submitted:
        record.transmission_status = TransmissionStatus.transmitted
        action = AuditAction.evv_transmitted
    elif result.outcome is TransmissionOutcome.rejected:
        record.transmission_status = TransmissionStatus.rejected
        action = AuditAction.evv_rejected
    else:
        # Transient: leave the status alone so the worker picks it up again.
        action = AuditAction.evv_transmitted

    await session.flush()
    await record_audit(
        session,
        principal=principal,
        agency_id=visit.agency_id,
        action=action,
        entity_type="evv_record",
        entity_id=record.id,
        after_state={
            "transmission_status": record.transmission_status.value,
            "outcome": result.outcome.value,
            "attempts": record.transmission_attempts,
            "aggregator": adapter.adapter_key,
        },
    )
    return record


# --------------------------------------------------------------------------------------
# Compliance evaluation
# --------------------------------------------------------------------------------------


async def build_visit_rule_context(
    session: AsyncSession, *, visit: ScheduledVisit
) -> dict[str, Any]:
    """Flatten a visit and its related rows into the dict the rules engine consumes."""
    record = (
        await session.execute(select(EVVRecord).where(EVVRecord.scheduled_visit_id == visit.id))
    ).scalar_one_or_none()
    care_plan = await session.get(CarePlan, visit.care_plan_id)
    client = await session.get(Client, care_plan.client_id) if care_plan else None
    caregiver = await session.get(Caregiver, visit.caregiver_id) if visit.caregiver_id else None

    credentials: Sequence[Credential] = ()
    if caregiver is not None:
        credentials = (
            (
                await session.execute(
                    select(Credential).where(Credential.caregiver_id == caregiver.id)
                )
            )
            .scalars()
            .all()
        )

    return {
        "entity_id": visit.id,
        "visit_status": visit.status.value,
        "service_type_code": visit.service_type_code,
        "payer_type": visit.payer_type,
        "service_date": visit.scheduled_start.date(),
        "clock_in_time": record.clock_in_time if record else None,
        "clock_out_time": record.clock_out_time if record else None,
        "clock_in_lat": float(record.clock_in_lat) if record and record.clock_in_lat else None,
        "clock_in_lng": float(record.clock_in_lng) if record and record.clock_in_lng else None,
        "capture_method": record.capture_method.value if record else None,
        "transmission_status": record.transmission_status.value if record else None,
        "aggregator_response": record.aggregator_response_payload if record else None,
        "client_lat": float(client.geo_lat) if client and client.geo_lat else None,
        "client_lng": float(client.geo_lng) if client and client.geo_lng else None,
        "exclusion_check_status": (
            caregiver.exclusion_check_status.value
            if caregiver
            else ExclusionCheckStatus.not_run.value
        ),
        "caregiver_credentials": [
            {"credential_type": c.credential_type, "expiration_date": c.expiration_date}
            for c in credentials
        ],
    }


async def raise_evv_volume_anomaly(
    session: AsyncSession,
    *,
    principal: Principal,
    caregiver_id: uuid.UUID,
    agency_id: uuid.UUID,
    visit_id: uuid.UUID,
) -> None:
    """Open (or refresh) a compliance exception for anomalous EVV volume.

    `05_API_Specification.md` Section 9 exempts clock-in and clock-out from throttling and
    asks for abuse-detection heuristics instead. A metric and a log line are not enough: the
    scheduler's default view is the exception queue (`09_UX_Design_and_User_Flows.md`
    principle 3), and an anomaly that never appears there is one nobody works.

    Never refuses the clock action. Deduped to one open exception per caregiver so a sustained
    flood does not bury the queue.
    """
    # From the limiter's live policy, not from settings. The two are built from the same
    # value at startup and are not the same object afterwards — the limiter is what actually
    # decided this request was anomalous, and an exception quoting a different number from
    # the log line it accompanies sends whoever is working the queue looking for a second
    # threshold that does not exist.
    ceiling = get_rate_limiter().policy.evv_anomaly_per_minute
    caregiver = await session.get(Caregiver, caregiver_id)
    who = caregiver.legal_name if caregiver is not None else str(caregiver_id)
    message = (
        f"{who} exceeded {ceiling} EVV clock actions in one minute — volume no caregiver "
        "reaches by working a real schedule"
    )
    details = {
        "visit_id": str(visit_id),
        "per_minute_ceiling": ceiling,
        "remediation": (
            "Confirm the caregiver is not sharing credentials, replaying a stuck outbox in a "
            "tight loop, or being impersonated. Clock-in and clock-out were not refused — "
            "Section 9 forbids throttling them — so the EVV records still need review."
        ),
    }

    open_exception = (
        await session.execute(
            select(ComplianceException).where(
                ComplianceException.rule_key == ANOMALOUS_VOLUME_RULE,
                ComplianceException.entity_type == "caregiver",
                ComplianceException.entity_id == caregiver_id,
                ComplianceException.resolved_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    if open_exception is not None:
        open_exception.message = message
        open_exception.details = details
        return

    session.add(
        ComplianceException(
            agency_id=agency_id,
            rule_key=ANOMALOUS_VOLUME_RULE,
            severity=Severity.warning.value,
            entity_type="caregiver",
            entity_id=caregiver_id,
            message=message,
            details=details,
        )
    )
    await record_audit(
        session,
        principal=principal,
        agency_id=agency_id,
        action=AuditAction.compliance_exception_raised,
        entity_type="caregiver",
        entity_id=caregiver_id,
        after_state={
            "rule_key": ANOMALOUS_VOLUME_RULE,
            "severity": Severity.warning.value,
            "visit_id": str(visit_id),
        },
    )


async def evaluate_visit_compliance(
    session: AsyncSession,
    *,
    principal: Principal | None,
    visit: ScheduledVisit,
) -> list[Finding]:
    """Run the visit rule set and reconcile the results into `compliance_exception`.

    Reconciles rather than appends: findings that no longer fire are resolved, so the
    exception queue reflects current state. `09_UX_Design_and_User_Flows.md` principle 3
    puts exception queues in front of schedulers as their default view — a queue that only
    ever grows is one they stop reading.
    """
    context = await build_visit_rule_context(session, visit=visit)
    findings = rules_engine.evaluate("visit", context)
    found_keys = {f.rule_key for f in findings}

    open_exceptions = (
        (
            await session.execute(
                select(ComplianceException).where(
                    ComplianceException.entity_type == "visit",
                    ComplianceException.entity_id == visit.id,
                    ComplianceException.resolved_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    open_by_key = {e.rule_key: e for e in open_exceptions}

    now = datetime.now(UTC)
    for existing in open_exceptions:
        if existing.rule_key not in found_keys:
            existing.resolved_at = now

    for finding in findings:
        if finding.rule_key in open_by_key:
            existing = open_by_key[finding.rule_key]
            existing.severity = finding.severity.value
            existing.message = finding.message
            existing.details = finding.details
            continue
        session.add(
            ComplianceException(
                agency_id=visit.agency_id,
                rule_key=finding.rule_key,
                severity=finding.severity.value,
                entity_type="visit",
                entity_id=visit.id,
                message=finding.message,
                details=finding.details,
            )
        )

    await session.flush()

    if findings and principal is not None:
        await record_audit(
            session,
            principal=principal,
            agency_id=visit.agency_id,
            action=AuditAction.compliance_exception_raised,
            entity_type="scheduled_visit",
            entity_id=visit.id,
            after_state={
                "findings": [
                    {"rule_key": f.rule_key, "severity": f.severity.value} for f in findings
                ]
            },
        )
    return findings


def critical_findings(findings: Sequence[Finding]) -> list[Finding]:
    return [f for f in findings if f.severity is Severity.critical]


__all__ = [
    "ANOMALOUS_VOLUME_RULE",
    "GenerationWindow",
    "assert_assignable",
    "assign_caregiver",
    "build_evv_payload",
    "build_visit_rule_context",
    "clock_in",
    "clock_out",
    "critical_findings",
    "raise_evv_volume_anomaly",
    "evaluate_visit_compliance",
    "generate_visits",
    "transmit_evv_record",
]
