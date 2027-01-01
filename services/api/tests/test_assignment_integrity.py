"""Assignment and EVV must agree on the current visit state."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from careos.core.errors import ComplianceGateError, ConflictError
from careos.core.security import create_token
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.credentialing.models import Caregiver, EmploymentStatus
from careos.modules.scheduling import service
from careos.modules.scheduling.models import CaptureMethod, ScheduledVisit, VisitStatus
from tests.conftest import TenantFixture, make_client_with_plan


async def _two_visits(tenant: TenantFixture):
    _, plan_id = await make_client_with_plan(tenant, service_code=None)
    start = datetime.now(UTC) + timedelta(days=1)
    async with tenant_session(tenant.agency_id) as session:
        rows = [
            ScheduledVisit(
                agency_id=tenant.agency_id,
                care_plan_id=plan_id,
                scheduled_start=start + timedelta(minutes=offset),
                scheduled_end=start + timedelta(minutes=offset + 60),
                status=VisitStatus.open,
            )
            for offset in (0, 30)
        ]
        session.add_all(rows)
        await session.flush()
        return rows[0].id, rows[1].id


async def test_concurrent_overlapping_assignments_have_one_winner(tenant_a: TenantFixture):
    ids = await _two_visits(tenant_a)
    ready = asyncio.Barrier(2)

    async def assign(visit_id):
        try:
            async with tenant_session(tenant_a.agency_id) as session:
                visit = await session.get(ScheduledVisit, visit_id)
                caregiver = await session.get(Caregiver, tenant_a.caregiver_id)
                assert visit is not None and caregiver is not None
                await ready.wait()
                await service.assign_caregiver(
                    session, principal=tenant_a.principal(), visit=visit, caregiver=caregiver
                )
            return "assigned"
        except ConflictError:
            return "conflict"

    outcomes = await asyncio.wait_for(asyncio.gather(*(assign(i) for i in ids)), timeout=15)
    assert sorted(outcomes) == ["assigned", "conflict"]
    async with tenant_session(tenant_a.agency_id) as session:
        visits = [await session.get(ScheduledVisit, i) for i in ids]
        assert sum(v is not None and v.caregiver_id is not None for v in visits) == 1


@pytest.mark.parametrize(
    "status",
    [VisitStatus.in_progress, VisitStatus.completed, VisitStatus.cancelled, VisitStatus.missed],
)
async def test_assignment_cannot_reopen_protected_status(tenant_a: TenantFixture, status):
    visit_id, _ = await _two_visits(tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        visit = await session.get(ScheduledVisit, visit_id)
        caregiver = await session.get(Caregiver, tenant_a.caregiver_id)
        assert visit is not None and caregiver is not None
        visit.status = status
        await session.flush()
        with pytest.raises(ConflictError):
            await service.assign_caregiver(
                session, principal=tenant_a.principal(), visit=visit, caregiver=caregiver
            )
        assert visit.status is status
        assert visit.caregiver_id is None


async def test_repeated_assignment_preserves_confirmation(tenant_a: TenantFixture):
    visit_id, _ = await _two_visits(tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        visit = await session.get(ScheduledVisit, visit_id)
        caregiver = await session.get(Caregiver, tenant_a.caregiver_id)
        assert visit is not None and caregiver is not None
        visit.caregiver_id = caregiver.id
        visit.status = VisitStatus.confirmed
        await session.flush()
        result = await service.assign_caregiver(
            session, principal=tenant_a.principal(), visit=visit, caregiver=caregiver
        )
        assert result.status is VisitStatus.confirmed


async def test_applicant_cannot_be_assigned(tenant_a: TenantFixture):
    visit_id, _ = await _two_visits(tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        visit = await session.get(ScheduledVisit, visit_id)
        caregiver = await session.get(Caregiver, tenant_a.caregiver_id)
        assert visit is not None and caregiver is not None
        caregiver.employment_status = EmploymentStatus.applicant
        await session.flush()
        with pytest.raises(ComplianceGateError):
            await service.assign_caregiver(
                session, principal=tenant_a.principal(), visit=visit, caregiver=caregiver
            )


async def test_unlinked_caregiver_cannot_read_open_visits(client, tenant_a: TenantFixture):
    visit_id, _ = await _two_visits(tenant_a)
    token = create_token(
        user_id=tenant_a.owner_id,
        agency_id=tenant_a.agency_id,
        role=Role.caregiver,
        token_type="access",
        caregiver_id=None,
    )
    headers = {"Authorization": f"Bearer {token}"}
    for path in ("/v1/visits", f"/v1/visits/{visit_id}"):
        response = await client.get(path, headers=headers)
        assert response.status_code == 403, response.text


async def test_stale_gap_fill_does_not_replace_existing_assignment(client, tenant_a: TenantFixture):
    visit_id, _ = await _two_visits(tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        colleague = Caregiver(
            agency_id=tenant_a.agency_id,
            legal_name="Synthetic colleague",
            employment_status=EmploymentStatus.active,
        )
        session.add(colleague)
        await session.flush()
        colleague_id = colleague.id
    path = f"/v1/visits/{visit_id}/assign"
    headers = tenant_a.headers()
    first = await client.post(
        path,
        headers=headers,
        json={"caregiver_id": str(tenant_a.caregiver_id), "expected_unassigned": True},
    )
    assert first.status_code == 200, first.text
    second = await client.post(
        path,
        headers=headers,
        json={"caregiver_id": str(colleague_id), "expected_unassigned": True},
    )
    assert second.status_code == 409, second.text
    assert (await client.get(path.removesuffix("/assign"), headers=headers)).json()[
        "caregiver_id"
    ] == str(tenant_a.caregiver_id)


async def test_concurrent_clock_in_does_not_duplicate_records(tenant_a: TenantFixture):
    visit_id, _ = await _two_visits(tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        visit = await session.get(ScheduledVisit, visit_id)
        caregiver = await session.get(Caregiver, tenant_a.caregiver_id)
        assert visit is not None and caregiver is not None
        await service.assign_caregiver(
            session, principal=tenant_a.principal(), visit=visit, caregiver=caregiver
        )
    ready = asyncio.Barrier(2)

    async def clock_in():
        async with tenant_session(tenant_a.agency_id) as session:
            visit = await session.get(ScheduledVisit, visit_id)
            assert visit is not None
            await ready.wait()
            record = await service.clock_in(
                session,
                principal=tenant_a.principal(),
                visit=visit,
                timestamp=visit.scheduled_start,
                capture_method=CaptureMethod.manual_exception,
                client_local_uuid="synthetic-replay",
            )
            return record.id

    first, second = await asyncio.wait_for(asyncio.gather(clock_in(), clock_in()), timeout=15)
    assert first == second
