"""Bulk editing preserves source occurrences and protects operational records."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.credentialing.models import Caregiver, EmploymentStatus, ExclusionCheckStatus
from careos.modules.scheduling import assignment_epoch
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


async def test_reviewed_replacement_preserves_visit_and_invalidates_old_confirmation(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    _, plan_id, start, ids = await _seed(tenant_a)
    visit_id = uuid.UUID(ids[2])
    async with tenant_session(tenant_a.agency_id) as session:
        visit = await session.get(ScheduledVisit, visit_id)
        assert visit is not None
        visit.status = VisitStatus.confirmed
        alternative = Caregiver(
            agency_id=tenant_a.agency_id,
            legal_name="Synthetic replacement",
            employment_status=EmploymentStatus.active,
            exclusion_check_status=ExclusionCheckStatus.cleared,
            availability_windows=[],
        )
        session.add(alternative)
        await session.flush()
        target_id = alternative.id
    root = f"/v1/care-plans/{plan_id}"
    headers = tenant_a.headers()
    change = {
        "visit_id": str(visit_id),
        "expected_caregiver_id": str(tenant_a.caregiver_id),
        "replacement_caregiver_id": str(target_id),
    }
    request = _request([change])
    preview_url = root + "/rota-edit-preview"
    foreign = _request([{**change, "replacement_caregiver_id": str(tenant_b.caregiver_id)}])
    assert (await client.post(preview_url, headers=headers, json=foreign)).status_code == 404
    response = await client.post(preview_url, headers=headers, json=request)
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["blocked"] == "unknown_availability"

    async with tenant_session(tenant_a.agency_id) as session:
        target = await session.get(Caregiver, target_id)
        assert target is not None
        target.availability_windows = [
            {
                "start": (start + timedelta(days=2)).isoformat(),
                "end": (start + timedelta(days=2, hours=1)).isoformat(),
                "available": True,
            }
        ]
    response = await client.post(preview_url, headers=headers, json=request)
    assert response.status_code == 200, response.text
    view = response.json()
    assert view["can_apply"]
    assert view["items"][0]["assignment_epoch"] == 0
    body = _apply(request, view)
    apply_url = root + "/rota-edit-apply"
    assert (await client.post(apply_url, headers=headers, json=body)).status_code == 422
    del body["acknowledge_cancellation"]
    body["acknowledge_replacement"] = True
    result = await client.post(apply_url, headers=headers, json=body)
    assert result.status_code == 201, result.text
    receipt = result.json()
    assert receipt["changes"][0]["replacement_caregiver_id"] == str(target_id)
    assert receipt["changes"][0]["replacement_visit_id"] is None
    retry = await client.post(apply_url, headers=headers, json=body)
    assert retry.json() == receipt
    notices = await client.get("/v1/my-schedule-changes", headers=tenant_a.headers(Role.caregiver))
    assert notices.status_code == 200, notices.text
    assert len(notices.json()["items"]) == 1
    assert notices.json()["items"][0]["kind"] == "assignment_replaced"
    async with tenant_session(tenant_a.agency_id) as session:
        visit = await session.get(ScheduledVisit, visit_id)
        assert visit is not None
        assert visit.status == VisitStatus.assigned
        assert visit.caregiver_id == target_id
        assert visit.scheduled_start == start + timedelta(days=2)
        assert visit.scheduled_end == start + timedelta(days=2, hours=1)
        assert await assignment_epoch.current_epoch(session, visit) == 1
    denied = await client.get(f"/v1/visits/{visit_id}", headers=tenant_a.headers(Role.caregiver))
    assert denied.status_code == 403
    stale = await client.post(
        apply_url, headers=headers, json={**body, "request_reference": str(uuid.uuid4())}
    )
    assert stale.status_code == 409


async def test_replacement_batch_rejects_competing_targets_and_mixed_operations(
    client, tenant_a: TenantFixture
) -> None:
    _, plan_id, start, ids = await _seed(tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        first = await session.get(ScheduledVisit, uuid.UUID(ids[0]))
        second = await session.get(ScheduledVisit, uuid.UUID(ids[1]))
        assert first is not None and second is not None
        first.caregiver_id = second.caregiver_id = tenant_a.caregiver_id
        first.status = second.status = VisitStatus.assigned
        second.scheduled_start = start + timedelta(minutes=30)
        second.scheduled_end = start + timedelta(minutes=90)
        target = Caregiver(
            agency_id=tenant_a.agency_id,
            legal_name="Synthetic competing target",
            employment_status=EmploymentStatus.active,
            exclusion_check_status=ExclusionCheckStatus.cleared,
            availability_windows=[
                {
                    "start": start.isoformat(),
                    "end": (start + timedelta(hours=2)).isoformat(),
                    "available": True,
                }
            ],
        )
        session.add(target)
        await session.flush()
        target_id = target.id
    edits = [
        {
            "visit_id": visit_id,
            "expected_caregiver_id": str(tenant_a.caregiver_id),
            "replacement_caregiver_id": str(target_id),
        }
        for visit_id in ids[:2]
    ]
    root = f"/v1/care-plans/{plan_id}"
    headers = tenant_a.headers()
    mixed = _request([edits[0], {"visit_id": ids[3]}])
    result = await client.post(root + "/rota-edit-preview", headers=headers, json=mixed)
    assert result.status_code == 422
    request = _request(edits)
    result = await client.post(root + "/rota-edit-preview", headers=headers, json=request)
    assert result.status_code == 200, result.text
    preview = result.json()
    assert not preview["can_apply"]
    assert {row["blocked"] for row in preview["items"]} == {"batch_overlap"}
    body = _apply(request, preview)
    del body["acknowledge_cancellation"]
    body["acknowledge_replacement"] = True
    result = await client.post(root + "/rota-edit-apply", headers=headers, json=body)
    assert result.status_code == 409
    async with tenant_session(tenant_a.agency_id) as session:
        for visit_id in ids[:2]:
            visit = await session.get(ScheduledVisit, uuid.UUID(visit_id))
            assert visit is not None
            assert visit.caregiver_id == tenant_a.caregiver_id
            assert await assignment_epoch.current_epoch(session, visit) == 0


async def test_assigned_move_releases_assignment_and_preserves_disputed_evidence(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    _, plan_id, start, ids = await _seed(tenant_a)
    visit_id = uuid.UUID(ids[2])
    original_start = start + timedelta(days=2)
    target = original_start + timedelta(hours=2)
    async with tenant_session(tenant_a.agency_id) as session:
        original = await session.get(ScheduledVisit, visit_id)
        assert original is not None
        original.status = VisitStatus.confirmed
    root = f"/v1/care-plans/{plan_id}"
    headers = tenant_a.headers()
    edit = {
        "visit_id": str(visit_id),
        "expected_caregiver_id": str(tenant_a.caregiver_id),
        "replacement_start": target.isoformat(),
    }
    request = _request([edit])
    preview_url = root + "/rota-edit-preview"
    response = await client.post(preview_url, headers=headers, json=request)
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["can_apply"]
    assert preview["items"][0]["assignment_released"] is True
    assert preview["items"][0]["caregiver_id"] == str(tenant_a.caregiver_id)
    body = _apply(request, preview)
    apply_url = root + "/rota-edit-apply"
    assert (await client.post(apply_url, headers=headers, json=body)).status_code == 422
    del body["acknowledge_cancellation"]
    body["acknowledge_assignment_release"] = True
    denied = await client.post(apply_url, headers=tenant_b.headers(), json=body)
    assert denied.status_code == 404
    result, retry = await asyncio.gather(
        client.post(apply_url, headers=headers, json=body),
        client.post(apply_url, headers=headers, json=body),
    )
    assert result.status_code == retry.status_code == 201, result.text
    receipt = result.json()
    assert retry.json() == receipt
    change = receipt["changes"][0]
    replacement_id = uuid.UUID(change["replacement_visit_id"])
    assert replacement_id != visit_id
    assert change["released_caregiver_id"] == str(tenant_a.caregiver_id)
    assert change["replacement_caregiver_id"] is None
    caregiver = tenant_a.headers(Role.caregiver)
    clock = {
        "timestamp": datetime.now(UTC).isoformat(),
        "capture_method": "manual_exception",
        "client_local_uuid": str(uuid.uuid4()),
        "assignment_epoch": 0,
    }
    old_url = f"/v1/visits/{visit_id}"
    denied = await client.post(
        old_url + "/clock-in",
        headers={**caregiver, "Idempotency-Key": str(uuid.uuid4())},
        json=clock,
    )
    assert denied.status_code == 403, denied.text
    staff = await client.post(
        old_url + "/clock-in",
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
        json=clock,
    )
    assert staff.status_code == 409, staff.text
    new_url = f"/v1/visits/{replacement_id}"
    denied = await client.post(
        new_url + "/clock-in",
        headers={**caregiver, "Idempotency-Key": str(uuid.uuid4())},
        json=clock,
    )
    assert denied.status_code == 403
    evidence = {**clock, "kind": "clock_in"}
    submitted = await client.post(old_url + "/offline-evidence", headers=caregiver, json=evidence)
    assert submitted.status_code == 202, submitted.text
    duplicate = await client.post(old_url + "/offline-evidence", headers=caregiver, json=evidence)
    assert duplicate.json() == submitted.json()
    notices_url = "/v1/my-schedule-changes"
    inbox = await client.get(notices_url, headers=caregiver)
    assert inbox.status_code == 200, inbox.text
    assert len(inbox.json()["items"]) == 1
    notice = inbox.json()["items"][0]
    assert notice["kind"] == "assignment_released"
    assert datetime.fromisoformat(notice["scheduled_start"]) == original_start
    assert set(notice) == {"notice_id", "kind", "scheduled_start", "scheduled_end", "issued_at"}
    assert not inbox.json()["more"]
    staff_url = f"/v1/caregivers/{tenant_a.caregiver_id}/schedule-changes"
    staff_page = await client.get(staff_url, headers=tenant_a.headers(Role.scheduler))
    assert staff_page.status_code == 200, staff_page.text
    staff_notice = staff_page.json()["items"][0]
    assert staff_notice["notice_id"] == notice["notice_id"]
    assert staff_notice["visit_id"] == str(visit_id)
    assert staff_notice["acknowledged_at"] is None
    assert (await client.get(staff_url, headers=caregiver)).status_code == 403
    assert (await client.get(staff_url, headers=tenant_b.headers())).status_code == 404
    assert (await client.get(notices_url, headers=headers)).status_code == 403
    foreign_headers = tenant_b.headers(Role.caregiver)
    foreign = await client.get(notices_url, headers=foreign_headers)
    assert foreign.json() == {"items": [], "more": False}
    ack_url = notices_url + "/" + notice["notice_id"] + "/acknowledge"
    assert (await client.post(ack_url, headers=foreign_headers)).status_code == 404
    assert (await client.post(ack_url, headers=headers)).status_code == 403
    first_ack, second_ack = await asyncio.gather(
        client.post(ack_url, headers=caregiver),
        client.post(ack_url, headers=caregiver),
    )
    assert first_ack.status_code == second_ack.status_code == 200, first_ack.text
    assert first_ack.json() == second_ack.json()
    empty = await client.get(notices_url, headers=caregiver)
    assert empty.json() == {"items": [], "more": False}
    staff_unread = await client.get(staff_url, headers=headers)
    assert staff_unread.json() == {"items": [], "more": False}
    staff_all = await client.get(
        staff_url, headers=tenant_a.headers(Role.auditor), params={"unread_only": "false"}
    )
    historical = staff_all.json()["items"][0]
    assert historical["receipt_id"] == first_ack.json()["receipt_id"]
    assert historical["acknowledged_at"] == first_ack.json()["acknowledged_at"]
    async with tenant_session(tenant_a.agency_id) as session:
        old = await session.get(ScheduledVisit, visit_id)
        new = await session.get(ScheduledVisit, replacement_id)
        assert old is not None and new is not None
        assert old.status == VisitStatus.cancelled and old.caregiver_id is None
        assert old.scheduled_start == original_start
        assert new.status == VisitStatus.open and new.caregiver_id is None
        assert new.scheduled_start == target and new.scheduled_end == target + timedelta(hours=1)
        assert new.required_tasks == old.required_tasks
        records = await session.execute(
            select(EVVRecord).where(EVVRecord.scheduled_visit_id.in_([visit_id, replacement_id]))
        )
        assert records.scalars().first() is None
    generation = await client.get(
        root + "/generation-preview",
        headers=headers,
        params={
            "window_start": start.date().isoformat(),
            "window_end": (start + timedelta(days=3)).date().isoformat(),
        },
    )
    assert generation.status_code == 200, generation.text
    assert generation.json()["counts"]["cancelled"] == 1
    assert generation.json()["counts"]["new"] == 0


async def test_assigned_move_rejects_mixed_stale_and_protected_edits(
    client, tenant_a: TenantFixture
) -> None:
    _, plan_id, start, ids = await _seed(tenant_a)
    root = f"/v1/care-plans/{plan_id}"
    headers = tenant_a.headers()
    edit = {
        "visit_id": ids[2],
        "expected_caregiver_id": str(tenant_a.caregiver_id),
        "replacement_start": (start + timedelta(days=2, hours=2)).isoformat(),
    }
    url = root + "/rota-edit-preview"
    mixed = await client.post(url, headers=headers, json=_request([edit, {"visit_id": ids[0]}]))
    assert mixed.status_code == 422
    missing = await client.post(
        url, headers=headers, json=_request([{**edit, "replacement_start": None}])
    )
    assert missing.status_code == 422
    stale = await client.post(
        url, headers=headers, json=_request([{**edit, "expected_caregiver_id": str(uuid.uuid4())}])
    )
    assert stale.json()["items"][0]["blocked"] == "assignment_changed"
    response = await client.post(url, headers=headers, json=_request([edit]))
    assert response.status_code == 200 and response.json()["can_apply"]
    body = _apply(_request([edit]), response.json())
    del body["acknowledge_cancellation"]
    body["acknowledge_assignment_release"] = True
    async with tenant_session(tenant_a.agency_id) as session:
        original = await session.get(ScheduledVisit, uuid.UUID(ids[2]))
        assert original is not None
        original.client_local_uuid = str(uuid.uuid4())
    blocked = await client.post(url, headers=headers, json=_request([edit]))
    assert blocked.json()["items"][0]["blocked"] == "protected_reference"
    stale_apply = await client.post(root + "/rota-edit-apply", headers=headers, json=body)
    assert stale_apply.status_code == 409
    async with tenant_session(tenant_a.agency_id) as session:
        original = await session.get(ScheduledVisit, uuid.UUID(ids[2]))
        assert original is not None and original.status == VisitStatus.assigned
        assert original.caregiver_id == tenant_a.caregiver_id
