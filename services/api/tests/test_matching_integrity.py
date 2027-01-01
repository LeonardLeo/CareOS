"""Matching must not treat missing qualifications or availability as positive evidence."""

from datetime import UTC, datetime, timedelta

import pytest

from careos.core.errors import ComplianceGateError
from careos.db.session import tenant_session
from careos.integrations.routing.base import GeoPoint, RoutingAdapter, TravelEstimate
from careos.modules.credentialing.models import Caregiver, Credential, VerificationStatus
from careos.modules.scheduling import matching, service
from careos.modules.scheduling.models import CarePlan, Client, ScheduledVisit, VisitStatus
from tests.conftest import TenantFixture, make_client_with_plan


async def test_required_credential_is_an_assignment_and_matching_gate(
    tenant_a: TenantFixture, reference_data: None
) -> None:
    _, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    async with tenant_session(tenant_a.agency_id) as session:
        caregiver = await session.get(Caregiver, tenant_a.caregiver_id)
        plan = await session.get(CarePlan, plan_id)
        assert caregiver is not None and plan is not None
        start = datetime.now(UTC) + timedelta(days=2)
        visit = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
            status=VisitStatus.open,
            required_tasks=[{"code": "personal_care", "required_credential": "hha"}],
        )
        session.add(visit)
        await session.flush()

        # The requirement comes from the visit snapshot, even if the plan no longer lists it.
        plan.authorized_tasks = []
        await session.flush()
        with pytest.raises(ComplianceGateError, match="lacks verified credentials"):
            await service.assign_caregiver(
                session, principal=tenant_a.principal(), visit=visit, caregiver=caregiver
            )
        assert not await matching.suggest_caregivers(session, visit=visit)

        credential = Credential(
            agency_id=tenant_a.agency_id,
            caregiver_id=caregiver.id,
            credential_type="HHA",
            verification_status=VerificationStatus.pending,
        )
        session.add(credential)
        await session.flush()
        assert not await matching.suggest_caregivers(session, visit=visit)

        credential.verification_status = VerificationStatus.verified
        credential.issue_date = start.date() + timedelta(days=1)
        await session.flush()
        assert not await matching.suggest_caregivers(session, visit=visit)

        credential.issue_date = start.date() - timedelta(days=1)
        await session.flush()
        suggestions = await matching.suggest_caregivers(session, visit=visit)
        assert [item.caregiver_id for item in suggestions] == [caregiver.id]
        assert any("Availability is not recorded" in w for w in suggestions[0].warnings)
        assert all(f["factor"] != "availability_overlap" for f in suggestions[0].factors)
        await service.assign_caregiver(
            session, principal=tenant_a.principal(), visit=visit, caregiver=caregiver
        )
        assert visit.caregiver_id == caregiver.id


def test_credential_must_cover_overnight_visit() -> None:
    start = datetime(2026, 12, 8, 23, tzinfo=UTC)
    visit = ScheduledVisit(
        scheduled_start=start,
        scheduled_end=start + timedelta(hours=2),
        required_tasks=[{"required_credential": " HHA "}],
    )
    credential = Credential(
        credential_type="HHA",
        verification_status=VerificationStatus.verified,
        expiration_date=start.date(),
    )
    assert service.required_credential_types(visit) == {"HHA"}
    assert not service.credential_covers_visit(credential, visit)
    credential.expiration_date = start.date() + timedelta(days=1)
    assert service.credential_covers_visit(credential, visit)
    credential.verification_status = VerificationStatus.rejected
    assert not service.credential_covers_visit(credential, visit)


def test_invalid_mandatory_requirement_is_not_silently_ignored() -> None:
    visit = ScheduledVisit(required_tasks=[{"required_credential": ["HHA"]}])
    with pytest.raises(ComplianceGateError, match="invalid mandatory credential"):
        service.required_credential_types(visit)


async def test_workload_clips_to_week_and_does_not_double_count_target(
    tenant_a: TenantFixture,
) -> None:
    _, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    monday = datetime(2026, 12, 7, tzinfo=UTC)
    async with tenant_session(tenant_a.agency_id) as session:

        def row(start, end, status=VisitStatus.assigned):
            return ScheduledVisit(
                agency_id=tenant_a.agency_id,
                care_plan_id=plan_id,
                caregiver_id=tenant_a.caregiver_id,
                scheduled_start=start,
                scheduled_end=end,
                status=status,
            )

        target = row(monday + timedelta(hours=9), monday + timedelta(hours=11))
        session.add_all(
            [
                target,
                row(monday - timedelta(hours=2), monday + timedelta(hours=2)),
                row(monday + timedelta(days=1), monday + timedelta(days=1, hours=8)),
                row(
                    monday + timedelta(days=2),
                    monday + timedelta(days=2, hours=8),
                    VisitStatus.cancelled,
                ),
                row(monday + timedelta(days=7), monday + timedelta(days=7, hours=8)),
            ]
        )
        await session.flush()
        assert await matching._projected_week_hours(
            session, tenant_a.caregiver_id, target
        ) == pytest.approx(12.0)


class _FixedRouting(RoutingAdapter):
    adapter_key = "synthetic-test"

    async def estimate(self, origin: GeoPoint, destination: GeoPoint) -> TravelEstimate:
        return TravelEstimate(miles=10.0, minutes=30.0, is_estimate=True, basis="test")


async def test_adjacent_visits_warn_about_insufficient_transfer_time(tenant_a: TenantFixture):
    client_id, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    other_client_id, other_plan_id = await make_client_with_plan(tenant_a, service_code=None)
    start = datetime.now(UTC) + timedelta(days=2)
    async with tenant_session(tenant_a.agency_id) as session:
        client = await session.get(Client, client_id)
        other_client = await session.get(Client, other_client_id)
        caregiver = await session.get(Caregiver, tenant_a.caregiver_id)
        assert client is not None and other_client is not None and caregiver is not None
        other_client.geo_lat = 40.9
        other_client.geo_lng = -74.1
        target = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
            status=VisitStatus.open,
        )
        prior = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=other_plan_id,
            caregiver_id=caregiver.id,
            scheduled_start=start - timedelta(hours=1, minutes=10),
            scheduled_end=start - timedelta(minutes=10),
            status=VisitStatus.assigned,
        )
        following = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=other_plan_id,
            caregiver_id=caregiver.id,
            scheduled_start=start + timedelta(hours=2),
            scheduled_end=start + timedelta(hours=3),
            status=VisitStatus.assigned,
        )
        session.add_all([target, prior, following])
        await session.flush()
        warnings = await matching._adjacent_travel_warnings(
            session, caregiver=caregiver, visit=target, client=client, routing=_FixedRouting()
        )
        assert len(warnings) == 1
        assert "preceding visit" in warnings[0] and "only 10 min" in warnings[0]
        other_client.geo_lat = None
        await session.flush()
        warnings = await matching._adjacent_travel_warnings(
            session, caregiver=caregiver, visit=target, client=client, routing=_FixedRouting()
        )
        assert len(warnings) == 2
        assert all("cannot be estimated" in warning for warning in warnings)
