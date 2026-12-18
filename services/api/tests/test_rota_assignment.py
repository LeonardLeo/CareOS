"""Versioned recurring preferences and guarded assignment of persisted visits."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.credentialing.models import Caregiver
from careos.modules.scheduling.models import CarePlan, ScheduledVisit, VisitStatus
from tests.conftest import TenantFixture, make_client_with_plan


def _template(start, end, caregiver, version=0):
    return {
        "request_reference": str(uuid.uuid4()),
        "expected_version": version,
        "effective_start": start.date().isoformat(),
        "effective_end": end.date().isoformat(),
        "rules": [{"weekday": n, "caregiver_id": str(caregiver)} for n in range(7)],
        "rationale": "Synthetic continuity preference.",
    }


def _apply(view):
    return {
        "request_reference": str(uuid.uuid4()),
        "snapshot_token": view["snapshot_token"],
        "window_start": view["window_start"],
        "window_end": view["window_end"],
        "acknowledge_unfilled_exceptions": True,
    }


async def test_template_versions_and_safe_assignment_exceptions(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    _, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    _, other_plan = await make_client_with_plan(tenant_a, service_code=None)
    start = (datetime.now(UTC) + timedelta(days=2)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    end = start + timedelta(days=4)
    caregiver_id = tenant_a.caregiver_id
    assert caregiver_id is not None
    owner = tenant_a.headers()
    async with tenant_session(tenant_a.agency_id) as session:
        caregiver = await session.get(Caregiver, caregiver_id)
        assert caregiver is not None
        caregiver.availability_windows = [
            {
                "start": start.isoformat(),
                "end": (end + timedelta(hours=1)).isoformat(),
                "available": True,
            },
            {
                "start": (start + timedelta(days=1)).isoformat(),
                "end": (start + timedelta(days=1, hours=1)).isoformat(),
                "available": False,
            },
        ]
        for n in range(5):
            visit = ScheduledVisit(
                agency_id=tenant_a.agency_id,
                care_plan_id=plan_id,
                scheduled_start=start + timedelta(days=n),
                scheduled_end=start + timedelta(days=n, hours=1),
                status=VisitStatus.cancelled if n == 3 else VisitStatus.open,
                required_tasks=[{"required_credential": "RN"}] if n == 4 else [],
            )
            session.add(visit)
        session.add(
            ScheduledVisit(
                agency_id=tenant_a.agency_id,
                care_plan_id=other_plan,
                scheduled_start=start + timedelta(days=2),
                scheduled_end=start + timedelta(days=2, hours=1),
                caregiver_id=caregiver_id,
                status=VisitStatus.assigned,
            )
        )
    root = f"/v1/care-plans/{plan_id}"
    url = root + "/rota-template"
    payload = _template(start, end, caregiver_id)
    denied = await client.post(url, headers=tenant_b.headers(), json=payload)
    assert denied.status_code == 404
    denied = await client.post(
        url, headers=owner, json=_template(start, end, tenant_b.caregiver_id)
    )
    assert denied.status_code == 404
    duplicate = {**payload, "rules": [payload["rules"][0], payload["rules"][0]]}
    assert (await client.post(url, headers=owner, json=duplicate)).status_code == 422
    for role in (Role.auditor, Role.caregiver, Role.billing_rcm, Role.clinical_supervisor):
        denied = await client.post(url, headers=tenant_a.headers(role), json=payload)
        assert denied.status_code == 403
    saved, replay = await asyncio.gather(
        client.post(url, headers=owner, json=payload),
        client.post(url, headers=owner, json=payload),
    )
    assert saved.status_code == replay.status_code == 201, saved.text
    assert saved.json() == replay.json()
    assert saved.json()["version"] == 1
    params = {
        "window_start": start.date().isoformat(),
        "window_end": end.date().isoformat(),
    }
    preview_url = root + "/rota-assignment-preview"
    response = await client.get(preview_url, headers=owner, params=params)
    assert response.status_code == 200, response.text
    view = response.json()
    assert view["counts"] == {
        "eligible": 1,
        "unavailable": 1,
        "overlapping_visit": 1,
        "preserved": 1,
        "compliance_blocked": 1,
    }
    second = _template(start, end, caregiver_id, version=1)
    second["rationale"] = "New documented preference version."
    assert (await client.post(url, headers=owner, json=second)).status_code == 201
    stale = await client.post(url, headers=owner, json=_template(start, end, caregiver_id))
    assert stale.status_code == 409
    apply_url = root + "/rota-assignment-apply"
    denied = await client.post(apply_url, headers=owner, json=_apply(view))
    assert denied.status_code == 409
    fresh = (await client.get(preview_url, headers=owner, params=params)).json()
    body = _apply(fresh)
    a, b = await asyncio.gather(
        client.post(apply_url, headers=owner, json=body),
        client.post(apply_url, headers=owner, json=body),
    )
    assert a.status_code == b.status_code == 201, a.text
    assert a.json() == b.json()
    assert len(a.json()["assigned_visit_ids"]) == 1
    assert a.json()["skipped_count"] == 4
    batch_id = a.json()["batch_id"]
    batches = root + "/rota-assignment-batches"
    ledger = await client.get(batches, headers=tenant_a.headers(Role.auditor))
    assert ledger.status_code == 200, ledger.text
    assert ledger.json()["items"][0]["batch_id"] == batch_id
    assert ledger.json()["items"][0]["sequence"] == 1
    receipt = await client.get(f"{batches}/{batch_id}", headers=owner)
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["snapshot"] == fresh
    assert receipt.json()["request"] == body
    foreign = await client.get(f"{batches}/{batch_id}", headers=tenant_b.headers())
    assert foreign.status_code == 404
    wrong = f"/v1/care-plans/{other_plan}/rota-assignment-batches/{batch_id}"
    assert (await client.get(wrong, headers=owner)).status_code == 404
    assert (await client.post(apply_url, headers=owner, json=_apply(fresh))).status_code == 409
    async with tenant_session(tenant_a.agency_id) as session:
        rows = (
            (
                await session.execute(
                    select(ScheduledVisit)
                    .where(ScheduledVisit.care_plan_id == plan_id)
                    .order_by(ScheduledVisit.scheduled_start)
                )
            )
            .scalars()
            .all()
        )
        assert rows[0].caregiver_id == caregiver_id
        assert rows[0].status == VisitStatus.assigned
        assert all(row.caregiver_id is None for row in rows[1:])
        assert rows[3].status == VisitStatus.cancelled
    history = await client.get(url + "/history", headers=owner, params={"limit": 1})
    assert history.json()["items"][0]["version"] == 2
    assert history.json()["next_before_version"] == 2
    old = await client.get(
        url + "/history", headers=owner, params={"limit": 1, "before_version": 2}
    )
    assert old.json()["items"][0]["template"] == payload
    retire = {**_template(start, end, caregiver_id, version=2), "rules": []}
    assert (await client.post(url, headers=owner, json=retire)).status_code == 201
    final = (await client.get(preview_url, headers=owner, params=params)).json()
    assert final["counts"] == {"preserved": 2, "no_rule": 3}
    historical = await client.get(f"{batches}/{batch_id}", headers=owner)
    assert historical.json() == receipt.json()


async def test_batch_conflicts_and_changed_availability_fail_closed(
    client, tenant_a: TenantFixture
) -> None:
    _, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    start = (datetime.now(UTC) + timedelta(days=3)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    caregiver_id = tenant_a.caregiver_id
    assert caregiver_id is not None
    owner = tenant_a.headers()
    async with tenant_session(tenant_a.agency_id) as session:
        caregiver = await session.get(Caregiver, caregiver_id)
        assert caregiver is not None
        caregiver.availability_windows = [
            {
                "start": start.isoformat(),
                "end": (start + timedelta(hours=2)).isoformat(),
                "available": True,
            }
        ]
        for offset in (0, 30, 180):
            session.add(
                ScheduledVisit(
                    agency_id=tenant_a.agency_id,
                    care_plan_id=plan_id,
                    scheduled_start=start + timedelta(minutes=offset),
                    scheduled_end=start + timedelta(minutes=offset + 60),
                    status=VisitStatus.open,
                )
            )
    root = f"/v1/care-plans/{plan_id}"
    saved = await client.post(
        root + "/rota-template", headers=owner, json=_template(start, start, caregiver_id)
    )
    assert saved.status_code == 201, saved.text
    url = root + "/rota-assignment-preview"
    params = {"window_start": start.date().isoformat(), "window_end": start.date().isoformat()}
    view = (await client.get(url, headers=owner, params=params)).json()
    assert view["counts"] == {"batch_overlap": 2, "unknown_availability": 1}
    rejected = await client.post(root + "/rota-assignment-apply", headers=owner, json=_apply(view))
    assert rejected.status_code == 409
    async with tenant_session(tenant_a.agency_id) as session:
        plan = await session.get(CarePlan, plan_id)
        assert plan is not None
        caregiver = await session.get(Caregiver, caregiver_id)
        assert caregiver is not None
        caregiver.availability_windows = [
            {
                "start": start.isoformat(),
                "end": (start + timedelta(hours=5)).isoformat(),
                "available": True,
            }
        ]
    fresh = (await client.get(url, headers=owner, params=params)).json()
    assert fresh["counts"] == {"batch_overlap": 2, "eligible": 1}
    async with tenant_session(tenant_a.agency_id) as session:
        caregiver = await session.get(Caregiver, caregiver_id)
        assert caregiver is not None
        caregiver.availability_windows = []
    denied = await client.post(root + "/rota-assignment-apply", headers=owner, json=_apply(fresh))
    assert denied.status_code == 409


async def test_same_client_cross_plan_visit_is_left_for_manual_review(
    client, tenant_a: TenantFixture
) -> None:
    client_id, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    start = (datetime.now(UTC) + timedelta(days=3)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    caregiver_id = tenant_a.caregiver_id
    assert caregiver_id is not None
    owner = tenant_a.headers()
    async with tenant_session(tenant_a.agency_id) as session:
        caregiver = await session.get(Caregiver, caregiver_id)
        assert caregiver is not None
        caregiver.availability_windows = [
            {
                "start": start.isoformat(),
                "end": (start + timedelta(hours=3)).isoformat(),
                "available": True,
            }
        ]
        another = CarePlan(
            agency_id=tenant_a.agency_id,
            client_id=client_id,
            effective_start=start.date(),
            authorized_tasks=[],
            visit_frequency_rule={"rrule": "FREQ=DAILY;COUNT=1", "start_hour": 9},
        )
        session.add(another)
        await session.flush()
        own = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
            status=VisitStatus.open,
        )
        other = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=another.id,
            scheduled_start=start + timedelta(minutes=30),
            scheduled_end=start + timedelta(hours=2),
            status=VisitStatus.open,
        )
        session.add_all([own, other])
        await session.flush()
        other_id = other.id
    root = f"/v1/care-plans/{plan_id}"
    saved = await client.post(
        root + "/rota-template", headers=owner, json=_template(start, start, caregiver_id)
    )
    assert saved.status_code == 201
    params = {"window_start": start.date().isoformat(), "window_end": start.date().isoformat()}
    url = root + "/rota-assignment-preview"
    view = (await client.get(url, headers=owner, params=params)).json()
    assert view["counts"] == {"client_overlap": 1}
    assert view["items"][0]["conflicting_visit_id"] == str(other_id)
    denied = await client.post(root + "/rota-assignment-apply", headers=owner, json=_apply(view))
    assert denied.status_code == 409
    async with tenant_session(tenant_a.agency_id) as session:
        other = await session.get(ScheduledVisit, other_id)
        assert other is not None
        other.status = VisitStatus.cancelled
    fresh = (await client.get(url, headers=owner, params=params)).json()
    assert fresh["counts"] == {"eligible": 1}
    done = await client.post(root + "/rota-assignment-apply", headers=owner, json=_apply(fresh))
    assert done.status_code == 201, done.text
