"""Phase-one impact handoff never calculates or executes financial corrections."""

import asyncio
import uuid
from decimal import Decimal

from sqlalchemy import select

from careos.core.audit import AuditAction
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.billing.models import (
    Authorization,
    Claim,
    ClaimLine,
    ClaimStatus,
    PayerContract,
    Remittance,
)
from careos.modules.scheduling.models import EVVRecord, ScheduledVisit, TransmissionStatus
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


def _handoff(view):
    return {
        "request_reference": str(uuid.uuid4()),
        "snapshot_token": view["snapshot_token"],
        "rationale": "Internal review only; external records and financial impact not verified.",
        "review_only_acknowledged": True,
    }


async def _select(client, headers, url, case_id):
    view = (await client.get(url, headers=headers)).json()
    decision = await client.post(url, headers=headers, json=_decision(view, case_id))
    assert decision.status_code == 201, decision.text
    return decision.json()["decision_id"]


async def test_impact_acknowledged_record_immutable_handoff_and_history(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    owner = tenant_a.headers()
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit, evv, start = await make_completed_visit(tenant_a)
    before = await evv_snapshot(tenant_a, evv)
    url = f"/v1/visits/{visit}/correction-impact"
    recon = f"/v1/visits/{visit}/correction-reconciliation"
    initial = (await client.get(url, headers=owner)).json()
    assert initial["exposure"]["exposure"] == "acknowledged"
    assert initial["timing"]["recorded_duration_seconds"] == 3600
    assert initial["timing"]["proposed_duration_seconds"] is None
    assert initial["timing"]["duration_delta_seconds"] is None
    assert initial["selected_case_id"] is None
    assert "no_current_reconciliation" in initial["handoff_blockers"]
    blocked = await client.post(url, headers=reviewer, json=_handoff(initial))
    assert blocked.status_code == 409
    foreign = await client.get(url, headers=tenant_b.headers())
    assert foreign.status_code == 404
    for role in (Role.caregiver, Role.billing_rcm):
        denied = await client.get(url, headers=tenant_a.headers(role))
        assert denied.status_code == 403

    source = await make_source(client, owner, visit)
    await close_source(client, owner, source)
    case = await _create(client, owner, source, proposal(start))
    await _endorse(client, reviewer, case)
    reconciliation_id = await _select(client, reviewer, recon, case)
    response = await client.get(url, headers=reviewer)
    assert response.status_code == 200, response.text
    view = response.json()
    assert view["reconciliation_decision_id"] == reconciliation_id
    assert view["selected_case_id"] == case
    assert view["handoff_blockers"] == []
    assert view["execution_allowed"] is False
    assert view["applied"] is False
    assert len(view["execution_blockers"]) == 6
    assert view["exposure"]["financial_impact_assessed"] is False
    assert view["exposure"]["external_records_verified"] is False
    assert view["exposure"]["vendor_reference_present"] is True
    assert view["exposure"]["transmission_attempts"] == 1
    assert view["timing"]["proposed_duration_seconds"] == 3900
    assert view["timing"]["duration_delta_seconds"] == 300
    assert view["timing"]["clock_in_delta_seconds"] == -300
    assert view["timing"]["clock_out_delta_seconds"] == 0
    assert "aggregator_key" not in view["exposure"]
    assert "aggregator_response_payload" not in view["exposure"]
    for role in (Role.scheduler, Role.auditor, Role.caregiver, Role.billing_rcm):
        denied = await client.post(url, headers=tenant_a.headers(role), json=_handoff(view))
        assert denied.status_code == 403
    bad = await client.post(
        url, headers=reviewer, json={**_handoff(view), "execution_allowed": True}
    )
    assert bad.status_code == 422
    payload = _handoff(view)
    result, retry = await asyncio.gather(
        client.post(url, headers=reviewer, json=payload),
        client.post(url, headers=reviewer, json=payload),
    )
    assert result.status_code == retry.status_code == 201, result.text
    assert result.json() == retry.json()
    record_id = result.json()["assessment_id"]
    competing = await client.post(url, headers=owner, json=_handoff(view))
    assert competing.status_code == 409
    foreign_write = await client.post(url, headers=tenant_b.headers(), json=payload)
    assert foreign_write.status_code == 404
    latest = (await client.get(url, headers=owner)).json()
    assert latest["latest_handoff_current"] is True
    assert latest["latest_handoff"]["assessment_id"] == record_id
    assert latest["latest_handoff"]["snapshot"]["timing"] == view["timing"]
    assert await evv_snapshot(tenant_a, evv) == before

    new_source = await make_source(client, owner, visit)
    changed = (await client.get(url, headers=reviewer)).json()
    assert changed["latest_handoff_current"] is False
    assert changed["selected_case_id"] is None
    assert changed["timing"]["duration_delta_seconds"] is None
    assert changed["snapshot_token"] != view["snapshot_token"]
    stale = await client.post(url, headers=reviewer, json=_handoff(view))
    assert stale.status_code == 409
    replay = await client.post(url, headers=reviewer, json=payload)
    assert replay.status_code == 201 and replay.json() == result.json()
    close = await client.post(
        f"/v1/compliance-exceptions/{new_source}/resolve",
        headers=owner,
        json={"note": "Duplicate synthetic report.", "recovery_disposition": "duplicate_report"},
    )
    assert close.status_code == 200
    await _select(client, reviewer, recon, case)
    refreshed = (await client.get(url, headers=reviewer)).json()
    result2 = await client.post(url, headers=reviewer, json=_handoff(refreshed))
    assert result2.status_code == 201, result2.text
    auditor = tenant_a.headers(Role.auditor)
    page = await client.get(url + "/history", headers=auditor, params={"limit": 1})
    assert page.status_code == 200
    assert page.json()["items"][0]["sequence"] == 2
    assert page.json()["next_before_sequence"] == 2
    page2 = await client.get(
        url + "/history", headers=auditor, params={"limit": 1, "before_sequence": 2}
    )
    assert page2.json()["items"][0]["assessment_id"] == record_id
    assert page2.json()["next_before_sequence"] is None
    assert "snapshot" not in page2.json()["items"][0]
    history = await client.get(url + "/history/" + record_id, headers=auditor)
    assert history.status_code == 200, history.text
    assert history.json()["snapshot"]["snapshot_token"] == view["snapshot_token"]
    assert history.json()["snapshot"]["execution_allowed"] is False
    assert history.json()["handoff"] == payload
    foreign_history = await client.get(url + "/history/" + record_id, headers=tenant_b.headers())
    assert foreign_history.status_code == 404
    other_visit, _, _ = await make_completed_visit(tenant_a)
    wrong = await client.get(
        f"/v1/visits/{other_visit}/correction-impact/history/{record_id}", headers=owner
    )
    assert wrong.status_code == 404
    assert await evv_snapshot(tenant_a, evv) == before
    async with tenant_session(tenant_a.agency_id) as session:
        entries = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == AuditAction.evv_correction_impact_recorded.value
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(entries) == 2


async def test_impact_transmission_exposure_is_conservative(
    client, tenant_a: TenantFixture
) -> None:
    owner = tenant_a.headers()
    visit, evv, _ = await make_completed_visit(tenant_a)
    url = f"/v1/visits/{visit}/correction-impact"
    async with tenant_session(tenant_a.agency_id) as session:
        row = await session.get(EVVRecord, evv)
        assert row is not None
        row.transmission_status = TransmissionStatus.pending
        row.transmission_attempts = 0
        row.aggregator_key = None
    local = (await client.get(url, headers=owner)).json()
    assert local["exposure"]["exposure"] == "local_record_no_transmission_evidence"
    assert local["execution_allowed"] is False
    async with tenant_session(tenant_a.agency_id) as session:
        row = await session.get(EVVRecord, evv)
        assert row is not None
        row.transmission_attempts = 1
    attempted = (await client.get(url, headers=owner)).json()
    assert attempted["exposure"]["exposure"] == "possible_external_exposure"
    assert attempted["snapshot_token"] != local["snapshot_token"]
    assert attempted["exposure"]["external_records_verified"] is False
    async with tenant_session(tenant_a.agency_id) as session:
        row = await session.get(EVVRecord, evv)
        assert row is not None
        await session.delete(row)
    missing = (await client.get(url, headers=owner)).json()
    assert missing["exposure"]["exposure"] == "no_local_record"
    assert missing["timing"]["recorded_duration_seconds"] is None
    assert missing["timing"]["duration_delta_seconds"] is None
    assert missing["execution_allowed"] is False


async def test_impact_no_candidate_selected_never_enables_handoff(
    client, tenant_a: TenantFixture
) -> None:
    owner = tenant_a.headers()
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit, _, start = await make_completed_visit(tenant_a)
    source = await make_source(client, owner, visit)
    await close_source(client, owner, source)
    case = await _create(client, owner, source, proposal(start))
    await _endorse(client, reviewer, case)
    recon = f"/v1/visits/{visit}/correction-reconciliation"
    await _select(client, reviewer, recon, None)
    url = f"/v1/visits/{visit}/correction-impact"
    view = (await client.get(url, headers=reviewer)).json()
    assert view["reconciliation_current"] is True
    assert view["handoff_blockers"] == ["no_selected_candidate"]
    assert view["selected_case_id"] is None
    blocked = await client.post(url, headers=reviewer, json=_handoff(view))
    assert blocked.status_code == 409


async def test_impact_handoff_preserves_existing_financial_lineage(
    client, tenant_a: TenantFixture
) -> None:
    # Disposable fixtures exercise noninterference with the reserved Phase 3 schema.
    # No Phase 3 business logic, amount calculation, or runtime financial query is added.
    owner = tenant_a.headers()
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit_id, evv_id, start = await make_completed_visit(tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        visit = await session.get(ScheduledVisit, visit_id)
        assert visit is not None
        payer = PayerContract(
            agency_id=tenant_a.agency_id,
            payer_name="SYNTHETIC-PRIVATE-PAYER",
            payer_type="medicaid_waiver",
            state_code="NY",
            edi_connection_config={"route": "SYNTHETIC-PRIVATE-ROUTE"},
        )
        session.add(payer)
        await session.flush()
        authorization = Authorization(
            agency_id=tenant_a.agency_id,
            care_plan_id=visit.care_plan_id,
            payer_contract_id=payer.id,
            authorized_units=Decimal("100.00"),
            units_used=Decimal("17.25"),
            auth_start=start.date(),
            authorization_number="SYNTHETIC-PRIVATE-AUTH",
        )
        claim = Claim(
            agency_id=tenant_a.agency_id,
            payer_contract_id=payer.id,
            status=ClaimStatus.paid,
            total_billed_amount=Decimal("123.45"),
            edi_837_payload="SYNTHETIC-PRIVATE-837",
        )
        session.add_all([authorization, claim])
        await session.flush()
        visit.authorization_id = authorization.id
        line = ClaimLine(
            agency_id=tenant_a.agency_id,
            claim_id=claim.id,
            scheduled_visit_id=visit.id,
            authorization_id=authorization.id,
            billed_units=Decimal("4.00"),
            billed_amount=Decimal("123.45"),
        )
        remittance = Remittance(
            agency_id=tenant_a.agency_id,
            claim_id=claim.id,
            paid_amount=Decimal("112.34"),
            edi_835_payload="SYNTHETIC-PRIVATE-835",
        )
        session.add_all([line, remittance])
        await session.flush()
        targets = [
            (ScheduledVisit, visit_id),
            (EVVRecord, evv_id),
            (PayerContract, payer.id),
            (Authorization, authorization.id),
            (Claim, claim.id),
            (ClaimLine, line.id),
            (Remittance, remittance.id),
        ]

    async def capture():
        snapshots = []
        async with tenant_session(tenant_a.agency_id) as session:
            for model, row_id in targets:
                row = await session.get(model, row_id)
                assert row is not None
                snapshots.append(
                    {column.name: getattr(row, column.name) for column in model.__table__.columns}
                )
        return snapshots

    before = await capture()
    source = await make_source(client, owner, visit_id)
    await close_source(client, owner, source)
    case = await _create(client, owner, source, proposal(start))
    await _endorse(client, reviewer, case)
    recon = f"/v1/visits/{visit_id}/correction-reconciliation"
    await _select(client, reviewer, recon, case)
    url = f"/v1/visits/{visit_id}/correction-impact"
    response = await client.get(url, headers=reviewer)
    assert response.status_code == 200, response.text
    view = response.json()
    assert view["exposure"]["authorization_link_present"] is True
    assert view["exposure"]["financial_impact_assessed"] is False
    assert view["execution_allowed"] is False
    assert "SYNTHETIC-PRIVATE-" not in response.text
    assert "billed_amount" not in response.text
    assert "units_used" not in response.text
    accepted = await client.post(url, headers=reviewer, json=_handoff(view))
    assert accepted.status_code == 201, accepted.text
    history = await client.get(
        url + "/history/" + accepted.json()["assessment_id"], headers=reviewer
    )
    assert history.status_code == 200
    assert "SYNTHETIC-PRIVATE-" not in history.text
    assert await capture() == before
