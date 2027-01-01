"""Visit-wide correction reconciliation is review-only and fail-closed."""

import asyncio
import uuid
from datetime import timedelta

from sqlalchemy import select

from careos.core.audit import AuditAction
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling.models import EVVRecord
from tests.conftest import TenantFixture
from tests.test_correction_review import (
    close_source,
    evv_snapshot,
    make_completed_visit,
    make_reviewer,
    make_source,
    proposal,
)


async def _create(client, headers, source, body):
    response = await client.post(
        f"/v1/compliance-exceptions/{source}/correction", headers=headers, json=body
    )
    assert response.status_code == 201, response.text
    return response.json()["case_id"]


async def _endorse(client, headers, case_id):
    response = await client.post(
        f"/v1/correction-cases/{case_id}/decision",
        headers=headers,
        json={
            "outcome": "endorsed_for_external_review",
            "note": "Synthetic individual review.",
            "review_only_acknowledged": True,
        },
    )
    assert response.status_code == 200, response.text


def _decision(view, candidate=None):
    return {
        "request_reference": str(uuid.uuid4()),
        "snapshot_token": view["snapshot_token"],
        "outcome": "selected_for_external_review" if candidate else "no_candidate_selected",
        "selected_case_id": candidate,
        "rationale": "Reviewed all linked sources; separate external review only.",
        "review_only_acknowledged": True,
    }


async def test_reconciliation_competing_proposals_and_invalidation(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    owner = tenant_a.headers()
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit, evv, start = await make_completed_visit(tenant_a)
    before = await evv_snapshot(tenant_a, evv)
    url = f"/v1/visits/{visit}/correction-reconciliation"
    empty = (await client.get(url, headers=owner)).json()
    assert empty["blockers"] == ["no_linked_sources"]
    foreign = await client.get(url, headers=tenant_b.headers())
    assert foreign.status_code == 404
    for role in (Role.caregiver, Role.billing_rcm):
        denied = await client.get(url, headers=tenant_a.headers(role))
        assert denied.status_code == 403

    source1 = await make_source(client, owner, visit)
    source2 = await make_source(client, owner, visit)
    await make_source(client, owner, None)
    blocked = (await client.get(url, headers=reviewer)).json()
    assert blocked["blockers"] == ["open_source"]
    assert len(blocked["sources"]) == 2
    await close_source(client, owner, source1)
    await close_source(client, owner, source2)
    referred = (await client.get(url, headers=reviewer)).json()
    assert referred["blockers"] == ["missing_referred_proposal"]
    first = await _create(client, owner, source1, proposal(start))
    second = await _create(client, owner, source2, proposal(start + timedelta(minutes=10)))
    pending = (await client.get(url, headers=reviewer)).json()
    assert pending["blockers"] == ["pending_proposal"]
    assert pending["distinct_candidate_times"] == 2
    assert pending["eligible_case_ids"] == []
    denied = await client.post(url, headers=reviewer, json=_decision(pending, first))
    assert denied.status_code == 409
    await _endorse(client, reviewer, first)
    await _endorse(client, reviewer, second)

    ready = (await client.get(url, headers=reviewer)).json()
    assert ready["blockers"] == []
    assert ready["distinct_candidate_times"] == 2
    assert set(ready["eligible_case_ids"]) == {first, second}
    assert ready["applied"] is False
    for role in (Role.scheduler, Role.auditor, Role.billing_rcm, Role.caregiver):
        denied = await client.post(
            url, headers=tenant_a.headers(role), json=_decision(ready, first)
        )
        assert denied.status_code == 403
    self_review = await client.post(url, headers=owner, json=_decision(ready, first))
    assert self_review.status_code == 403
    invalid = await client.post(url, headers=reviewer, json=_decision(ready, str(uuid.uuid4())))
    assert invalid.status_code == 409
    stale = await client.post(url, headers=reviewer, json=_decision(pending, first))
    assert stale.status_code == 409
    data = _decision(ready, first)
    accepted, retry = await asyncio.gather(
        client.post(url, headers=reviewer, json=data),
        client.post(url, headers=reviewer, json=data),
    )
    assert accepted.status_code == retry.status_code == 201
    assert accepted.json() == retry.json()
    competing = await client.post(url, headers=reviewer, json=_decision(ready, second))
    assert competing.status_code == 409
    current = (await client.get(url, headers=owner)).json()
    assert current["latest_decision"]["current"] is True
    assert current["latest_decision"]["decision"]["selected_case_id"] == first
    assert await evv_snapshot(tenant_a, evv) == before

    # New linked evidence invalidates the previous snapshot, not its audit record.
    new_source = await make_source(client, owner, visit)
    after = (await client.get(url, headers=reviewer)).json()
    assert "open_source" in after["blockers"]
    assert after["latest_decision"]["current"] is False
    assert after["latest_decision"]["decision"] == data
    assert after["snapshot_token"] != ready["snapshot_token"]
    replay = await client.post(url, headers=reviewer, json=data)
    assert replay.status_code == 201 and replay.json() == accepted.json()
    close = await client.post(
        f"/v1/compliance-exceptions/{new_source}/resolve",
        headers=owner,
        json={"note": "Duplicate synthetic report.", "recovery_disposition": "duplicate_report"},
    )
    assert close.status_code == 200
    new_view = (await client.get(url, headers=reviewer)).json()
    none = await client.post(url, headers=reviewer, json=_decision(new_view))
    assert none.status_code == 201, none.text
    final = (await client.get(url, headers=reviewer)).json()
    assert final["latest_decision"]["sequence"] == 2
    assert final["latest_decision"]["current"]
    assert final["latest_decision"]["decision"]["outcome"] == "no_candidate_selected"
    history = await client.get(
        url + "/history", headers=tenant_a.headers(Role.auditor), params={"limit": 1}
    )
    assert history.status_code == 200, history.text
    assert history.json()["items"][0]["sequence"] == 2
    assert history.json()["next_before_sequence"] == 2
    page2 = await client.get(
        url + "/history", headers=owner, params={"limit": 1, "before_sequence": 2}
    )
    assert page2.json()["items"][0]["sequence"] == 1
    assert page2.json()["next_before_sequence"] is None
    assert "snapshot" not in page2.json()["items"][0]
    assert "rationale" not in page2.json()["items"][0]
    old_id = accepted.json()["decision_id"]
    historical = await client.get(url + "/history/" + old_id, headers=owner)
    assert historical.status_code == 200, historical.text
    assert historical.json()["snapshot"]["snapshot_token"] == ready["snapshot_token"]
    assert historical.json()["snapshot"]["sources"] == ready["sources"]
    assert historical.json()["decision"] == data
    assert historical.json()["applied"] is False
    foreign_history = await client.get(url + "/history/" + old_id, headers=tenant_b.headers())
    assert foreign_history.status_code == 404
    wrong_id = await client.get(url + "/history/" + str(uuid.uuid4()), headers=owner)
    assert wrong_id.status_code == 404
    assert await evv_snapshot(tenant_a, evv) == before
    async with tenant_session(tenant_a.agency_id) as session:
        result = await session.execute(
            select(AuditLog).where(AuditLog.action == AuditAction.evv_reconciliation_recorded.value)
        )
        entries = result.scalars().all()
        assert len(entries) == 2
        assert all(entry.after_state["applied"] is False for entry in entries)


async def test_reconciliation_stale_endorsement_and_supersession(
    client, tenant_a: TenantFixture
) -> None:
    owner = tenant_a.headers()
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit, evv, start = await make_completed_visit(tenant_a)
    source = await make_source(client, owner, visit)
    await close_source(client, owner, source)
    first = await _create(client, owner, source, proposal(start))
    await _endorse(client, reviewer, first)
    url = f"/v1/visits/{visit}/correction-reconciliation"
    view = (await client.get(url, headers=reviewer)).json()
    assert view["eligible_case_ids"] == [first]
    async with tenant_session(tenant_a.agency_id) as session:
        record = await session.get(EVVRecord, evv)
        assert record is not None
        record.transmission_attempts += 1
    before = await evv_snapshot(tenant_a, evv)
    stale = (await client.get(url, headers=reviewer)).json()
    assert stale["blockers"] == ["stale_endorsement"]
    assert stale["eligible_case_ids"] == []
    denied = await client.post(url, headers=reviewer, json=_decision(stale, first))
    assert denied.status_code == 409
    replaced = await client.post(
        f"/v1/correction-cases/{first}/supersede",
        headers=owner,
        json={"proposal": proposal(start), "supersession_reason": "Refresh changed baseline."},
    )
    assert replaced.status_code == 201, replaced.text
    second = replaced.json()["case_id"]
    await _endorse(client, reviewer, second)
    current = (await client.get(url, headers=reviewer)).json()
    assert current["eligible_case_ids"] == [second]
    assert current["sources"][0]["correction_revision"] == 2
    denied = await client.post(url, headers=reviewer, json=_decision(current, first))
    assert denied.status_code == 409
    allowed = await client.post(url, headers=reviewer, json=_decision(current, second))
    assert allowed.status_code == 201, allowed.text
    assert await evv_snapshot(tenant_a, evv) == before
