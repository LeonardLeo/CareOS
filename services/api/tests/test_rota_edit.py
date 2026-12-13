"""Bulk editing preserves source occurrences and protects operational records."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.scheduling.models import (
    CaptureMethod,
    CarePlan,
    EVVRecord,
    ScheduledVisit,
    VisitStatus,
)
from tests.conftest import TenantFixture, make_client_with_plan


async def _seed(tenant: TenantFixture):
    client_id, plan_id = await make_client_with_plan(tenant, service_code=None)
    start = (datetime.now(UTC) + timedelta(days=14)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    async with tenant_session(tenant.agency_id) as session:
        plan = await session.get(CarePlan, plan_id)
        assert plan is not None
        plan.effective_start = start.date()
        plan.visit_frequency_rule = {"rrule": "FREQ=DAILY;COUNT=4", "start_hour": 9}
        visits = [
            ScheduledVisit(
                agency_id=tenant.agency_id,
                care_plan_id=plan_id,
                scheduled_start=start + timedelta(days=index),
                scheduled_end=start + timedelta(days=index, hours=1),
                status=VisitStatus.assigned if index == 2 else VisitStatus.open,
                caregiver_id=tenant.caregiver_id if index == 2 else None,
                required_tasks=[{"code": "synthetic"}],
            )
            for index in range(4)
        ]
        session.add_all(visits)
        await session.flush()
        ids = [str(visit.id) for visit in visits]
    return client_id, plan_id, start, ids


def _request(edits):
    return {"edits": edits, "rationale": "Synthetic scheduling adjustment"}


def _apply(request, preview):
    return {
        **request,
        "request_reference": str(uuid.uuid4()),
        "snapshot_token": preview["snapshot_token"],
        "acknowledge_cancellation": True,
    }


async def test_move_cancel_replay_and_generation_preservation(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    _, plan_id, start, ids = await _seed(tenant_a)
    root = f"/v1/care-plans/{plan_id}"
    headers = tenant_a.headers()
    params = {
        "window_start": start.date().isoformat(),
        "window_end": (start + timedelta(days=3)).date().isoformat(),
    }
    candidate_url = root + "/rota-edit-candidates"
    response = await client.get(candidate_url, headers=headers, params=params)
    assert response.status_code == 200, response.text
    candidates = response.json()["items"]
    assert len(candidates) == 4
    assert candidates[2]["blocked"] == "protected_status"
    denied = await client.get(candidate_url, headers=tenant_b.headers(), params=params)
    assert denied.status_code == 404
    request = _request(
        [
            {
                "visit_id": ids[0],
                "replacement_start": (start + timedelta(hours=2)).isoformat(),
            },
            {"visit_id": ids[1]},
        ]
    )
    response = await client.post(root + "/rota-edit-preview", headers=headers, json=request)
    assert response.status_code == 200, response.text
    view = response.json()
    assert view["can_apply"]
    body = _apply(request, view)
    denied = await client.post(
        root + "/rota-edit-apply", headers=tenant_a.headers(Role.auditor), json=body
    )
    assert denied.status_code == 403
    first, retry = await asyncio.gather(
        client.post(root + "/rota-edit-apply", headers=headers, json=body),
        client.post(root + "/rota-edit-apply", headers=headers, json=body),
    )
    assert first.status_code == retry.status_code == 201, first.text
    receipt = first.json()
    assert retry.json() == receipt
    assert receipt["snapshot"] == view
    replacements = {item["visit_id"]: item["replacement_visit_id"] for item in receipt["changes"]}
    assert replacements[ids[0]] and replacements[ids[1]] is None
    mismatch = await client.post(
        root + "/rota-edit-apply", headers=headers, json={**body, "rationale": "Different reason"}
    )
    assert mismatch.status_code == 409
    history = await client.get(root + "/rota-edit-batches", headers=headers)
    assert history.status_code == 200, history.text
    assert history.json()["items"][0]["batch_id"] == receipt["batch_id"]
    receipt_url = root + "/rota-edit-batches/" + receipt["batch_id"]
    historical = await client.get(receipt_url, headers=tenant_a.headers(Role.auditor))
    assert historical.json() == receipt
    assert (await client.get(receipt_url, headers=tenant_b.headers())).status_code == 404
    generation = await client.get(root + "/generation-preview", headers=headers, params=params)
    assert generation.status_code == 200, generation.text
    assert generation.json()["counts"]["cancelled"] == 2
    assert generation.json()["counts"]["new"] == 0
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
        by_id = {str(row.id): row for row in rows}
        assert len(rows) == 5
        assert by_id[ids[0]].status == by_id[ids[1]].status == VisitStatus.cancelled
        assert by_id[ids[2]].status == VisitStatus.assigned
        replacement = by_id[replacements[ids[0]]]
        assert replacement.scheduled_start == start + timedelta(hours=2)
        assert replacement.scheduled_end == start + timedelta(hours=3)
        assert replacement.required_tasks == [{"code": "synthetic"}]
        assert replacement.caregiver_id is None
        assert replacement.status == VisitStatus.open


async def test_blocked_batch_and_stale_preview_never_partially_apply(
    client, tenant_a: TenantFixture
) -> None:
    client_id, plan_id, start, ids = await _seed(tenant_a)
    root = f"/v1/care-plans/{plan_id}"
    headers = tenant_a.headers()
    mixed = _request([{"visit_id": ids[0]}, {"visit_id": ids[2]}])
    blocked = (await client.post(root + "/rota-edit-preview", headers=headers, json=mixed)).json()
    assert not blocked["can_apply"]
    refused = await client.post(
        root + "/rota-edit-apply", headers=headers, json=_apply(mixed, blocked)
    )
    assert refused.status_code == 409
    duplicate = _request([{"visit_id": ids[0]}, {"visit_id": ids[0]}])
    assert (
        await client.post(root + "/rota-edit-preview", headers=headers, json=duplicate)
    ).status_code == 422
    target = start + timedelta(hours=3)
    moving = _request([{"visit_id": ids[0], "replacement_start": target.isoformat()}])
    fresh = (await client.post(root + "/rota-edit-preview", headers=headers, json=moving)).json()
    assert fresh["can_apply"]
    async with tenant_session(tenant_a.agency_id) as session:
        other = CarePlan(
            agency_id=tenant_a.agency_id,
            client_id=client_id,
            effective_start=start.date(),
            authorized_tasks=[],
            visit_frequency_rule={"rrule": "FREQ=DAILY;COUNT=1"},
        )
        session.add(other)
        await session.flush()
        session.add(
            ScheduledVisit(
                agency_id=tenant_a.agency_id,
                care_plan_id=other.id,
                scheduled_start=target,
                scheduled_end=target + timedelta(hours=1),
                status=VisitStatus.open,
            )
        )
    stale = await client.post(
        root + "/rota-edit-apply", headers=headers, json=_apply(moving, fresh)
    )
    assert stale.status_code == 409
    response = await client.post(root + "/rota-edit-preview", headers=headers, json=moving)
    assert response.status_code == 200, response.text
    collision = response.json()
    assert collision["items"][0]["blocked"] == "overlap"
    reserved = _request(
        [{"visit_id": ids[0], "replacement_start": (start + timedelta(days=1)).isoformat()}]
    )
    slot = (await client.post(root + "/rota-edit-preview", headers=headers, json=reserved)).json()
    assert slot["items"][0]["blocked"] == "recurrence_slot"
    async with tenant_session(tenant_a.agency_id) as session:
        original = await session.get(ScheduledVisit, uuid.UUID(ids[0]))
        assert original is not None
        assert original.status == VisitStatus.open
        assert original.scheduled_start == start


async def test_protected_evv_and_offline_reference_are_not_editable(
    client, tenant_a: TenantFixture
) -> None:
    _, plan_id, start, ids = await _seed(tenant_a)
    root = f"/v1/care-plans/{plan_id}"
    headers = tenant_a.headers()
    async with tenant_session(tenant_a.agency_id) as session:
        offline = await session.get(ScheduledVisit, uuid.UUID(ids[1]))
        assert offline is not None
        offline.client_local_uuid = str(uuid.uuid4())
        session.add(
            EVVRecord(
                agency_id=tenant_a.agency_id,
                scheduled_visit_id=uuid.UUID(ids[3]),
                clock_in_time=start,
                capture_method=CaptureMethod.manual_exception,
            )
        )
    request = _request([{"visit_id": ids[0]}, {"visit_id": ids[1]}, {"visit_id": ids[3]}])
    response = await client.post(root + "/rota-edit-preview", headers=headers, json=request)
    assert response.status_code == 200, response.text
    preview = response.json()
    assert not preview["can_apply"]
    reasons = {item["visit_id"]: item["blocked"] for item in preview["items"]}
    assert reasons[ids[0]] is None
    assert reasons[ids[1]] == "protected_reference"
    assert reasons[ids[3]] == "recorded_evv"
    refused = await client.post(
        root + "/rota-edit-apply", headers=headers, json=_apply(request, preview)
    )
    assert refused.status_code == 409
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
        assert len(rows) == 4
        assert sum(row.status == VisitStatus.open for row in rows) == 3
        record = (
            await session.execute(
                select(EVVRecord).where(EVVRecord.scheduled_visit_id == uuid.UUID(ids[3]))
            )
        ).scalar_one()
        assert record.clock_in_time == start


async def test_competing_edit_requests_cannot_both_commit(client, tenant_a: TenantFixture) -> None:
    _, plan_id, start, ids = await _seed(tenant_a)
    root = f"/v1/care-plans/{plan_id}"
    headers = tenant_a.headers()
    request = _request([{"visit_id": ids[0]}])
    response = await client.post(root + "/rota-edit-preview", headers=headers, json=request)
    assert response.status_code == 200, response.text
    preview = response.json()
    bodies = [_apply(request, preview), _apply(request, preview)]
    results = await asyncio.gather(
        *(client.post(root + "/rota-edit-apply", headers=headers, json=body) for body in bodies)
    )
    assert sorted(response.status_code for response in results) == [201, 409]
    history = await client.get(root + "/rota-edit-batches", headers=headers)
    assert history.status_code == 200, history.text
    assert len(history.json()["items"]) == 1
    async with tenant_session(tenant_a.agency_id) as session:
        original = await session.get(ScheduledVisit, uuid.UUID(ids[0]))
        assert original is not None
        assert original.status == VisitStatus.cancelled
        assert original.scheduled_start == start
