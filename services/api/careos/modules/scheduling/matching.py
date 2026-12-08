"""Caregiver-to-shift matching and gap-fill suggestions (US-1.4.2, US-1.4.4).

Two rules shape this module.

**A suggestion must be actionable.** A caregiver who would be refused by
`assert_assignable` — uncleared exclusion check, expired credential, terminated — is excluded
from the results entirely rather than ranked low. Showing a scheduler a name they cannot
actually use, during a live gap-fill under time pressure, is worse than showing nothing:
`09_UX_Design_and_User_Flows.md` Flow A has them acting on these in one tap.

**A suggestion must explain itself.** `09_UX...` principle 4 requires every AI suggestion to
show its reasoning inline. Each result carries the factors behind its score and, where
relevant, the constraint that held it back.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.core.errors import ComplianceGateError, NotFoundError
from careos.integrations.routing.base import GeoPoint, RoutingAdapter
from careos.integrations.routing.registry import get_routing_adapter
from careos.modules.credentialing.models import Caregiver, Credential, EmploymentStatus
from careos.modules.recruiting.ranking import Score, shift_scorer
from careos.modules.scheduling.availability import availability_for
from careos.modules.scheduling.models import CarePlan, Client, ScheduledVisit, VisitStatus
from careos.modules.scheduling.service import (
    assert_assignable,
    credential_covers_visit,
    required_credential_types,
)

#: Weekly hours beyond which assigning another visit risks overtime. A default, not a legal
#: constant: `06_Compliance_and_Regulatory_Requirements.md` Section 5 notes wage-and-hour
#: rules for home-care workers vary by jurisdiction, so this belongs in agency configuration
#: before it is relied on for pay decisions.
DEFAULT_OVERTIME_THRESHOLD_HOURS = 40.0


@dataclass(slots=True)
class CaregiverSuggestion:
    caregiver_id: uuid.UUID
    caregiver_name: str
    score: float
    factors: list[dict[str, Any]]
    #: Non-blocking cautions, including unknown availability and estimated workload.
    warnings: list[str]

    def as_payload(self) -> dict[str, Any]:
        return {
            "caregiver_id": str(self.caregiver_id),
            "caregiver_name": self.caregiver_name,
            "score": self.score,
            "factors": self.factors,
            "warnings": self.warnings,
        }


@dataclass(slots=True)
class _CaregiverContext:
    caregiver: Caregiver
    has_conflict: bool
    projected_week_hours: float
    prior_visits_with_client: int
    valid_credentials: set[str]
    distance_miles: float | None
    travel_minutes: float | None


def _week_start(at: datetime) -> datetime:
    day = at.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return day - timedelta(days=day.weekday())


async def _projected_week_hours(
    session: AsyncSession, caregiver_id: uuid.UUID, visit: ScheduledVisit
) -> float:
    """Highest projected scheduled hours in a UTC Monday-Sunday week touched by the visit.

    This is a planning estimate, not a payroll or statutory overtime calculation.
    Clip each interval to its week, and exclude the proposed visit from existing hours.
    """
    week = _week_start(visit.scheduled_start)
    highest = 0.0
    while week < visit.scheduled_end:
        end = week + timedelta(days=7)
        total = (
            await session.execute(
                select(
                    func.coalesce(
                        func.sum(
                            func.extract(
                                "epoch",
                                func.least(ScheduledVisit.scheduled_end, end)
                                - func.greatest(ScheduledVisit.scheduled_start, week),
                            )
                        ),
                        0,
                    )
                ).where(
                    ScheduledVisit.caregiver_id == caregiver_id,
                    ScheduledVisit.id != visit.id,
                    ScheduledVisit.status.notin_([VisitStatus.cancelled, VisitStatus.missed]),
                    ScheduledVisit.scheduled_start < end,
                    ScheduledVisit.scheduled_end > week,
                )
            )
        ).scalar_one()
        proposed = min(visit.scheduled_end, end) - max(visit.scheduled_start, week)
        highest = max(highest, (float(total) + proposed.total_seconds()) / 3600.0)
        week = end
    return highest


async def _build_context(
    session: AsyncSession,
    *,
    caregiver: Caregiver,
    visit: ScheduledVisit,
    client: Client,
    routing: RoutingAdapter,
) -> _CaregiverContext:
    conflict = (
        (
            await session.execute(
                select(ScheduledVisit.id).where(
                    ScheduledVisit.caregiver_id == caregiver.id,
                    ScheduledVisit.id != visit.id,
                    ScheduledVisit.status.notin_([VisitStatus.cancelled, VisitStatus.missed]),
                    ScheduledVisit.scheduled_start < visit.scheduled_end,
                    ScheduledVisit.scheduled_end > visit.scheduled_start,
                )
            )
        )
        .scalars()
        .first()
    )

    prior = (
        await session.execute(
            select(func.count())
            .select_from(ScheduledVisit)
            .join(CarePlan, CarePlan.id == ScheduledVisit.care_plan_id)
            .where(
                ScheduledVisit.caregiver_id == caregiver.id,
                CarePlan.client_id == client.id,
                ScheduledVisit.status == VisitStatus.completed,
                ScheduledVisit.scheduled_end <= visit.scheduled_start,
            )
        )
    ).scalar_one()

    credentials = (
        (await session.execute(select(Credential).where(Credential.caregiver_id == caregiver.id)))
        .scalars()
        .all()
    )
    valid = {c.credential_type.upper() for c in credentials if credential_covers_visit(c, visit)}

    # Distance needs both endpoints geocoded. Either may be missing — a caregiver may not
    # have supplied an address, and a client record may not be geocoded yet — in which case
    # proximity is simply not a factor rather than a zero.
    caregiver_lat, caregiver_lng = caregiver.geo_lat, caregiver.geo_lng
    client_lat, client_lng = client.geo_lat, client.geo_lng
    distance = None
    travel_minutes = None
    if (
        caregiver_lat is not None
        and caregiver_lng is not None
        and client_lat is not None
        and client_lng is not None
    ):
        estimate = await routing.estimate(
            GeoPoint(float(caregiver_lat), float(caregiver_lng)),
            GeoPoint(float(client_lat), float(client_lng)),
        )
        distance = estimate.miles
        travel_minutes = estimate.minutes

    return _CaregiverContext(
        caregiver=caregiver,
        has_conflict=conflict is not None,
        projected_week_hours=await _projected_week_hours(session, caregiver.id, visit),
        prior_visits_with_client=prior,
        valid_credentials=valid,
        distance_miles=distance,
        travel_minutes=travel_minutes,
    )


async def _adjacent_travel_warnings(
    session: AsyncSession,
    *,
    caregiver: Caregiver,
    visit: ScheduledVisit,
    client: Client,
    routing: RoutingAdapter,
) -> list[str]:
    """Check transfers to nearby booked visits, without claiming actual availability.

    A 24-hour horizon bounds the lookup. Estimates are advisory; real travel and breaks
    must be confirmed by the scheduler.
    """
    warnings: list[str] = []
    base = (
        select(ScheduledVisit, Client)
        .join(CarePlan, CarePlan.id == ScheduledVisit.care_plan_id)
        .join(Client, Client.id == CarePlan.client_id)
        .where(
            ScheduledVisit.caregiver_id == caregiver.id,
            ScheduledVisit.id != visit.id,
            ScheduledVisit.status.in_(
                (
                    VisitStatus.assigned,
                    VisitStatus.confirmed,
                    VisitStatus.in_progress,
                    VisitStatus.completed,
                )
            ),
        )
    )
    previous = (
        await session.execute(
            base.where(
                ScheduledVisit.scheduled_end <= visit.scheduled_start,
                ScheduledVisit.scheduled_end >= visit.scheduled_start - timedelta(days=1),
            )
            .order_by(ScheduledVisit.scheduled_end.desc(), ScheduledVisit.id)
            .limit(1)
        )
    ).first()
    following = (
        await session.execute(
            base.where(
                ScheduledVisit.scheduled_start >= visit.scheduled_end,
                ScheduledVisit.scheduled_start <= visit.scheduled_end + timedelta(days=1),
            )
            .order_by(ScheduledVisit.scheduled_start, ScheduledVisit.id)
            .limit(1)
        )
    ).first()
    for direction, row in (("preceding", previous), ("following", following)):
        if row is None:
            continue
        other, other_client = row
        if other_client.id == client.id:
            continue
        origin, destination = (
            (other_client, client) if direction == "preceding" else (client, other_client)
        )
        if (
            origin.geo_lat is None
            or origin.geo_lng is None
            or destination.geo_lat is None
            or destination.geo_lng is None
        ):
            warnings.append(f"Travel to or from the {direction} visit cannot be estimated.")
            continue
        estimate = await routing.estimate(
            GeoPoint(float(origin.geo_lat), float(origin.geo_lng)),
            GeoPoint(float(destination.geo_lat), float(destination.geo_lng)),
        )
        gap = (
            visit.scheduled_start - other.scheduled_end
            if direction == "preceding"
            else other.scheduled_start - visit.scheduled_end
        ).total_seconds() / 60
        if estimate.minutes > gap:
            basis = "Approximate travel" if estimate.is_estimate else "Estimated route"
            warnings.append(
                f"{basis} for the {direction} visit is {estimate.minutes:.0f} min; "
                f"only {gap:.0f} min is scheduled between visits. Confirm feasibility."
            )
    return warnings


def _build_shift_features(
    context: _CaregiverContext,
    *,
    required_credentials: list[str],
    overtime_threshold: float,
) -> dict[str, Any]:
    """Assemble allowlisted features for shift matching."""
    features: dict[str, Any] = {}

    if required_credentials:
        matched = sum(1 for c in required_credentials if c.upper() in context.valid_credentials)
        features["certification_match"] = matched / len(required_credentials)

    if context.distance_miles is not None:
        features["geo_proximity_miles"] = context.distance_miles

    features["continuity_of_care"] = 1.0 if context.prior_visits_with_client > 0 else 0.0

    projected = context.projected_week_hours
    features["overtime_headroom"] = 1.0 if projected <= overtime_threshold else 0.0
    return features


async def suggest_caregivers(
    session: AsyncSession,
    *,
    visit: ScheduledVisit,
    limit: int = 10,
    overtime_threshold: float = DEFAULT_OVERTIME_THRESHOLD_HOURS,
    routing: RoutingAdapter | None = None,
) -> list[CaregiverSuggestion]:
    """Rank caregivers who could actually take this visit.

    Candidates failing configured assignment gates are omitted. Availability and
    travel still require scheduler confirmation.
    """
    if visit.status not in {VisitStatus.open, VisitStatus.assigned, VisitStatus.confirmed}:
        return []
    routing = routing or get_routing_adapter()

    care_plan = await session.get(CarePlan, visit.care_plan_id)
    if care_plan is None:
        raise NotFoundError("Visit references a care plan that does not exist")
    client = await session.get(Client, care_plan.client_id)
    if client is None:
        raise NotFoundError("Care plan references a client that does not exist")

    candidates = (
        (
            await session.execute(
                select(Caregiver).where(
                    Caregiver.employment_status.in_(
                        [EmploymentStatus.active, EmploymentStatus.onboarding]
                    )
                )
            )
        )
        .scalars()
        .all()
    )

    required = sorted(required_credential_types(visit))

    suggestions: list[CaregiverSuggestion] = []
    for caregiver in candidates:
        try:
            # The gate is the authority on who may be assigned. Reusing it here — rather
            # than reimplementing its conditions — is what keeps suggestions and assignment
            # from drifting apart as the rules change.
            await assert_assignable(session, caregiver=caregiver, visit=visit)
        except ComplianceGateError:
            continue

        context = await _build_context(
            session, caregiver=caregiver, visit=visit, client=client, routing=routing
        )
        if context.has_conflict:
            # Double-booking is refused at assignment, so never suggest it.
            continue

        features = _build_shift_features(
            context,
            required_credentials=required,
            overtime_threshold=overtime_threshold,
        )
        score: Score = shift_scorer.score(features)

        warnings = []
        if availability_for(caregiver, visit) == "unknown":
            warnings.append(
                "Availability is not recorded for the entire visit. "
                "Confirm with the caregiver before assignment."
            )
        if features.get("overtime_headroom") == 0.0:
            projected = context.projected_week_hours
            warnings.append(
                f"Projected scheduled time is {projected:.1f}h in a UTC calendar week, "
                f"above the {overtime_threshold:.0f}h overtime planning threshold. "
                "Verify actual hours."
            )
        if context.travel_minutes is not None and context.travel_minutes > 45:
            warnings.append(
                f"Estimated ~{context.travel_minutes:.0f} min travel "
                f"(~{context.distance_miles:.0f} mi) from recorded caregiver location. "
                "Confirm travel feasibility."
            )

        warnings.extend(
            await _adjacent_travel_warnings(
                session, caregiver=caregiver, visit=visit, client=client, routing=routing
            )
        )

        suggestions.append(
            CaregiverSuggestion(
                caregiver_id=caregiver.id,
                caregiver_name=caregiver.legal_name,
                score=score.value,
                factors=score.as_payload(),
                warnings=warnings,
            )
        )

    suggestions.sort(key=lambda s: (-s.score, str(s.caregiver_id)))
    return suggestions[:limit]


async def detect_gaps(session: AsyncSession, *, within_hours: int = 48) -> list[ScheduledVisit]:
    """Unassigned visits starting soon (US-1.4.4).

    Ordered soonest-first: `09_UX...` principle 3 makes the exception queue a scheduler's
    default view, and the most urgent gap is the one that should be at the top of it.
    """
    now = datetime.now(UTC)
    horizon = now + timedelta(hours=within_hours)
    return list(
        (
            await session.execute(
                select(ScheduledVisit)
                .where(
                    ScheduledVisit.status == VisitStatus.open,
                    ScheduledVisit.caregiver_id.is_(None),
                    ScheduledVisit.scheduled_start >= now,
                    ScheduledVisit.scheduled_start <= horizon,
                )
                .order_by(ScheduledVisit.scheduled_start)
            )
        )
        .scalars()
        .all()
    )
