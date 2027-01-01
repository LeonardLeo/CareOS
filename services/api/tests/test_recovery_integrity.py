"""External digest observations never establish file authenticity or erase mismatches."""

import asyncio
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from careos.core.audit import AuditAction
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling.models import ComplianceException
from tests.conftest import TenantFixture
from tests.test_correction_review import (
    evv_snapshot,
    make_completed_visit,
    make_reviewer,
    make_source,
    proposal,
)
from tests.test_reconciliation import _create, _endorse


def _registration():
    return {
        "event_reference": str(uuid.uuid4()),
        "kind": "external_artifact_registered",
        "note": "Synthetic external artifact metadata.",
        "artifact_reference": "artifact-01",
        "sha256": "a" * 64,
        "custodian_reference": "office-01",
    }


def _observation(sequence, digest="a"):
    return {
        "observation_reference": str(uuid.uuid4()),
        "artifact_reference": "artifact-01",
        "custody_sequence": sequence,
        "observed_sha256": digest * 64,
        "rationale": "Independent synthetic digest observation only.",
        "unverified_acknowledged": True,
    }


async def test_digest_observations_stale_transfer_and_permanent_mismatch(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    owner = tenant_a.headers()
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit, evv, _ = await make_completed_visit(tenant_a)
    before = await evv_snapshot(tenant_a, evv)
    source = await make_source(client, owner, visit)
    root = f"/v1/offline-recovery-cases/{source}"
    url = root + "/integrity"
    event = _registration()
    registered = await client.post(root + "/events", headers=owner, json=event)
    assert registered.status_code == 201, registered.text
    initial = (await client.get(url, headers=reviewer)).json()
    assert initial["referral_blocked"] is True
    assert initial["artifacts"][0]["latest_observation"] is None
    assert initial["artifacts"][0]["file_verified_by_server"] is False
    resolve = f"/v1/compliance-exceptions/{source}/resolve"
    referral = {"note": "Synthetic review.", "recovery_disposition": "referred_for_correction"}
    assert (await client.post(resolve, headers=owner, json=referral)).status_code == 409

    obs = _observation(1, "A")
    for role in (Role.scheduler, Role.auditor, Role.caregiver, Role.billing_rcm):
        denied = await client.post(url, headers=tenant_a.headers(role), json=obs)
        assert denied.status_code == 403
    denied = await client.post(url, headers=owner, json=obs)
    assert denied.status_code == 403
    denied = await client.post(url, headers=tenant_b.headers(), json=obs)
    assert denied.status_code == 404
    denied = await client.get(url, headers=tenant_b.headers())
    assert denied.status_code == 404
    denied = await client.post(url, headers=reviewer, json={**obs, "file_verified_by_server": True})
    assert denied.status_code == 422
    first, retry = await asyncio.gather(
        client.post(url, headers=reviewer, json=obs),
        client.post(url, headers=reviewer, json=obs),
    )
    assert first.status_code == retry.status_code == 201, first.text
    assert first.json() == retry.json()
    assert first.json()["matches_reported_digest"] is True
    assert first.json()["file_verified_by_server"] is False
    view = (await client.get(url, headers=owner)).json()
    assert view["referral_blocked"] is False
    assert view["artifacts"][0]["observation_current"] is True

    transfer = {
        **event,
        "event_reference": str(uuid.uuid4()),
        "kind": "external_transfer_recorded",
        "custodian_reference": "office-02",
        "previous_custodian_reference": "office-01",
    }
    moved = await client.post(root + "/events", headers=owner, json=transfer)
    assert moved.status_code == 201, moved.text
    stale = (await client.get(url, headers=reviewer)).json()
    assert stale["referral_blocked"] is True
    assert stale["artifacts"][0]["observation_current"] is False
    denied = await client.post(url, headers=reviewer, json=_observation(1))
    assert denied.status_code == 409
    replay = await client.post(url, headers=reviewer, json=obs)
    assert replay.status_code == 201 and replay.json() == first.json()
    mismatch = await client.post(url, headers=reviewer, json=_observation(2, "b"))
    assert mismatch.status_code == 201, mismatch.text
    assert mismatch.json()["matches_reported_digest"] is False
    match = await client.post(url, headers=reviewer, json=_observation(2))
    assert match.status_code == 201, match.text
    current = (await client.get(url, headers=reviewer)).json()
    assert current["artifacts"][0]["observation_current"] is True
    assert current["artifacts"][0]["mismatch_recorded"] is True
    assert current["referral_blocked"] is True
    assert (await client.post(resolve, headers=owner, json=referral)).status_code == 409
    page = await client.get(url + "/history", headers=reviewer, params={"limit": 1})
    assert page.status_code == 200
    assert page.json()["items"][0]["sequence"] == 3
    assert page.json()["next_before_sequence"] == 3
    old = await client.get(
        url + "/history", headers=reviewer, params={"limit": 1, "before_sequence": 3}
    )
    assert old.json()["items"][0]["matches_reported_digest"] is False
    assert (await client.get(url + "/history", headers=tenant_b.headers())).status_code == 404
    closed = await client.post(
        resolve,
        headers=owner,
        json={"note": "Escalate digest mismatch.", "recovery_disposition": "external_followup"},
    )
    assert closed.status_code == 200, closed.text
    late = await client.post(url, headers=reviewer, json=_observation(2))
    assert late.status_code == 409
    assert await evv_snapshot(tenant_a, evv) == before
    async with tenant_session(tenant_a.agency_id) as session:
        entries = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == AuditAction.evv_recovery_digest_observed.value
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(entries) == 3
        assert all(entry.after_state["file_verified_by_server"] is False for entry in entries)


async def test_current_matching_observation_permits_review_only_referral(
    client, tenant_a: TenantFixture
) -> None:
    owner = tenant_a.headers()
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit, evv, start = await make_completed_visit(tenant_a)
    before = await evv_snapshot(tenant_a, evv)
    source = await make_source(client, owner, visit)
    root = f"/v1/offline-recovery-cases/{source}"
    event = _registration()
    registered = await client.post(root + "/events", headers=owner, json=event)
    assert registered.status_code == 201
    # A different actor cannot hijack an existing custody event reference.
    other = await client.post(root + "/events", headers=reviewer, json=event)
    assert other.status_code == 409
    observed = await client.post(root + "/integrity", headers=reviewer, json=_observation(1))
    assert observed.status_code == 201
    closed = await client.post(
        f"/v1/compliance-exceptions/{source}/resolve",
        headers=owner,
        json={"note": "Refer for review.", "recovery_disposition": "referred_for_correction"},
    )
    assert closed.status_code == 200, closed.text
    case = await _create(client, owner, source, proposal(start))
    await _endorse(client, reviewer, case)
    assert await evv_snapshot(tenant_a, evv) == before


async def test_legacy_referred_report_cannot_bypass_integrity_gate(
    client, tenant_a: TenantFixture
) -> None:
    owner = tenant_a.headers()
    visit, evv, start = await make_completed_visit(tenant_a)
    before = await evv_snapshot(tenant_a, evv)
    source = await make_source(client, owner, visit)
    root = f"/v1/offline-recovery-cases/{source}"
    registered = await client.post(root + "/events", headers=owner, json=_registration())
    assert registered.status_code == 201
    # Simulate a report closed under the previous schema/behaviour, before the new gate.
    async with tenant_session(tenant_a.agency_id) as session:
        case = await session.get(ComplianceException, uuid.UUID(source))
        assert case is not None
        case.resolved_at = datetime.now(UTC)
        case.resolved_by_user_id = tenant_a.owner_id
        case.details = {**case.details, "recovery_disposition": "referred_for_correction"}
    denied = await client.post(
        f"/v1/compliance-exceptions/{source}/correction", headers=owner, json=proposal(start)
    )
    assert denied.status_code == 409
    recon = await client.get(f"/v1/visits/{visit}/correction-reconciliation", headers=owner)
    assert recon.status_code == 200, recon.text
    assert "recovery_integrity_blocked" in recon.json()["blockers"]
    assert recon.json()["eligible_case_ids"] == []
    assert await evv_snapshot(tenant_a, evv) == before
