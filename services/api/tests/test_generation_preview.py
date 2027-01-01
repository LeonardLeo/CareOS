"""Rota previews are bounded, non-destructive and revalidated at generation."""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.scheduling.models import CarePlan, ScheduledVisit, VisitStatus
from tests.conftest import TenantFixture, make_client_with_plan


async def test_preview_preserves_existing_and_cancelled_visits_and_rejects_stale_commit(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    _, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    owner = tenant_a.headers()
    async with tenant_session(tenant_a.agency_id) as session:
        plan = await session.get(CarePlan, plan_id)
        assert plan is not None
        start = datetime.combine(plan.effective_start, datetime.min.time(), UTC)
        start += timedelta(hours=9)
        first = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(minutes=45),
            status=VisitStatus.open,
        )
        cancelled = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            scheduled_start=start + timedelta(days=1),
            scheduled_end=start + timedelta(days=1, hours=1),
            status=VisitStatus.cancelled,
        )
        session.add_all([first, cancelled])
        await session.flush()
        first_id, cancelled_id = first.id, cancelled.id
    root = f"/v1/care-plans/{plan_id}"
    params = {
        "window_start": start.date().isoformat(),
        "window_end": (start + timedelta(days=2)).date().isoformat(),
        "duration_minutes": 60,
    }
    url = root + "/generation-preview"
    assert (await client.get(url, headers=tenant_b.headers(), params=params)).status_code == 404
    for role in (Role.caregiver, Role.billing_rcm):
        denied = await client.get(url, headers=tenant_a.headers(role), params=params)
        assert denied.status_code == 403
    preview = await client.get(url, headers=tenant_a.headers(Role.auditor), params=params)
    assert preview.status_code == 200, preview.text
    view = preview.json()
    assert view["counts"] == {
        "new": 1,
        "existing": 0,
        "cancelled": 1,
        "duration_changed": 1,
        "conflict": 0,
    }
    assert view["blockers"] == []
    assert view["timezone"] == "UTC"
    async with tenant_session(tenant_a.agency_id) as session:
        rows = (
            (
                await session.execute(
                    select(ScheduledVisit).where(ScheduledVisit.care_plan_id == plan_id)
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 2
        first = await session.get(ScheduledVisit, first_id)
        assert first is not None
        first.scheduled_end += timedelta(minutes=5)
    stale = await client.post(
        root + "/generate-visits",
        headers=owner,
        json={**params, "preview_token": view["snapshot_token"]},
    )
    assert stale.status_code == 409
    refreshed = (await client.get(url, headers=owner, params=params)).json()
    payload = {**params, "preview_token": refreshed["snapshot_token"]}
    responses = await asyncio.gather(
        client.post(root + "/generate-visits", headers=owner, json=payload),
        client.post(root + "/generate-visits", headers=owner, json=payload),
    )
    assert sorted(response.status_code for response in responses) == [201, 409]
    success = next(response for response in responses if response.status_code == 201)
    assert len(success.json()) == 1 and success.json()[0]["caregiver_id"] is None
    repeat = await client.post(root + "/generate-visits", headers=owner, json=params)
    assert repeat.status_code == 201 and repeat.json() == []
    async with tenant_session(tenant_a.agency_id) as session:
        first = await session.get(ScheduledVisit, first_id)
        cancelled = await session.get(ScheduledVisit, cancelled_id)
        assert first is not None and first.scheduled_end == start + timedelta(minutes=50)
        assert cancelled is not None and cancelled.status == VisitStatus.cancelled


async def test_generation_blocks_existing_overlap_and_new_occurrence_collision(
    client, tenant_a: TenantFixture
) -> None:
    _, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    owner = tenant_a.headers()
    async with tenant_session(tenant_a.agency_id) as session:
        plan = await session.get(CarePlan, plan_id)
        assert plan is not None
        start = datetime.combine(plan.effective_start, datetime.min.time(), UTC)
        start += timedelta(hours=9)
        conflict = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            scheduled_start=start - timedelta(minutes=30),
            scheduled_end=start + timedelta(minutes=30),
            status=VisitStatus.open,
        )
        session.add(conflict)
        await session.flush()
        conflict_id = conflict.id
    root = f"/v1/care-plans/{plan_id}"
    params = {
        "window_start": start.date().isoformat(),
        "window_end": start.date().isoformat(),
        "duration_minutes": 60,
    }
    response = await client.get(root + "/generation-preview", headers=owner, params=params)
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["blockers"] == ["overlapping_occurrences"]
    assert preview["items"][0]["overlap_visit_ids"] == [str(conflict_id)]
    denied = await client.post(root + "/generate-visits", headers=owner, json=params)
    assert denied.status_code == 409
    async with tenant_session(tenant_a.agency_id) as session:
        row = await session.get(ScheduledVisit, conflict_id)
        assert row is not None
        row.status = VisitStatus.cancelled
        plan = await session.get(CarePlan, plan_id)
        assert plan is not None
        plan.visit_frequency_rule = {"rrule": "FREQ=HOURLY;COUNT=2", "start_hour": 9}
    params["duration_minutes"] = 90
    response = await client.get(root + "/generation-preview", headers=owner, params=params)
    assert response.status_code == 200
    preview = response.json()
    assert preview["counts"]["conflict"] == 2
    assert all(row["planned_overlap"] for row in preview["items"])
    denied = await client.post(
        root + "/generate-visits",
        headers=owner,
        json={**params, "preview_token": preview["snapshot_token"]},
    )
    assert denied.status_code == 409
