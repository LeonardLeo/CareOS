"""Correction review is independently attributable and never applies a correction."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from careos.core.audit import AuditAction
from careos.db.session import privileged_session, tenant_session
from careos.modules.agency.models import AppUser, Role, UserStatus
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling.models import (
    CaptureMethod,
    ComplianceException,
    EVVRecord,
    ScheduledVisit,
    TransmissionStatus,
    VisitStatus,
)
from tests.conftest import TenantFixture, make_client_with_plan


async def make_reviewer(tenant: TenantFixture) -> uuid.UUID:
    async with privileged_session() as session:
        user = AppUser(
            agency_id=tenant.agency_id,
            email=f"reviewer-{uuid.uuid4().hex}@synthetic.test",
            role=Role.clinical_supervisor,
            status=UserStatus.active,
        )
        session.add(user)
        await session.flush()
        return user.id


async def make_completed_visit(tenant: TenantFixture) -> tuple[uuid.UUID, uuid.UUID, datetime]:
    _, plan = await make_client_with_plan(tenant, service_code=None)
    start = datetime.now(UTC) - timedelta(days=1)
    async with tenant_session(tenant.agency_id) as session:
        visit = ScheduledVisit(
            agency_id=tenant.agency_id,
            care_plan_id=plan,
            caregiver_id=tenant.caregiver_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
            status=VisitStatus.completed,
        )
        session.add(visit)
        await session.flush()
        evv = EVVRecord(
            agency_id=tenant.agency_id,
            scheduled_visit_id=visit.id,
            clock_in_time=start,
            clock_out_time=start + timedelta(hours=1),
            capture_method=CaptureMethod.manual_exception,
            transmission_status=TransmissionStatus.acknowledged,
            aggregator_key="synthetic-vendor-reference",
            transmission_attempts=1,
        )
        session.add(evv)
        await session.flush()
        return visit.id, evv.id, start


async def make_source(client, headers, visit_id: uuid.UUID | None) -> str:
    response = await client.post(
        "/v1/offline-recovery-cases",
        headers=headers,
        json={
            "office_reference": f"correction-{uuid.uuid4().hex}",
            "visit_id": str(visit_id) if visit_id else None,
            "reason": "delivery_refused",
            "note": "Synthetic evidence investigation.",
            "unverified_acknowledged": True,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["case_id"]


async def close_source(client, headers, source_id: str) -> None:
    response = await client.post(
        f"/v1/compliance-exceptions/{source_id}/resolve",
        headers=headers,
        json={
            "note": "Refer for independent assessment.",
            "recovery_disposition": "referred_for_correction",
        },
    )
    assert response.status_code == 200, response.text


def proposal(start: datetime) -> dict:
    return {
        "request_reference": str(uuid.uuid4()),
        "proposed_clock_in": (start - timedelta(minutes=5)).isoformat(),
        "proposed_clock_out": (start + timedelta(hours=1)).isoformat(),
        "reason": "Synthetic time discrepancy; supporting reference CASE-001.",
        "review_only_acknowledged": True,
    }


async def evv_snapshot(tenant: TenantFixture, evv_id: uuid.UUID) -> dict:
    async with tenant_session(tenant.agency_id) as session:
        evv = await session.get(EVVRecord, evv_id)
        assert evv is not None
        return {column.name: getattr(evv, column.name) for column in EVVRecord.__table__.columns}


async def test_independent_correction_review_never_applies_evv(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    scheduler = tenant_a.headers(Role.scheduler)
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit_id, evv_id, start = await make_completed_visit(tenant_a)
    before = await evv_snapshot(tenant_a, evv_id)
    source_id = await make_source(client, scheduler, visit_id)
    path = f"/v1/compliance-exceptions/{source_id}/correction"
    body = proposal(start)
    assert (await client.post(path, headers=scheduler, json=body)).status_code == 409
    await close_source(client, scheduler, source_id)

    for role in (Role.auditor, Role.caregiver, Role.billing_rcm):
        response = await client.post(path, headers=tenant_a.headers(role), json=body)
        assert response.status_code == 403
    response = await client.post(path, headers=tenant_b.headers(), json=body)
    assert response.status_code == 404
    for changes in (
        {"review_only_acknowledged": False},
        {"proposed_clock_out": body["proposed_clock_in"]},
        {"proposed_clock_in": "2026-01-01T09:00:00"},
        {"visit_id": str(visit_id)},
        {"caregiver_id": str(tenant_a.caregiver_id)},
    ):
        response = await client.post(path, headers=scheduler, json={**body, **changes})
        assert response.status_code == 422, response.text

    no_change = await client.post(
        path,
        headers=scheduler,
        json={**body, "proposed_clock_in": start.isoformat()},
    )
    assert no_change.status_code == 409
    created = await client.post(path, headers=scheduler, json=body)
    assert created.status_code == 201, created.text
    case_id = created.json()["case_id"]
    retry = await client.post(path, headers=scheduler, json=body)
    assert retry.status_code == 201 and retry.json() == created.json()
    changed = await client.post(path, headers=scheduler, json={**body, "reason": "Changed"})
    assert changed.status_code == 409

    source = await client.get(f"/v1/offline-recovery-cases/{source_id}", headers=scheduler)
    assert source.json()["correction_case_id"] == case_id
    case_url = f"/v1/correction-cases/{case_id}"
    detail = await client.get(case_url, headers=tenant_a.headers(Role.auditor))
    assert detail.status_code == 200, detail.text
    item = detail.json()
    assert item["source_case_id"] == source_id
    assert item["source_kind"] == "recovery"
    assert item["baseline"]["evv_id"] == str(evv_id)
    assert item["baseline"]["transmission_status"] == "acknowledged"
    assert item["decision"] is None
    assert item["applied"] is False
    assert "fingerprint" not in item and "aggregator_key" not in item["baseline"]

    decision = {
        "outcome": "endorsed_for_external_review",
        "note": "Independent external review requested; no accepted EVV change.",
        "review_only_acknowledged": True,
    }
    decide = case_url + "/decision"
    self_review = await client.post(decide, headers=tenant_a.headers(), json=decision)
    assert self_review.status_code == 403
    forbidden = await client.post(decide, headers=scheduler, json=decision)
    assert forbidden.status_code == 403
    foreign = await client.post(decide, headers=tenant_b.headers(), json=decision)
    assert foreign.status_code == 404
    bypass = await client.post(
        f"/v1/compliance-exceptions/{case_id}/resolve",
        headers=tenant_a.headers(),
        json={"note": "Bypass review"},
    )
    assert bypass.status_code == 409
    approved = await client.post(decide, headers=reviewer, json=decision)
    assert approved.status_code == 200, approved.text
    retry = await client.post(decide, headers=reviewer, json=decision)
    assert retry.status_code == 200 and retry.json() == approved.json()
    changed = await client.post(decide, headers=reviewer, json={**decision, "note": "Changed"})
    assert changed.status_code == 409
    detail = await client.get(case_url, headers=reviewer)
    assert detail.json()["decision"] == decision
    assert detail.json()["decided_by_user_id"] == str(reviewer_id)
    assert detail.json()["applied"] is False
    assert await evv_snapshot(tenant_a, evv_id) == before
    async with tenant_session(tenant_a.agency_id) as session:
        visit = await session.get(ScheduledVisit, visit_id)
        assert visit is not None and visit.status == VisitStatus.completed
        assert visit.caregiver_id == tenant_a.caregiver_id
        case = await session.get(ComplianceException, uuid.UUID(case_id))
        assert case is not None and case.resolved_at is not None
        entries = await session.execute(
            select(AuditLog).where(
                AuditLog.action.in_(
                    [
                        AuditAction.evv_correction_requested.value,
                        AuditAction.evv_correction_decided.value,
                    ]
                )
            )
        )
        assert len(entries.scalars().all()) == 2


async def test_stale_baseline_and_unlinked_source_cannot_be_endorsed(
    client, tenant_a: TenantFixture
) -> None:
    headers = tenant_a.headers(Role.scheduler)
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit_id, evv_id, start = await make_completed_visit(tenant_a)
    unlinked = await make_source(client, headers, None)
    await close_source(client, headers, unlinked)
    denied = await client.post(
        f"/v1/compliance-exceptions/{unlinked}/correction",
        headers=headers,
        json=proposal(start),
    )
    assert denied.status_code == 409
    source_id = await make_source(client, headers, visit_id)
    await close_source(client, headers, source_id)
    created = await client.post(
        f"/v1/compliance-exceptions/{source_id}/correction",
        headers=headers,
        json=proposal(start),
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["case_id"]
    async with tenant_session(tenant_a.agency_id) as session:
        evv = await session.get(EVVRecord, evv_id)
        assert evv is not None
        evv.transmission_attempts += 1
    after_change = await evv_snapshot(tenant_a, evv_id)
    decision = {
        "outcome": "endorsed_for_external_review",
        "note": "Synthetic independent assessment.",
        "review_only_acknowledged": True,
    }
    path = f"/v1/correction-cases/{case_id}/decision"
    refused = await client.post(path, headers=reviewer, json=decision)
    assert refused.status_code == 409
    rejected = await client.post(path, headers=reviewer, json={**decision, "outcome": "rejected"})
    assert rejected.status_code == 200, rejected.text
    assert await evv_snapshot(tenant_a, evv_id) == after_change


async def test_concurrent_proposals_and_decisions_are_serialized(
    client, tenant_a: TenantFixture
) -> None:
    headers = tenant_a.headers(Role.scheduler)
    reviewer_a = await make_reviewer(tenant_a)
    reviewer_b = await make_reviewer(tenant_a)
    review_headers = [
        {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer)}"}
        for reviewer in (reviewer_a, reviewer_b)
    ]
    visit_id, evv_id, start = await make_completed_visit(tenant_a)
    before = await evv_snapshot(tenant_a, evv_id)
    source_id = await make_source(client, headers, visit_id)
    await close_source(client, headers, source_id)
    path = f"/v1/compliance-exceptions/{source_id}/correction"
    body = proposal(start)
    first, second = await asyncio.gather(
        client.post(path, headers=headers, json=body),
        client.post(path, headers=headers, json=body),
    )
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    case_id = first.json()["case_id"]
    path = f"/v1/correction-cases/{case_id}/decision"
    decision = {
        "outcome": "endorsed_for_external_review",
        "note": "Independent assessment.",
        "review_only_acknowledged": True,
    }
    endorse, reject = await asyncio.gather(
        client.post(path, headers=review_headers[0], json=decision),
        client.post(path, headers=review_headers[1], json={**decision, "outcome": "rejected"}),
    )
    assert sorted([endorse.status_code, reject.status_code]) == [200, 409]
    async with tenant_session(tenant_a.agency_id) as session:
        cases = await session.execute(
            select(ComplianceException).where(
                ComplianceException.rule_key == "evv.correction_review_required"
            )
        )
        assert len(cases.scalars().all()) == 1
        entries = await session.execute(
            select(AuditLog).where(AuditLog.action == AuditAction.evv_correction_decided.value)
        )
        assert len(entries.scalars().all()) == 1
    assert await evv_snapshot(tenant_a, evv_id) == before


async def test_superseded_decision_remains_historical_and_requires_new_review(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    headers = tenant_a.headers(Role.scheduler)
    owner = tenant_a.headers()
    auditor = tenant_a.headers(Role.auditor)
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit_id, evv_id, start = await make_completed_visit(tenant_a)
    before = await evv_snapshot(tenant_a, evv_id)
    source_id = await make_source(client, headers, visit_id)
    await close_source(client, headers, source_id)
    original = proposal(start)
    create = f"/v1/compliance-exceptions/{source_id}/correction"
    response = await client.post(create, headers=headers, json=original)
    assert response.status_code == 201, response.text
    first = response.json()["case_id"]
    url = f"/v1/correction-cases/{first}"
    decision = {
        "outcome": "endorsed_for_external_review",
        "note": "Original independent assessment.",
        "review_only_acknowledged": True,
    }
    approved = await client.post(url + "/decision", headers=reviewer, json=decision)
    assert approved.status_code == 200, approved.text
    replacement = {
        "proposal": {**proposal(start), "reason": "New supporting reference CASE-002."},
        "supersession_reason": "Additional information received after original review.",
    }
    for role in (Role.scheduler, Role.auditor, Role.caregiver, Role.billing_rcm):
        denied = await client.post(
            url + "/supersede", headers=tenant_a.headers(role), json=replacement
        )
        assert denied.status_code == 403
    denied = await client.post(url + "/supersede", headers=tenant_b.headers(), json=replacement)
    assert denied.status_code == 404
    no_change = await client.post(
        url + "/supersede",
        headers=owner,
        json={
            **replacement,
            "proposal": {**original, "request_reference": str(uuid.uuid4())},
        },
    )
    assert no_change.status_code == 409
    blank = await client.post(
        url + "/supersede", headers=owner, json={**replacement, "supersession_reason": " "}
    )
    assert blank.status_code == 422

    revised = await client.post(url + "/supersede", headers=owner, json=replacement)
    assert revised.status_code == 201, revised.text
    second = revised.json()["case_id"]
    assert first != second
    original_replay = await client.post(create, headers=headers, json=original)
    assert original_replay.status_code == 201
    assert original_replay.json()["case_id"] == first
    replay = await client.post(url + "/supersede", headers=owner, json=replacement)
    assert replay.status_code == 201 and replay.json() == revised.json()
    different = await client.post(
        url + "/supersede", headers=owner, json={**replacement, "supersession_reason": "Changed"}
    )
    assert different.status_code == 409

    historical = (await client.get(url, headers=auditor)).json()
    assert historical["review_status"] == "superseded"
    assert historical["revision"] == 1
    assert historical["decision"] == decision
    assert historical["decided_by_user_id"] == str(reviewer_id)
    assert historical["superseded_by_case_id"] == second
    assert historical["applied"] is False
    current_url = f"/v1/correction-cases/{second}"
    current = (await client.get(current_url, headers=auditor)).json()
    assert current["revision"] == 2
    assert current["review_status"] == "pending"
    assert current["previous_case_id"] == first
    assert current["decision"] is None
    assert current["supersession_reason"] == replacement["supersession_reason"]
    assert current["baseline"] == historical["baseline"]
    for key in ("proposed_clock_in", "proposed_clock_out"):
        assert datetime.fromisoformat(current["proposal"][key]) == datetime.fromisoformat(
            replacement["proposal"][key]
        )
    for key in ("request_reference", "reason", "review_only_acknowledged"):
        assert current["proposal"][key] == replacement["proposal"][key]
    assert current["applied"] is False
    denied = await client.post(current_url + "/decision", headers=owner, json=decision)
    assert denied.status_code == 403
    source = (await client.get(f"/v1/offline-recovery-cases/{source_id}", headers=auditor)).json()
    assert source["correction_case_id"] == second

    register = "/v1/correction-cases"
    rows = await client.get(
        register, headers=auditor, params={"status": "all", "reference": source_id}
    )
    assert rows.status_code == 200, rows.text
    items = rows.json()["items"]
    assert {item["case_id"] for item in items} == {first, second}
    assert all("proposal" not in item and "baseline" not in item for item in items)
    rows = await client.get(register, headers=auditor, params={"reference": source_id})
    assert [item["case_id"] for item in rows.json()["items"]] == [second]
    rows = await client.get(
        register, headers=auditor, params={"status": "superseded", "reference": source_id}
    )
    assert [item["case_id"] for item in rows.json()["items"]] == [first]
    rows = await client.get(register, headers=tenant_b.headers(), params={"status": "all"})
    assert rows.json()["items"] == []
    rows = await client.get(register, headers=tenant_a.headers(Role.caregiver))
    assert rows.status_code == 403

    # A replacement cannot reuse an older request reference in the same chain.
    reused = await client.post(
        current_url + "/supersede",
        headers=owner,
        json={**replacement, "proposal": {**original, "reason": "Changed again"}},
    )
    assert reused.status_code == 409
    reviewed = await client.post(current_url + "/decision", headers=reviewer, json=decision)
    assert reviewed.status_code == 200, reviewed.text
    assert await evv_snapshot(tenant_a, evv_id) == before
    async with tenant_session(tenant_a.agency_id) as session:
        entries = await session.execute(
            select(AuditLog).where(AuditLog.action == AuditAction.evv_correction_superseded.value)
        )
        assert len(entries.scalars().all()) == 1


async def test_competing_replacements_and_stale_pending_revision(
    client, tenant_a: TenantFixture
) -> None:
    owner = tenant_a.headers()
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit_id, evv_id, start = await make_completed_visit(tenant_a)
    source_id = await make_source(client, owner, visit_id)
    await close_source(client, owner, source_id)
    original = proposal(start)
    response = await client.post(
        f"/v1/compliance-exceptions/{source_id}/correction", headers=owner, json=original
    )
    assert response.status_code == 201
    first = response.json()["case_id"]
    url = f"/v1/correction-cases/{first}"
    async with tenant_session(tenant_a.agency_id) as session:
        evv = await session.get(EVVRecord, evv_id)
        assert evv is not None
        evv.transmission_attempts += 1
    before = await evv_snapshot(tenant_a, evv_id)
    replacement = {
        "proposal": {**original, "request_reference": str(uuid.uuid4())},
        "supersession_reason": "Refresh changed baseline.",
    }
    other = {**replacement, "proposal": proposal(start)}
    first_result, second_result = await asyncio.gather(
        client.post(url + "/supersede", headers=owner, json=replacement),
        client.post(url + "/supersede", headers=owner, json=other),
    )
    assert sorted([first_result.status_code, second_result.status_code]) == [201, 409]
    winner = first_result if first_result.status_code == 201 else second_result
    second = winner.json()["case_id"]
    decision = {
        "outcome": "endorsed_for_external_review",
        "note": "Review refreshed baseline.",
        "review_only_acknowledged": True,
    }
    obsolete = await client.post(url + "/decision", headers=reviewer, json=decision)
    assert obsolete.status_code == 409
    reviewed = await client.post(
        f"/v1/correction-cases/{second}/decision", headers=reviewer, json=decision
    )
    assert reviewed.status_code == 200, reviewed.text
    assert await evv_snapshot(tenant_a, evv_id) == before
    old = (await client.get(url, headers=owner)).json()
    assert old["review_status"] == "superseded" and old["decision"] is None
    rows = await client.get(
        "/v1/correction-cases", headers=owner, params={"status": "all", "limit": 1}
    )
    assert rows.json()["has_more"] and len(rows.json()["items"]) == 1
    next_page = await client.get(
        "/v1/correction-cases", headers=owner, params={"status": "all", "limit": 1, "offset": 1}
    )
    assert next_page.json()["items"][0]["case_id"] != rows.json()["items"][0]["case_id"]
    assert not next_page.json()["has_more"]
