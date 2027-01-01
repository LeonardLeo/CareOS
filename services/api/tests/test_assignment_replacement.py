"""Replacing a caregiver preserves coverage and requires a deliberate, current decision."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from careos.core.audit import AuditAction
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.credentialing.models import Caregiver, EmploymentStatus, ExclusionCheckStatus
from careos.modules.scheduling.models import CaptureMethod, EVVRecord, ScheduledVisit, VisitStatus
from tests.conftest import TenantFixture, make_client_with_plan


async def test_replacement_is_atomic_and_audited(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    _, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    start = datetime.now(UTC) + timedelta(days=2)
    original_id = tenant_a.caregiver_id
    async with tenant_session(tenant_a.agency_id) as session:
        alternative = Caregiver(
            agency_id=tenant_a.agency_id,
            legal_name="Synthetic Replacement",
            employment_status=EmploymentStatus.active,
            exclusion_check_status=ExclusionCheckStatus.cleared,
        )
        visit = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            caregiver_id=original_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
            status=VisitStatus.confirmed,
        )
        session.add_all([alternative, visit])
        await session.flush()
        alternative_id, visit_id = alternative.id, visit.id

    path = f"/v1/visits/{visit_id}/assign"
    headers = tenant_a.headers(Role.scheduler)
    payload = {
        "caregiver_id": str(alternative_id),
        "expected_caregiver_id": str(original_id),
        "replacement_reason": "Confirmed alternative cover",
    }
    for invalid in [
        {"caregiver_id": str(alternative_id)},
        {**payload, "replacement_reason": "   "},
        {**payload, "expected_caregiver_id": str(alternative_id)},
        {**payload, "expected_unassigned": True},
    ]:
        response = await client.post(path, headers=headers, json=invalid)
        assert response.status_code == 409, response.text
    response = await client.post(path, headers=tenant_a.headers(Role.auditor), json=payload)
    assert response.status_code == 403
    response = await client.post(path, headers=tenant_b.headers(), json=payload)
    assert response.status_code == 404
    response = await client.post(
        path, headers=headers, json={**payload, "caregiver_id": str(tenant_b.caregiver_id)}
    )
    assert response.status_code == 404

    async with tenant_session(tenant_a.agency_id) as session:
        alternative = await session.get(Caregiver, alternative_id)
        assert alternative is not None
        alternative.employment_status = EmploymentStatus.terminated
    response = await client.post(path, headers=headers, json=payload)
    assert response.status_code == 422, response.text
    async with tenant_session(tenant_a.agency_id) as session:
        alternative = await session.get(Caregiver, alternative_id)
        assert alternative is not None
        alternative.employment_status = EmploymentStatus.active
        conflict = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            caregiver_id=alternative_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(minutes=30),
            status=VisitStatus.assigned,
        )
        session.add(conflict)
        await session.flush()
        conflict_id = conflict.id
    response = await client.post(path, headers=headers, json=payload)
    assert response.status_code == 409, response.text
    async with tenant_session(tenant_a.agency_id) as session:
        conflict = await session.get(ScheduledVisit, conflict_id)
        visit = await session.get(ScheduledVisit, visit_id)
        assert conflict is not None and visit is not None
        assert visit.caregiver_id == original_id and visit.status == VisitStatus.confirmed
        conflict.status = VisitStatus.cancelled

    response = await client.post(path, headers=headers, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["caregiver_id"] == str(alternative_id)
    assert response.json()["status"] == "assigned"
    response = await client.post(path, headers=headers, json=payload)
    assert response.status_code == 409
    async with tenant_session(tenant_a.agency_id) as session:
        entries = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == AuditAction.visit_assigned.value,
                        AuditLog.entity_id == visit_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(entries) == 1
        assert entries[0].before_state == {
            "caregiver_id": str(original_id),
            "status": "confirmed",
            "scheduled_start": start.isoformat(),
            "scheduled_end": (start + timedelta(hours=1)).isoformat(),
        }
        assert entries[0].after_state == {
            "caregiver_id": str(alternative_id),
            "status": "assigned",
            "replacement_reason": "Confirmed alternative cover",
        }


async def test_risk_review_detects_overlap_and_replacement_preserves_evv(
    client, tenant_a: TenantFixture
) -> None:
    _, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    start = datetime.now(UTC) + timedelta(days=1)
    async with tenant_session(tenant_a.agency_id) as session:
        alternative = Caregiver(
            agency_id=tenant_a.agency_id,
            legal_name="Synthetic Alternative",
            employment_status=EmploymentStatus.active,
            exclusion_check_status=ExclusionCheckStatus.cleared,
        )
        session.add(alternative)
        visits = [
            ScheduledVisit(
                agency_id=tenant_a.agency_id,
                care_plan_id=plan_id,
                caregiver_id=tenant_a.caregiver_id,
                scheduled_start=start + timedelta(minutes=offset),
                scheduled_end=start + timedelta(minutes=offset + 60),
                status=VisitStatus.assigned,
            )
            for offset in (0, 30, -2880)
        ]
        session.add_all(visits)
        await session.flush()
        first_id, second_id, past_id = [v.id for v in visits]
        alternative_id = alternative.id
        session.add(
            EVVRecord(
                agency_id=tenant_a.agency_id,
                scheduled_visit_id=first_id,
                clock_in_time=start,
                capture_method=CaptureMethod.mobile_gps,
            )
        )

    headers = tenant_a.headers(Role.scheduler)
    response = await client.get("/v1/visits/assignment-risks", headers=headers)
    assert response.status_code == 200, response.text
    findings = response.json()["items"]
    assert {item["visit_id"] for item in findings} == {str(first_id), str(second_id)}
    assert all("overlapping" in item["reason"] for item in findings)
    payload = {
        "caregiver_id": str(alternative_id),
        "expected_caregiver_id": str(tenant_a.caregiver_id),
        "replacement_reason": "Cover confirmed",
    }
    for visit_id, message in [(first_id, "EVV"), (past_id, "already-started")]:
        response = await client.post(f"/v1/visits/{visit_id}/assign", headers=headers, json=payload)
        assert response.status_code == 409, response.text
        assert message in response.json()["error"]["message"]
    async with tenant_session(tenant_a.agency_id) as session:
        visit = await session.get(ScheduledVisit, first_id)
        assert visit is not None and visit.caregiver_id == tenant_a.caregiver_id
        record = (
            await session.execute(select(EVVRecord).where(EVVRecord.scheduled_visit_id == first_id))
        ).scalar_one()
        assert record.clock_in_time == start
