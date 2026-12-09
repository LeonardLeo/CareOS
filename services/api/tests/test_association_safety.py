"""Association holds quarantine downstream review without changing accepted EVV."""

import asyncio
import uuid
from datetime import timedelta

from careos.modules.agency.models import Role
from tests.conftest import TenantFixture
from tests.test_correction_impact import _handoff, _select
from tests.test_correction_review import (
    close_source,
    evv_snapshot,
    make_completed_visit,
    make_reviewer,
    make_source,
    proposal,
)
from tests.test_reconciliation import _create, _decision, _endorse
from tests.test_recovery_association import _decision_body, _request


def _hold():
    return {
        "request_reference": str(uuid.uuid4()),
        "rationale": "Synthetic association discrepancy requires review.",
        "review_only_acknowledged": True,
    }


def _resolve(hold_id, outcome):
    return {
        "hold_id": hold_id,
        "outcome": outcome,
        "rationale": "Independent administrative safety decision.",
        "review_only_acknowledged": True,
    }


async def test_hold_invalidates_handoff_and_withdrawal_excludes_candidate(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    owner = tenant_a.headers()
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit, evv, start = await make_completed_visit(tenant_a)
    before = await evv_snapshot(tenant_a, evv)
    source = await make_source(client, owner, None)
    root = f"/v1/offline-recovery-cases/{source}"
    assoc = await client.post(root + "/association", headers=owner, json=_request(visit))
    assert assoc.status_code == 201
    linked = await client.post(
        root + "/association/decision",
        headers=reviewer,
        json=_decision_body(assoc.json()["request_id"]),
    )
    assert linked.status_code == 200
    await close_source(client, owner, source)
    original_proposal = proposal(start)
    case = await _create(client, owner, source, original_proposal)
    await _endorse(client, reviewer, case)
    other = await make_source(client, owner, visit)
    await close_source(client, owner, other)
    alternative = await _create(client, owner, other, proposal(start + timedelta(minutes=2)))
    await _endorse(client, reviewer, alternative)
    recon = f"/v1/visits/{visit}/correction-reconciliation"
    impact = f"/v1/visits/{visit}/correction-impact"
    await _select(client, reviewer, recon, case)
    first = (await client.get(impact, headers=reviewer)).json()
    handoff = await client.post(impact, headers=reviewer, json=_handoff(first))
    assert handoff.status_code == 201
    original = (await client.get(recon, headers=reviewer)).json()
    url = root + "/association-hold"
    body = _hold()
    denied = await client.post(url, headers=tenant_b.headers(), json=body)
    assert denied.status_code == 404
    for role in (Role.auditor, Role.caregiver, Role.billing_rcm):
        denied = await client.post(url, headers=tenant_a.headers(role), json=body)
        assert denied.status_code == 403
    accepted, retry = await asyncio.gather(
        client.post(url, headers=owner, json=body),
        client.post(url, headers=owner, json=body),
    )
    assert accepted.status_code == retry.status_code == 201, accepted.text
    assert accepted.json() == retry.json()
    hold_id = accepted.json()["hold_id"]
    assert (await client.post(url, headers=owner, json=_hold())).status_code == 409
    pending = (await client.get(recon, headers=reviewer)).json()
    assert pending["blockers"] == ["association_safety_hold"]
    assert pending["eligible_case_ids"] == []
    assert pending["latest_decision"]["current"] is False
    blocked = (await client.get(impact, headers=reviewer)).json()
    assert blocked["latest_handoff_current"] is False
    assert blocked["selected_case_id"] is None
    assert (await client.post(impact, headers=reviewer, json=_handoff(first))).status_code == 409
    denied = await client.post(
        f"/v1/correction-cases/{case}/supersede",
        headers=reviewer,
        json={"proposal": proposal(start + timedelta(minutes=3)), "supersession_reason": "Test"},
    )
    assert denied.status_code == 409
    exact = await client.post(
        f"/v1/compliance-exceptions/{source}/correction", headers=owner, json=original_proposal
    )
    assert exact.status_code == 201 and exact.json()["case_id"] == case
    upheld = _resolve(hold_id, "upheld")
    assert (await client.post(url + "/decision", headers=owner, json=upheld)).status_code == 403
    done = await client.post(url + "/decision", headers=reviewer, json=upheld)
    assert done.status_code == 200, done.text
    restored = (await client.get(recon, headers=reviewer)).json()
    assert restored["blockers"] == []
    assert restored["snapshot_token"] != original["snapshot_token"]
    assert restored["latest_decision"]["current"] is False
    await _select(client, reviewer, recon, case)
    second = await client.post(url, headers=owner, json=_hold())
    assert second.status_code == 201
    withdrawn = _resolve(second.json()["hold_id"], "withdrawn")
    done = await client.post(url + "/decision", headers=reviewer, json=withdrawn)
    assert done.status_code == 200, done.text
    replay = await client.post(url + "/decision", headers=reviewer, json=withdrawn)
    assert replay.status_code == 200 and replay.json() == done.json()
    detail = (await client.get(root, headers=owner)).json()
    assert detail["report"]["visit_id"] is None
    assert detail["association"]["decision"]["outcome"] == "confirmed"
    assert detail["effective_visit_id"] is None
    assert detail["association_hold"]["status"] == "withdrawn"
    correction = (await client.get(f"/v1/correction-cases/{case}", headers=reviewer)).json()
    assert correction["decision"]["outcome"] == "endorsed_for_external_review"
    assert correction["association_safety_status"] == "withdrawn"
    current = (await client.get(recon, headers=reviewer)).json()
    assert current["eligible_case_ids"] == [alternative]
    assert current["latest_decision"]["current"] is False
    assert current["blockers"] == []
    historical = next(row for row in current["sources"] if row["source_case_id"] == source)
    assert historical["association_safety_status"] == "withdrawn"
    assert historical["proposed_clock_in"] is None
    denied = await client.post(recon, headers=reviewer, json=_decision(current, case))
    assert denied.status_code == 409
    await _select(client, reviewer, recon, alternative)
    assert (await client.post(url, headers=owner, json=_hold())).status_code == 409
    denied = await client.post(root + "/association", headers=owner, json=_request(visit))
    assert denied.status_code == 409
    page = await client.get(url + "/history", headers=reviewer, params={"limit": 1})
    assert page.status_code == 200
    assert page.json()["items"][0]["status"] == "withdrawn"
    assert page.json()["next_before_sequence"] == 2
    older = await client.get(
        url + "/history", headers=reviewer, params={"limit": 1, "before_sequence": 2}
    )
    assert older.json()["items"][0]["status"] == "upheld"
    assert (await client.get(url + "/history", headers=tenant_b.headers())).status_code == 404
    assert await evv_snapshot(tenant_a, evv) == before


async def test_original_link_hold_blocks_closure_and_pending_endorsement(
    client, tenant_a: TenantFixture
) -> None:
    owner = tenant_a.headers()
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit, evv, start = await make_completed_visit(tenant_a)
    before = await evv_snapshot(tenant_a, evv)
    source = await make_source(client, owner, visit)
    root = f"/v1/offline-recovery-cases/{source}"
    url = root + "/association-hold"
    first = await client.post(url, headers=owner, json=_hold())
    assert first.status_code == 201
    closure = f"/v1/compliance-exceptions/{source}/resolve"
    referral = {"note": "Synthetic review.", "recovery_disposition": "referred_for_correction"}
    assert (await client.post(closure, headers=owner, json=referral)).status_code == 409
    upheld = await client.post(
        url + "/decision", headers=reviewer, json=_resolve(first.json()["hold_id"], "upheld")
    )
    assert upheld.status_code == 200
    await close_source(client, owner, source)
    case = await _create(client, owner, source, proposal(start))
    second = await client.post(url, headers=owner, json=_hold())
    assert second.status_code == 201
    endorsement = {
        "outcome": "endorsed_for_external_review",
        "note": "Synthetic review.",
        "review_only_acknowledged": True,
    }
    decision = f"/v1/correction-cases/{case}/decision"
    assert (await client.post(decision, headers=reviewer, json=endorsement)).status_code == 409
    withdrawn = await client.post(
        url + "/decision", headers=reviewer, json=_resolve(second.json()["hold_id"], "withdrawn")
    )
    assert withdrawn.status_code == 200
    assert (await client.post(decision, headers=reviewer, json=endorsement)).status_code == 409
    rejected = await client.post(
        decision, headers=reviewer, json={**endorsement, "outcome": "rejected"}
    )
    assert rejected.status_code == 200
    detail = (await client.get(root, headers=owner)).json()
    assert detail["report"]["visit_id"] == str(visit)
    assert detail["effective_visit_id"] is None
    current = (
        await client.get(f"/v1/visits/{visit}/correction-reconciliation", headers=reviewer)
    ).json()
    assert current["blockers"] == ["no_linked_sources"]
    assert current["eligible_case_ids"] == []
    assert await evv_snapshot(tenant_a, evv) == before
