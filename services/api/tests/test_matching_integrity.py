"""Matching must not treat missing qualifications or availability as positive evidence."""

from datetime import UTC, datetime, timedelta

import pytest

from careos.core.errors import ComplianceGateError
from careos.db.session import tenant_session
from careos.modules.credentialing.models import Caregiver, Credential, VerificationStatus
from careos.modules.scheduling import matching, service
from careos.modules.scheduling.models import CarePlan, ScheduledVisit, VisitStatus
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
