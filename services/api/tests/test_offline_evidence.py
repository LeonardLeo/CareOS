"""Disputed offline evidence is retained without accepting or changing EVV."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from careos.core.audit import AuditAction
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.credentialing.models import Caregiver, EmploymentStatus, ExclusionCheckStatus
from careos.modules.scheduling.models import (
    ComplianceException,
    EVVRecord,
    ScheduledVisit,
    VisitStatus,
)
from tests.conftest import TenantFixture, make_client_with_plan


async def test_former_caregiver_receipt_and_review_are_separate_from_evv(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    _, plan = await make_client_with_plan(tenant_a, service_code=None)
    start = datetime.now(UTC) + timedelta(days=1)
    async with tenant_session(tenant_a.agency_id) as session:
        replacement = Caregiver(
            agency_id=tenant_a.agency_id,
            legal_name="Synthetic Replacement",
            employment_status=EmploymentStatus.active,
            exclusion_check_status=ExclusionCheckStatus.cleared,
        )
        session.add(replacement)
        await session.flush()
        visit = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan,
            caregiver_id=tenant_a.caregiver_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
            status=VisitStatus.confirmed,
        )
        unrelated = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan,
            caregiver_id=replacement.id,
            scheduled_start=start + timedelta(hours=3),
            scheduled_end=start + timedelta(hours=4),
            status=VisitStatus.assigned,
        )
        session.add_all([visit, unrelated])
        await session.flush()
        visit_id, replacement_id, unrelated_id = visit.id, replacement.id, unrelated.id

    path = f"/v1/visits/{visit_id}"
    caregiver = tenant_a.headers(Role.caregiver)
    scheduler = tenant_a.headers(Role.scheduler)
    evidence = {
        "kind": "clock_in",
        "timestamp": datetime.now(UTC).isoformat(),
        "capture_method": "manual_exception",
        "exception_reason": "Synthetic offline capture",
        "client_local_uuid": "offline-review-test-in",
    }
    response = await client.post(path + "/offline-evidence", headers=caregiver, json=evidence)
    assert response.status_code == 409
    response = await client.post(
        f"/v1/visits/{unrelated_id}/offline-evidence", headers=caregiver, json=evidence
    )
    assert response.status_code == 403
    response = await client.post(
        path + "/assign",
        headers=scheduler,
        json={
            "caregiver_id": str(replacement_id),
            "expected_caregiver_id": str(tenant_a.caregiver_id),
            "replacement_reason": "Synthetic cover",
        },
    )
    assert response.status_code == 200, response.text

    response = await client.post(
        path + "/clock-in",
        headers={**caregiver, "Idempotency-Key": "offline-review-test-in"},
        json={
            "timestamp": evidence["timestamp"],
            "capture_method": "manual_exception",
            "client_local_uuid": evidence["client_local_uuid"],
        },
    )
    assert response.status_code == 403
    response = await client.post(path + "/offline-evidence", headers=scheduler, json=evidence)
    assert response.status_code == 403
    response = await client.post(
        path + "/offline-evidence", headers=tenant_b.headers(Role.caregiver), json=evidence
    )
    assert response.status_code == 404
    response = await client.post(
        path + "/offline-evidence",
        headers=caregiver,
        json={**evidence, "timestamp": "2026-12-01T08:00:00"},
    )
    assert response.status_code == 422
    response = await client.post(
        path + "/offline-evidence",
        headers=caregiver,
        json={**evidence, "timestamp": (datetime.now(UTC) + timedelta(days=1)).isoformat()},
    )
    assert response.status_code == 409
    response = await client.post(path + "/offline-evidence", headers=caregiver, json=evidence)
    assert response.status_code == 202, response.text
    receipt = response.json()
    assert set(receipt) == {"receipt_id", "status"}
    assert receipt["status"] == "received_for_review"
    response = await client.post(path + "/offline-evidence", headers=caregiver, json=evidence)
    assert response.status_code == 202 and response.json() == receipt
    response = await client.post(
        path + "/offline-evidence", headers=caregiver, json={**evidence, "kind": "clock_out"}
    )
    assert response.status_code == 409
    response = await client.post(
        path + "/offline-evidence",
        headers=caregiver,
        json={**evidence, "kind": "clock_out", "client_local_uuid": "offline-review-test-out"},
    )
    assert response.status_code == 202, response.text
    assert response.json()["receipt_id"] != receipt["receipt_id"]

    async with tenant_session(tenant_a.agency_id) as session:
        current = await session.get(ScheduledVisit, visit_id)
        assert current is not None
        assert current.caregiver_id == replacement_id and current.status == VisitStatus.assigned
        records = await session.execute(
            select(EVVRecord).where(EVVRecord.scheduled_visit_id == visit_id)
        )
        assert records.scalar_one_or_none() is None
        audit = list(
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == AuditAction.evv_offline_submitted.value
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(audit) == 2
        assert all(row.actor_user_id == tenant_a.owner_id for row in audit)
        assert all(
            row.after_state["evidence"]["capture_method"] == "manual_exception" for row in audit
        )
        cases = list(
            (
                await session.execute(
                    select(ComplianceException).where(
                        ComplianceException.rule_key == "evv.offline_assignment_dispute"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(cases) == 2
        case_id = cases[0].id
        assert all(case.details["evidence_status"] == "unverified" for case in cases)

    review = f"/v1/compliance-exceptions/{case_id}/offline-evidence"
    response = await client.get(review, headers=caregiver)
    assert response.status_code == 403
    response = await client.get(review, headers=tenant_b.headers(Role.scheduler))
    assert response.status_code == 404
    response = await client.get(review, headers=tenant_a.headers(Role.auditor))
    assert response.status_code == 200, response.text
    assert response.json()["caregiver_id"] == str(tenant_a.caregiver_id)
    assert response.json()["evidence"]["exception_reason"] == "Synthetic offline capture"
    assert response.json()["evidence"]["assignment_epoch"] is None
    assert response.json()["received_assignment_epoch"] == 1
    async with tenant_session(tenant_a.agency_id) as session:
        viewed = (
            await session.execute(
                select(AuditLog).where(AuditLog.action == AuditAction.evv_offline_viewed.value)
            )
        ).scalar_one()
        assert viewed.is_phi_access is True

    resolve = f"/v1/compliance-exceptions/{case_id}/resolve"
    response = await client.post(resolve, headers=scheduler, json={"note": "   "})
    assert response.status_code == 409
    response = await client.post(resolve, headers=scheduler, json={"note": "Reviewed with office"})
    assert response.status_code == 200
    response = await client.get(review, headers=scheduler)
    assert response.status_code == 200
    assert response.json()["resolution_note"] == "Reviewed with office"
    assert response.json()["resolved_at"] is not None
    response = await client.post(path + "/offline-evidence", headers=caregiver, json=evidence)
    assert response.status_code == 202 and response.json() == receipt


async def test_restored_caregiver_old_capture_is_review_only(
    client, tenant_a: TenantFixture
) -> None:
    _, plan = await make_client_with_plan(tenant_a, service_code=None)
    start = datetime.now(UTC) + timedelta(days=1)
    async with tenant_session(tenant_a.agency_id) as session:
        replacement = Caregiver(
            agency_id=tenant_a.agency_id,
            legal_name="Synthetic Cover",
            employment_status=EmploymentStatus.active,
            exclusion_check_status=ExclusionCheckStatus.cleared,
        )
        session.add(replacement)
        await session.flush()
        visit = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan,
            caregiver_id=tenant_a.caregiver_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
            status=VisitStatus.assigned,
        )
        session.add(visit)
        await session.flush()
        visit_id, replacement_id = visit.id, replacement.id

    path = f"/v1/visits/{visit_id}"
    caregiver = tenant_a.headers(Role.caregiver)
    scheduler = tenant_a.headers(Role.scheduler)

    async def epoch() -> int:
        response = await client.get("/v1/my-visits", headers=caregiver)
        assert response.status_code == 200, response.text
        return next(v["assignment_epoch"] for v in response.json() if v["id"] == str(visit_id))

    assert await epoch() == 0
    for old, new in (
        (tenant_a.caregiver_id, replacement_id),
        (replacement_id, tenant_a.caregiver_id),
    ):
        response = await client.post(
            path + "/assign",
            headers=scheduler,
            json={
                "caregiver_id": str(new),
                "expected_caregiver_id": str(old),
                "replacement_reason": "Synthetic replacement and restoration",
            },
        )
        assert response.status_code == 200, response.text
    assert await epoch() == 2

    timestamp = datetime.now(UTC).isoformat()
    for kind in ("clock_in", "clock_out"):
        key = f"stale-restored-{kind}"
        payload = {"timestamp": timestamp, "client_local_uuid": key, "assignment_epoch": 0}
        response = await client.post(
            path + "/" + kind.replace("_", "-"),
            headers={**caregiver, "Idempotency-Key": key},
            json=payload,
        )
        assert response.status_code == 403, response.text
        evidence = {**payload, "kind": kind, "capture_method": "manual_exception"}
        response = await client.post(path + "/offline-evidence", headers=caregiver, json=evidence)
        assert response.status_code == 202, response.text
        replay = await client.post(path + "/offline-evidence", headers=caregiver, json=evidence)
        assert replay.status_code == 202 and replay.json() == response.json()
        changed = await client.post(
            path + "/offline-evidence",
            headers=caregiver,
            json={**evidence, "assignment_epoch": 1},
        )
        assert changed.status_code == 409

    async with tenant_session(tenant_a.agency_id) as session:
        current = await session.get(ScheduledVisit, visit_id)
        assert current is not None and current.status == VisitStatus.assigned
        assert (
            await session.execute(select(EVVRecord).where(EVVRecord.scheduled_visit_id == visit_id))
        ).scalar_one_or_none() is None

    response = await client.post(
        path + "/clock-in",
        headers={**caregiver, "Idempotency-Key": "legacy-restored"},
        json={"timestamp": timestamp, "client_local_uuid": "legacy-restored"},
    )
    assert response.status_code == 403
    for reported_epoch in (2, 3):
        response = await client.post(
            path + "/offline-evidence",
            headers=caregiver,
            json={
                "kind": "clock_in",
                "timestamp": timestamp,
                "capture_method": "manual_exception",
                "client_local_uuid": f"invalid-review-generation-{reported_epoch}",
                "assignment_epoch": reported_epoch,
            },
        )
        assert response.status_code == 409
    response = await client.post(
        path + "/offline-evidence",
        headers=caregiver,
        json={
            "kind": "clock_in",
            "timestamp": timestamp,
            "capture_method": "manual_exception",
            "client_local_uuid": "legacy-restored",
        },
    )
    assert response.status_code == 202, response.text
    response = await client.post(
        path + "/clock-in",
        headers={**caregiver, "Idempotency-Key": "fresh-restored"},
        json={
            "timestamp": timestamp,
            "client_local_uuid": "fresh-restored",
            "assignment_epoch": 2,
        },
    )
    assert response.status_code == 201, response.text
    assert await epoch() == 2

    replay = await client.post(
        path + "/clock-in",
        headers={**caregiver, "Idempotency-Key": "fresh-restored"},
        json={
            "timestamp": timestamp,
            "client_local_uuid": "fresh-restored",
            "assignment_epoch": 2,
        },
    )
    assert replay.status_code == 201 and replay.json() == response.json()

    # Old clock-out evidence cannot complete a current-generation clock-in.
    response = await client.post(
        path + "/clock-out",
        headers={**caregiver, "Idempotency-Key": "old-after-fresh"},
        json={"timestamp": timestamp, "assignment_epoch": 0},
    )
    assert response.status_code == 403
    response = await client.post(
        path + "/clock-out",
        headers={**caregiver, "Idempotency-Key": "fresh-out"},
        json={"timestamp": timestamp, "assignment_epoch": 2},
    )
    assert response.status_code == 200, response.text
    assert await epoch() == 2
