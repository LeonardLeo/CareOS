"""Schedule windows can opt in to visits that began before the displayed period."""

from datetime import UTC, datetime, timedelta

from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.scheduling.models import ScheduledVisit, VisitStatus
from tests.conftest import TenantFixture, make_client_with_plan


async def test_overlap_window_retains_midnight_carry_in(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    _, plan = await make_client_with_plan(tenant_a, service_code=None)
    midnight = datetime(2026, 12, 8, tzinfo=UTC)
    async with tenant_session(tenant_a.agency_id) as session:
        visits = [
            ScheduledVisit(
                agency_id=tenant_a.agency_id,
                care_plan_id=plan,
                scheduled_start=midnight + timedelta(hours=start),
                scheduled_end=midnight + timedelta(hours=end),
                status=VisitStatus.open,
            )
            for start, end in [(-2, 2), (-4, 0), (1, 3), (23, 26), (24, 25)]
        ]
        session.add_all(visits)
        await session.flush()
        carry, outside, daytime, night, next_day = [v.id for v in visits]

    path = "/v1/visits?date_from=2026-12-08&date_to=2026-12-08"
    headers = tenant_a.headers(Role.scheduler)
    default = await client.get(path, headers=headers)
    assert default.status_code == 200, default.text
    assert {item["id"] for item in default.json()["items"]} == {str(daytime), str(night)}
    overlap = await client.get(path + "&overlap_window=true", headers=headers)
    assert overlap.status_code == 200, overlap.text
    assert [item["id"] for item in overlap.json()["items"]] == [
        str(carry),
        str(daytime),
        str(night),
    ]
    assert overlap.json()["page"]["total"] == 3
    assert str(outside) not in {item["id"] for item in overlap.json()["items"]}
    assert str(next_day) not in {item["id"] for item in overlap.json()["items"]}
    other = await client.get(
        path + "&overlap_window=true", headers=tenant_b.headers(Role.scheduler)
    )
    assert other.status_code == 200
    assert not other.json()["items"]
