"""A caregiver may acknowledge only their own current assignment."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from careos.core.audit import AuditAction
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.credentialing.models import Caregiver, EmploymentStatus, ExclusionCheckStatus
from careos.modules.scheduling.models import ScheduledVisit, VisitStatus
from tests.conftest import TenantFixture, make_client_with_plan


async def test_confirmation_requires_current_revision_and_assigned_caregiver(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    _, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    start = datetime.now(UTC) + timedelta(days=1)
    async with tenant_session(tenant_a.agency_id) as session:
        visit = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            caregiver_id=tenant_a.caregiver_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
            status=VisitStatus.assigned,
        )
        session.add(visit)
        await session.flush()
        visit_id = visit.id

    headers = tenant_a.headers(Role.caregiver)
    schedule = await client.get("/v1/my-visits", headers=headers)
    assert schedule.status_code == 200, schedule.text
    revision = next(v["updated_at"] for v in schedule.json() if v["id"] == str(visit_id))
    path = f"/v1/visits/{visit_id}/confirm"
    payload = {"expected_updated_at": revision}
    response = await client.post(path, headers=tenant_a.headers(), json=payload)
    assert response.status_code == 403
    response = await client.post(path, headers=tenant_b.headers(Role.caregiver), json=payload)
    assert response.status_code == 404
    response = await client.post(
        path, headers=headers, json={"expected_updated_at": "2020-01-01T00:00:00Z"}
    )
    assert response.status_code == 409
    response = await client.post(
        path, headers=headers, json={"expected_updated_at": "2020-01-01T00:00:00"}
    )
    assert response.status_code == 422

    response = await client.post(path, headers=headers, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "confirmed"
    schedule = await client.get("/v1/my-visits", headers=headers)
    current = next(v for v in schedule.json() if v["id"] == str(visit_id))
    assert current["status"] == "confirmed"
    assert current["updated_at"] != revision
    response = await client.post(path, headers=headers, json=payload)
    assert response.status_code == 409
    response = await client.post(
        path, headers=headers, json={"expected_updated_at": current["updated_at"]}
    )
    assert response.status_code == 200

    async with tenant_session(tenant_a.agency_id) as session:
        entries = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == AuditAction.visit_confirmed.value,
                        AuditLog.entity_id == visit_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(entries) == 1
        assert entries[0].actor_user_id == tenant_a.owner_id
        assert entries[0].after_state == {
            "status": "confirmed",
            "caregiver_id": str(tenant_a.caregiver_id),
        }


async def test_replacement_requires_fresh_confirmation(
    client, tenant_a: TenantFixture
) -> None:
    _, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    start = datetime.now(UTC) + timedelta(days=1)
    async with tenant_session(tenant_a.agency_id) as session:
        alternative = Caregiver(
            agency_id=tenant_a.agency_id,
            legal_name="Synthetic Handover",
            employment_status=EmploymentStatus.active,
            exclusion_check_status=ExclusionCheckStatus.cleared,
        )
        visit = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            caregiver_id=tenant_a.caregiver_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
            status=VisitStatus.confirmed,
        )
        session.add_all([alternative, visit])
        await session.flush()
        alternative_id, visit_id = alternative.id, visit.id
        revision = visit.updated_at.isoformat()

    assign = f"/v1/visits/{visit_id}/assign"
    confirm = f"/v1/visits/{visit_id}/confirm"
    response = await client.post(
        assign,
        headers=tenant_a.headers(),
        json={
            "caregiver_id": str(alternative_id),
            "expected_caregiver_id": str(tenant_a.caregiver_id),
            "replacement_reason": "New cover arranged",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "assigned"
    response = await client.post(
        confirm,
        headers=tenant_a.headers(Role.caregiver),
        json={"expected_updated_at": revision},
    )
    assert response.status_code == 403

    # Even if an assignment later returns to the original caregiver, old cached consent
    # cannot confirm the new revision.
    response = await client.post(
        assign,
        headers=tenant_a.headers(),
        json={
            "caregiver_id": str(tenant_a.caregiver_id),
            "expected_caregiver_id": str(alternative_id),
            "replacement_reason": "Original cover restored",
        },
    )
    assert response.status_code == 200, response.text
    response = await client.post(
        confirm,
        headers=tenant_a.headers(Role.caregiver),
        json={"expected_updated_at": revision},
    )
    assert response.status_code == 409


async def test_unconfirmed_assignment_does_not_block_evv(
    client, tenant_a: TenantFixture
) -> None:
    _, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    start = datetime.now(UTC) - timedelta(minutes=5)
    async with tenant_session(tenant_a.agency_id) as session:
        visit = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            caregiver_id=tenant_a.caregiver_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
            status=VisitStatus.assigned,
        )
        session.add(visit)
        await session.flush()
        visit_id = visit.id
        revision = visit.updated_at.isoformat()

    headers = tenant_a.headers(Role.caregiver)
    path = f"/v1/visits/{visit_id}"
    response = await client.post(
        path + "/clock-in",
        headers={**headers, "Idempotency-Key": "confirmation-not-required"},
        json={"timestamp": start.isoformat(), "capture_method": "mobile_gps"},
    )
    assert response.status_code == 201, response.text
    response = await client.post(
        path + "/confirm", headers=headers, json={"expected_updated_at": revision}
    )
    assert response.status_code == 409
    async with tenant_session(tenant_a.agency_id) as session:
        visit = await session.get(ScheduledVisit, visit_id)
        assert visit is not None and visit.status == VisitStatus.in_progress
