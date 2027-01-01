"""Independent association of unlinked evidence, preserving the original report."""

import asyncio
import uuid
from datetime import timedelta

from sqlalchemy import select

from careos.core.audit import AuditAction
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling.models import ScheduledVisit
from tests.conftest import TenantFixture
from tests.test_correction_review import (
    close_source,
    evv_snapshot,
    make_completed_visit,
    make_reviewer,
    make_source,
    proposal,
)
from tests.test_reconciliation import _create, _decision, _endorse


def _request(visit_id):
    return {
        "request_reference": str(uuid.uuid4()),
        "visit_id": str(visit_id),
        "rationale": "Synthetic documented candidate association.",
        "unverified_acknowledged": True,
    }


def _decision_body(request_id, outcome="confirmed"):
    return {
        "request_id": request_id,
        "outcome": outcome,
        "rationale": "Independent administrative review; no care acceptance.",
        "unverified_acknowledged": True,
    }


async def test_association_preserves_intake_and_invalidates_reconciliation(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    owner = tenant_a.headers()
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit, evv, start = await make_completed_visit(tenant_a)
    other, _, _ = await make_completed_visit(tenant_a)
    foreign_visit, _, _ = await make_completed_visit(tenant_b)
    before = await evv_snapshot(tenant_a, evv)
    linked = await make_source(client, owner, visit)
    await close_source(client, owner, linked)
    first = await _create(client, owner, linked, proposal(start))
    await _endorse(client, reviewer, first)
    recon = f"/v1/visits/{visit}/correction-reconciliation"
    original = (await client.get(recon, headers=reviewer)).json()
    decision = await client.post(recon, headers=reviewer, json=_decision(original, first))
    assert decision.status_code == 201
    source = await make_source(client, owner, None)
    root = f"/v1/offline-recovery-cases/{source}"
    url = root + "/association"
    body = _request(visit)
    for role in (Role.auditor, Role.caregiver, Role.billing_rcm):
        denied = await client.post(url, headers=tenant_a.headers(role), json=body)
        assert denied.status_code == 403
    denied = await client.post(url, headers=tenant_b.headers(), json=body)
    assert denied.status_code == 404
    denied = await client.post(url, headers=owner, json=_request(foreign_visit))
    assert denied.status_code == 404
    denied = await client.post(url, headers=owner, json={**body, "identity_verified": True})
    assert denied.status_code == 422
    accepted, replay = await asyncio.gather(
        client.post(url, headers=owner, json=body),
        client.post(url, headers=owner, json=body),
    )
    assert accepted.status_code == replay.status_code == 201, accepted.text
    assert accepted.json() == replay.json()
    request_id = accepted.json()["request_id"]
    competing = await client.post(url, headers=owner, json=_request(other))
    assert competing.status_code == 409
    pending = (await client.get(recon, headers=reviewer)).json()
    assert "pending_association" in pending["blockers"]
    assert pending["latest_decision"]["current"] is False
    assert pending["eligible_case_ids"] == []
    assert (await client.get(root, headers=owner)).json()["effective_visit_id"] is None
    closed = await client.post(
        f"/v1/compliance-exceptions/{source}/resolve",
        headers=owner,
        json={"note": "Premature closure.", "recovery_disposition": "external_followup"},
    )
    assert closed.status_code == 409
    confirm = _decision_body(request_id)
    denied = await client.post(url + "/decision", headers=owner, json=confirm)
    assert denied.status_code == 403
    rejected = _decision_body(request_id, "rejected")
    result = await client.post(url + "/decision", headers=reviewer, json=rejected)
    assert result.status_code == 200, result.text
    after = (await client.get(recon, headers=reviewer)).json()
    assert after["blockers"] == []
    assert after["snapshot_token"] != original["snapshot_token"]
    assert after["latest_decision"]["current"] is False
    assert len(after["sources"]) == 1
    # Rejection cannot reactivate the previous decision even though the source set is the same.
    again = await client.post(url, headers=owner, json=_request(visit))
    assert again.status_code == 201, again.text
    second = again.json()["request_id"]
    confirmed = _decision_body(second)
    done = await client.post(url + "/decision", headers=reviewer, json=confirmed)
    assert done.status_code == 200, done.text
    retry = await client.post(url + "/decision", headers=reviewer, json=confirmed)
    assert retry.status_code == 200 and retry.json() == done.json()
    old_retry = await client.post(url + "/decision", headers=reviewer, json=rejected)
    assert old_retry.status_code == 200
    detail = (await client.get(root, headers=reviewer)).json()
    assert detail["report"]["visit_id"] is None
    assert detail["effective_visit_id"] == str(visit)
    assert detail["association"]["decision"] == confirmed
    history = await client.get(url + "/history", headers=reviewer, params={"limit": 1})
    assert history.status_code == 200, history.text
    assert history.json()["items"][0]["sequence"] == 2
    assert history.json()["next_before_sequence"] == 2
    old = await client.get(
        url + "/history", headers=reviewer, params={"limit": 1, "before_sequence": 2}
    )
    assert old.json()["items"][0]["decision"] == rejected
    assert old.json()["next_before_sequence"] is None
    denied = await client.post(url, headers=owner, json=_request(other))
    assert denied.status_code == 409
    await close_source(client, owner, source)
    referred = (await client.get(recon, headers=reviewer)).json()
    assert referred["blockers"] == ["missing_referred_proposal"]
    correction = await _create(client, owner, source, proposal(start))
    await _endorse(client, reviewer, correction)
    ready = (await client.get(recon, headers=reviewer)).json()
    assert set(ready["eligible_case_ids"]) == {first, correction}
    assert await evv_snapshot(tenant_a, evv) == before
    async with tenant_session(tenant_a.agency_id) as session:
        rows = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == AuditAction.evv_recovery_association_decided.value
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 2
        assert all(row.after_state["identity_verified"] is False for row in rows)


async def test_association_stale_candidate_and_original_link_cannot_be_replaced(
    client, tenant_a: TenantFixture
) -> None:
    owner = tenant_a.headers()
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit, evv, _ = await make_completed_visit(tenant_a)
    before = await evv_snapshot(tenant_a, evv)
    original = await make_source(client, owner, visit)
    denied = await client.post(
        f"/v1/offline-recovery-cases/{original}/association", headers=owner, json=_request(visit)
    )
    assert denied.status_code == 409
    source = await make_source(client, owner, None)
    url = f"/v1/offline-recovery-cases/{source}/association"
    competing = await asyncio.gather(
        client.post(url, headers=owner, json=_request(visit)),
        client.post(url, headers=owner, json=_request(visit)),
    )
    assert sorted(result.status_code for result in competing) == [201, 409]
    winner = next(result for result in competing if result.status_code == 201)
    request_id = winner.json()["request_id"]
    async with tenant_session(tenant_a.agency_id) as session:
        row = await session.get(ScheduledVisit, visit)
        assert row is not None
        row.scheduled_end += timedelta(minutes=1)
    denied = await client.post(url + "/decision", headers=reviewer, json=_decision_body(request_id))
    assert denied.status_code == 409
    detail = (await client.get(f"/v1/offline-recovery-cases/{source}", headers=reviewer)).json()
    assert detail["association"]["candidate_current"] is False
    denied = await client.post(url + "/decision", headers=owner, json=_decision_body(request_id))
    assert denied.status_code == 403
    rejected = await client.post(
        url + "/decision", headers=reviewer, json=_decision_body(request_id, "rejected")
    )
    assert rejected.status_code == 200
    fresh = await client.post(url, headers=owner, json=_request(visit))
    assert fresh.status_code == 201
    confirmed = await client.post(
        url + "/decision", headers=reviewer, json=_decision_body(fresh.json()["request_id"])
    )
    assert confirmed.status_code == 200
    assert await evv_snapshot(tenant_a, evv) == before
