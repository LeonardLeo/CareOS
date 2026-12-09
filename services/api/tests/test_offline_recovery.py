"""Staff recovery intake never authenticates old evidence or changes care records."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from careos.core.audit import AuditAction
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling.models import (
    ComplianceException,
    EVVRecord,
    ScheduledVisit,
    VisitStatus,
)
from tests.conftest import TenantFixture, make_client_with_plan


async def make_visit(tenant: TenantFixture) -> uuid.UUID:
    _, plan = await make_client_with_plan(tenant, service_code=None)
    start = datetime.now(UTC) + timedelta(days=1)
    async with tenant_session(tenant.agency_id) as session:
        visit = ScheduledVisit(
            agency_id=tenant.agency_id,
            care_plan_id=plan,
            caregiver_id=tenant.caregiver_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
            status=VisitStatus.assigned,
        )
        session.add(visit)
        await session.flush()
        return visit.id


def report(reference: str = "OFFICE-1234") -> dict:
    return {
        "office_reference": reference,
        "reason": "unlinked_evidence",
        "note": "Preserve device; arrange authorized inspection.",
        "unverified_acknowledged": True,
    }


async def test_recovery_without_identity_is_audited_and_idempotent(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    path = "/v1/offline-recovery-cases"
    headers = tenant_a.headers(Role.scheduler)
    payload = report()

    for role in (Role.caregiver, Role.auditor, Role.billing_rcm):
        response = await client.post(path, headers=tenant_a.headers(role), json=payload)
        assert response.status_code == 403
    response = await client.post(path, json=payload)
    assert response.status_code == 401
    for changes in (
        {"unverified_acknowledged": False},
        {"note": "  "},
        {"office_reference": "not a reference"},
        {"caregiver_id": str(tenant_a.caregiver_id)},
        {"geo": {"lat": 1, "lng": 1}},
    ):
        response = await client.post(path, headers=headers, json={**payload, **changes})
        assert response.status_code == 422, response.text

    first = await client.post(path, headers=headers, json=payload)
    assert first.status_code == 201, first.text
    receipt = first.json()
    assert receipt["status"] == "recorded_for_assistance"
    replay = await client.post(
        path, headers=tenant_a.headers(Role.owner_admin), json=report("office-1234")
    )
    assert replay.status_code == 201 and replay.json() == receipt
    changed = await client.post(path, headers=headers, json={**payload, "note": "Changed"})
    assert changed.status_code == 409

    case_url = path + "/" + receipt["case_id"]
    denied = await client.get(case_url, headers=tenant_a.headers(Role.caregiver))
    assert denied.status_code == 403
    denied = await client.get(case_url, headers=tenant_b.headers(Role.scheduler))
    assert denied.status_code == 404

    detail = await client.get(case_url, headers=tenant_a.headers(Role.auditor))
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["report"]["office_reference"] == "office-1234"
    assert body["report"]["visit_id"] is None
    assert body["report"]["device_action_reference"] is None
    assert "caregiver_id" not in body["report"]
    assert body["recorded_by_user_id"] == str(tenant_a.owner_id)
    assert body["resolved_at"] is None

    resolve = f"/v1/compliance-exceptions/{receipt['case_id']}/resolve"
    empty = await client.post(resolve, headers=headers, json={"note": "  "})
    assert empty.status_code == 409
    forbidden = await client.post(
        resolve, headers=tenant_a.headers(Role.auditor), json={"note": "Not permitted"}
    )
    assert forbidden.status_code == 403
    missing = await client.post(resolve, headers=headers, json={"note": "Escalated externally"})
    assert missing.status_code == 409
    closed = await client.post(
        resolve,
        headers=headers,
        json={"note": "Escalated externally", "recovery_disposition": "external_followup"},
    )
    assert closed.status_code == 200, closed.text
    replay = await client.post(path, headers=headers, json=payload)
    assert replay.status_code == 201 and replay.json() == receipt
    detail = await client.get(case_url, headers=headers)
    assert detail.json()["resolution_note"] == "Escalated externally"
    assert detail.json()["disposition"] == "external_followup"
    assert detail.json()["resolved_at"] is not None

    async with tenant_session(tenant_a.agency_id) as session:
        cases_result = await session.execute(
            select(ComplianceException).where(
                ComplianceException.rule_key == "evv.offline_recovery_required"
            )
        )
        cases = cases_result.scalars().all()
        assert len(cases) == 1
        assert cases[0].details["report_status"] == "unverified"
        assert "note" not in cases[0].details
        reports_result = await session.execute(
            select(AuditLog).where(AuditLog.action == AuditAction.evv_recovery_reported.value)
        )
        reports = reports_result.scalars().all()
        assert len(reports) == 1
        reads_result = await session.execute(
            select(AuditLog).where(AuditLog.action == AuditAction.evv_recovery_viewed.value)
        )
        reads = reads_result.scalars().all()
        assert len(reads) == 2 and all(row.is_phi_access for row in reads)
        assert (await session.execute(select(EVVRecord))).scalar_one_or_none() is None

    other = await client.post(path, headers=tenant_b.headers(Role.scheduler), json=payload)
    assert other.status_code == 201
    assert other.json()["case_id"] != receipt["case_id"]


async def test_recovery_visit_link_is_tenant_scoped_and_does_not_change_visit(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    own_visit = await make_visit(tenant_a)
    foreign_visit = await make_visit(tenant_b)
    path = "/v1/offline-recovery-cases"
    headers = tenant_a.headers(Role.clinical_supervisor)
    payload = {
        **report("OFFICE-5678"),
        "reason": "delivery_refused",
        "device_action_reference": "local-1234",
    }
    rejected = await client.post(
        path, headers=headers, json={**payload, "visit_id": str(foreign_visit)}
    )
    assert rejected.status_code == 404
    accepted = await client.post(
        path, headers=headers, json={**payload, "visit_id": str(own_visit)}
    )
    assert accepted.status_code == 201, accepted.text
    detail = await client.get(path + "/" + accepted.json()["case_id"], headers=headers)
    assert detail.json()["report"]["visit_id"] == str(own_visit)
    assert detail.json()["report"]["device_action_reference"] == "local-1234"
    async with tenant_session(tenant_a.agency_id) as session:
        visit = await session.get(ScheduledVisit, own_visit)
        assert visit is not None
        assert visit.caregiver_id == tenant_a.caregiver_id
        assert visit.status == VisitStatus.assigned
        assert (await session.execute(select(EVVRecord))).scalar_one_or_none() is None



async def test_recovery_history_filters_and_custody_metadata(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    path = "/v1/offline-recovery-cases"
    headers = tenant_a.headers(Role.scheduler)
    auditor = tenant_a.headers(Role.auditor)
    first = await client.post(path, headers=headers, json=report("CASE-1001"))
    second = await client.post(path, headers=headers, json=report("CASE-1002"))
    foreign = await client.post(
        path, headers=tenant_b.headers(Role.scheduler), json=report("CASE-1001")
    )
    assert first.status_code == second.status_code == foreign.status_code == 201
    case_id = first.json()["case_id"]
    case_url = f"{path}/{case_id}"
    event_url = case_url + "/events"
    result = await client.get(path, headers=auditor, params={"status": "all", "limit": 1})
    assert result.status_code == 200
    assert result.json()["has_more"]
    assert len(result.json()["items"]) == 1
    result = await client.get(
        path, headers=auditor, params={"status": "all", "reference": "CASE-1001"}
    )
    items = result.json()["items"]
    assert len(items) == 1 and items[0]["case_id"] == case_id
    assert "note" not in items[0] and "device_action_reference" not in items[0]
    assert (await client.get(path, headers=tenant_a.headers(Role.caregiver))).status_code == 403

    event = {
        "event_reference": str(uuid.uuid4()),
        "kind": "external_artifact_registered",
        "note": "External approved storage; provenance not verified.",
        "artifact_reference": "artifact-01",
        "sha256": "a" * 64,
        "custodian_reference": "office-01",
    }
    transfer = {
        **event,
        "event_reference": str(uuid.uuid4()),
        "kind": "external_transfer_recorded",
        "custodian_reference": "office-02",
        "previous_custodian_reference": "office-01",
    }
    for role in (Role.auditor, Role.caregiver, Role.billing_rcm):
        denied = await client.post(event_url, headers=tenant_a.headers(role), json=event)
        assert denied.status_code == 403
    denied = await client.post(
        event_url, headers=tenant_b.headers(Role.scheduler), json=event
    )
    assert denied.status_code == 404
    invalid = await client.post(event_url, headers=headers, json={**event, "sha256": "abc"})
    assert invalid.status_code == 422
    invalid = await client.post(event_url, headers=headers, json={**event, "raw_data": "test"})
    assert invalid.status_code == 422
    invalid = await client.post(event_url, headers=headers, json=transfer)
    assert invalid.status_code == 409
    registered = await client.post(event_url, headers=headers, json=event)
    assert registered.status_code == 201, registered.text
    replay = await client.post(event_url, headers=headers, json=event)
    assert replay.status_code == 201 and replay.json() == registered.json()
    changed = await client.post(event_url, headers=headers, json={**event, "note": "Changed"})
    assert changed.status_code == 409
    duplicate = await client.post(
        event_url, headers=headers, json={**event, "event_reference": str(uuid.uuid4())}
    )
    assert duplicate.status_code == 409
    bad_transfer = await client.post(
        event_url, headers=headers, json={**transfer, "sha256": "b" * 64}
    )
    assert bad_transfer.status_code == 409
    wrong_source = await client.post(
        event_url, headers=headers, json={**transfer, "previous_custodian_reference": "office-99"}
    )
    assert wrong_source.status_code == 409
    moved = await client.post(event_url, headers=headers, json=transfer)
    assert moved.status_code == 201, moved.text
    detail = await client.get(case_url, headers=auditor)
    assert detail.status_code == 200
    assert len(detail.json()["events"]) == 2
    assert detail.json()["events"][0]["event"]["kind"] == "external_transfer_recorded"
    assert [item["sequence"] for item in detail.json()["events"]] == [2, 1]
    stale_source = await client.post(
        event_url,
        headers=headers,
        json={**transfer, "event_reference": str(uuid.uuid4()), "custodian_reference": "office-03"},
    )
    assert stale_source.status_code == 409

    resolve = f"/v1/compliance-exceptions/{case_id}/resolve"
    done = await client.post(
        resolve,
        headers=headers,
        json={"note": "External custody logged", "recovery_disposition": "external_followup"},
    )
    assert done.status_code == 200, done.text
    late = await client.post(
        event_url, headers=headers, json={**transfer, "event_reference": str(uuid.uuid4())}
    )
    assert late.status_code == 409
    replay = await client.post(event_url, headers=headers, json=transfer)
    assert replay.status_code == 201 and replay.json() == moved.json()
    closed = await client.get(path, headers=auditor, params={"status": "closed"})
    assert [item["case_id"] for item in closed.json()["items"]] == [case_id]
    assert closed.json()["items"][0]["disposition"] == "external_followup"
    opened = await client.get(path, headers=auditor, params={"status": "open"})
    assert [item["case_id"] for item in opened.json()["items"]] == [second.json()["case_id"]]
    async with tenant_session(tenant_a.agency_id) as session:
        entries = await session.execute(
            select(AuditLog).where(
                AuditLog.action == AuditAction.evv_recovery_event_recorded.value
            )
        )
        assert len(entries.scalars().all()) == 2
        assert (await session.execute(select(EVVRecord))).scalar_one_or_none() is None
