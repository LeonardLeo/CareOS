"""Dashboard counts must describe the agency, not a page of its visits."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient

from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.scheduling.models import ScheduledVisit, VisitStatus
from tests.conftest import TenantFixture, make_client_with_plan


async def _seed_visits(tenant: TenantFixture, *, count: int) -> None:
    _, plan_id = await make_client_with_plan(tenant)
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    tomorrow = today + timedelta(days=1)
    async with tenant_session(tenant.agency_id) as session:
        rows = [
            ScheduledVisit(
                agency_id=tenant.agency_id,
                care_plan_id=plan_id,
                scheduled_start=yesterday + timedelta(minutes=i),
                scheduled_end=yesterday + timedelta(minutes=i + 1),
                status=VisitStatus.completed,
                caregiver_id=tenant.caregiver_id,
            )
            for i in range(count)
        ]
        for offset, status, assigned in (
            (0, VisitStatus.open, False),
            (1, VisitStatus.assigned, True),
            (2, VisitStatus.confirmed, True),
            (3, VisitStatus.cancelled, False),
            (4, VisitStatus.missed, False),
        ):
            start = tomorrow + timedelta(hours=offset)
            rows.append(
                ScheduledVisit(
                    agency_id=tenant.agency_id,
                    care_plan_id=plan_id,
                    scheduled_start=start,
                    scheduled_end=start + timedelta(hours=1),
                    status=status,
                    caregiver_id=tenant.caregiver_id if assigned else None,
                )
            )
        rows.append(
            ScheduledVisit(
                agency_id=tenant.agency_id,
                care_plan_id=plan_id,
                scheduled_start=yesterday + timedelta(hours=12),
                scheduled_end=yesterday + timedelta(hours=13),
                status=VisitStatus.cancelled,
            )
        )
        session.add_all(rows)


async def test_summary_counts_beyond_first_page(
    client: AsyncClient, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    await _seed_visits(tenant_a, count=205)
    await _seed_visits(tenant_b, count=2)

    page = await client.get("/v1/visits?page_size=200", headers=tenant_a.headers())
    assert page.status_code == 200
    assert len(page.json()["items"]) == 200

    yesterday = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
    params = {"date_from": yesterday, "date_to": yesterday, "page_size": 200}
    first = await client.get("/v1/visits", params=params, headers=tenant_a.headers())
    second = await client.get(
        "/v1/visits", params={**params, "page": 2}, headers=tenant_a.headers()
    )
    assert first.status_code == second.status_code == 200
    assert first.json()["page"]["total"] == second.json()["page"]["total"] == 206
    first_ids = {visit["id"] for visit in first.json()["items"]}
    second_ids = {visit["id"] for visit in second.json()["items"]}
    assert len(first_ids) == 200
    assert len(second_ids) == 6
    assert not first_ids & second_ids

    response = await client.get("/v1/visits/summary", headers=tenant_a.headers())
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["total"] == 209
    assert data["upcoming"] == 3
    assert data["assigned"] == 2
    assert data["daily_visits"] == [0] * 12 + [205, 0]
    assert datetime.fromisoformat(data["as_of"]).utcoffset() == timedelta(0)

    other = await client.get("/v1/visits/summary", headers=tenant_b.headers())
    assert other.status_code == 200
    assert other.json()["total"] == 6
    assert sum(other.json()["daily_visits"]) == 2


async def test_summary_empty_and_role_gate(client: AsyncClient, tenant_a: TenantFixture) -> None:
    response = await client.get("/v1/visits/summary", headers=tenant_a.headers())
    assert response.status_code == 200
    assert response.json()["total"] == 0
    assert response.json()["upcoming"] == 0
    assert response.json()["assigned"] == 0
    assert response.json()["daily_visits"] == [0] * 14

    for role in (Role.caregiver, Role.auditor):
        denied = await client.get("/v1/visits/summary", headers=tenant_a.headers(role))
        assert denied.status_code == 403

    scheduler = await client.get("/v1/visits/summary", headers=tenant_a.headers(Role.scheduler))
    assert scheduler.status_code == 200
    unauthenticated = await client.get("/v1/visits/summary")
    assert unauthenticated.status_code == 401
