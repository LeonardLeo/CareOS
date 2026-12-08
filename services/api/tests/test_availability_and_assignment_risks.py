"""Availability evidence and revalidation of previously assigned work."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from careos.core.audit import AuditAction
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.credentialing.models import Caregiver, EmploymentStatus
from careos.modules.scheduling import matching, service
from careos.modules.scheduling.availability import availability_for
from careos.modules.scheduling.models import CaptureMethod, ScheduledVisit, VisitStatus
from tests.conftest import TenantFixture, make_client_with_plan

START = datetime(2026, 12, 8, 9, tzinfo=UTC)


def interval(start: datetime, end: datetime, available: bool = True) -> dict:
    return {"start": start.isoformat(), "end": end.isoformat(), "available": available}


@pytest.mark.parametrize(
    ("windows", "expected"),
    [
        ([], "unknown"),
        ([interval(START, START + timedelta(hours=1))], "confirmed"),
        ([interval(START, START + timedelta(minutes=30))], "unknown"),
        (
            [
                interval(START, START + timedelta(minutes=30)),
                interval(START + timedelta(minutes=30), START + timedelta(hours=1)),
            ],
            "confirmed",
        ),
        (
            [
                interval(START, START + timedelta(minutes=30)),
                interval(START + timedelta(minutes=31), START + timedelta(hours=1)),
            ],
            "unknown",
        ),
        ([interval(START - timedelta(hours=1), START, False)], "unknown"),
        (
            [interval(START + timedelta(minutes=59), START + timedelta(hours=2), False)],
            "unavailable",
        ),
        (
            [
                interval(
                    START.astimezone(timezone(timedelta(hours=-5))),
                    (START + timedelta(hours=1)).astimezone(timezone(timedelta(hours=-5))),
                )
            ],
            "confirmed",
        ),
    ],
)
def test_availability_evidence(windows, expected) -> None:
    caregiver = Caregiver(availability_windows=windows)
    visit = ScheduledVisit(scheduled_start=START, scheduled_end=START + timedelta(hours=1))
    assert availability_for(caregiver, visit) == expected


async def test_availability_roles_validation_and_stale_write(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    path = f"/v1/caregivers/{tenant_a.caregiver_id}/availability"
    headers = tenant_a.headers(Role.scheduler)
    window = interval(START, START + timedelta(hours=1))
    assert (await client.get(path, headers=headers)).json() == {"windows": []}
    assert (await client.get(path, headers=tenant_b.headers())).status_code == 404
    assert (await client.get(path, headers=tenant_a.headers(Role.caregiver))).status_code == 403

    payload = {"windows": [window], "expected_windows": []}
    assert (await client.patch(path, json=payload, headers=tenant_b.headers())).status_code == 404
    response = await client.patch(path, json=payload, headers=tenant_a.headers(Role.auditor))
    assert response.status_code == 403

    response = await client.patch(path, json=payload, headers=headers)
    assert response.status_code == 200, response.text
    recorded = response.json()["windows"]
    assert len(recorded) == 1
    assert recorded[0]["available"] is True

    response = await client.patch(
        path, json={"windows": [], "expected_windows": []}, headers=headers
    )
    assert response.status_code == 409
    assert (await client.get(path, headers=headers)).json()["windows"] == recorded

    for invalid in [
        [interval(START, START)],
        [interval(START, START + timedelta(hours=1)), window],
        [{"start": "2026-12-08T09:00:00", "end": "2026-12-08T10:00:00", "available": True}],
    ]:
        response = await client.patch(
            path, json={"windows": invalid, "expected_windows": recorded}, headers=headers
        )
        assert response.status_code == 422
    assert (await client.get(path, headers=headers)).json()["windows"] == recorded

    async with tenant_session(tenant_a.agency_id) as session:
        entries = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == AuditAction.caregiver_availability_updated.value
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(entries) == 1
        assert entries[0].actor_user_id == tenant_a.owner_id
        assert entries[0].before_state == {"windows": []}
        assert entries[0].after_state is not None
        assert len(entries[0].after_state["windows"]) == 1

    response = await client.patch(
        path, json={"windows": [], "expected_windows": recorded}, headers=headers
    )
    assert response.status_code == 200
    assert response.json()["windows"] == []


async def test_availability_assignment_gate_and_read_only_risk_review(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    _, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    _, other_plan = await make_client_with_plan(tenant_b, service_code=None)
    start = datetime.now(UTC) + timedelta(days=2)
    async with tenant_session(tenant_a.agency_id) as session:
        caregiver = await session.get(Caregiver, tenant_a.caregiver_id)
        assert caregiver is not None
        visits = [
            ScheduledVisit(
                agency_id=tenant_a.agency_id,
                care_plan_id=plan_id,
                scheduled_start=start + timedelta(hours=offset),
                scheduled_end=start + timedelta(hours=offset + 1),
                status=VisitStatus.open,
            )
            for offset in (0, 2, 4)
        ]
        session.add_all(visits)
        await session.flush()
        for visit in visits[:2]:
            await service.assign_caregiver(
                session, principal=tenant_a.principal(), visit=visit, caregiver=caregiver
            )
        first_id, risk_id, open_id = [visit.id for visit in visits]

    async with tenant_session(tenant_b.agency_id) as session:
        other = ScheduledVisit(
            agency_id=tenant_b.agency_id,
            care_plan_id=other_plan,
            caregiver_id=tenant_b.caregiver_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
            status=VisitStatus.assigned,
        )
        session.add(other)

    path = f"/v1/caregivers/{tenant_a.caregiver_id}/availability"
    headers = tenant_a.headers(Role.scheduler)
    response = await client.patch(
        path,
        headers=headers,
        json={
            "windows": [interval(start + timedelta(hours=2), start + timedelta(hours=5), False)],
            "expected_windows": [],
        },
    )
    assert response.status_code == 200, response.text

    report = "/v1/visits/assignment-risks?limit=1"
    response = await client.get(report, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json() == {"items": [], "scanned": 1, "next_offset": 1}
    response = await client.get(report + "&offset=1", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["scanned"] == 1 and body["next_offset"] is None
    assert [item["visit_id"] for item in body["items"]] == [str(risk_id)]
    assert "unavailable" in body["items"][0]["reason"]
    assert (await client.get(report, headers=tenant_a.headers(Role.auditor))).status_code == 403
    assert (await client.get(report, headers=tenant_b.headers())).json()["items"] == []

    response = await client.post(
        f"/v1/visits/{open_id}/assign",
        json={"caregiver_id": str(tenant_a.caregiver_id)},
        headers=headers,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "COMPLIANCE_GATE_FAILED"

    async with tenant_session(tenant_a.agency_id) as session:
        first = await session.get(ScheduledVisit, first_id)
        risk = await session.get(ScheduledVisit, risk_id)
        open_visit = await session.get(ScheduledVisit, open_id)
        assert first is not None and risk is not None and open_visit is not None
        assert first.status == risk.status == VisitStatus.assigned
        assert risk.caregiver_id == tenant_a.caregiver_id
        assert open_visit.status == VisitStatus.open
        assert not await matching.suggest_caregivers(session, visit=open_visit)

        # A restriction recorded after assignment must not prevent evidence of actual care.
        evv = await service.clock_in(
            session,
            principal=tenant_a.principal(),
            visit=risk,
            timestamp=risk.scheduled_start,
            capture_method=CaptureMethod.mobile_gps,
        )
        assert evv.clock_in_time is not None


async def test_screening_clearance_does_not_reactivate_terminated_caregiver(
    client, tenant_a: TenantFixture
) -> None:
    async with tenant_session(tenant_a.agency_id) as session:
        caregiver = await session.get(Caregiver, tenant_a.caregiver_id)
        assert caregiver is not None
        caregiver.employment_status = EmploymentStatus.terminated
    response = await client.post(
        f"/v1/caregivers/{tenant_a.caregiver_id}/exclusion-check",
        headers={**tenant_a.headers(), "Idempotency-Key": "screening-terminated-1"},
        json={"status": "cleared", "vendor_key": "manual"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["employment_status"] == "terminated"
