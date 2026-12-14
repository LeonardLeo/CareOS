"""Historical reconstruction and gateway outbox safety on real PostgreSQL."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from careos.core.audit import AuditAction, record_audit
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.scheduling import schedule_notices
from careos.modules.scheduling.models import ScheduledVisit, VisitStatus
from careos.modules.webhooks.models import WebhookDelivery, WebhookEvent
from tests.conftest import TenantFixture, make_client_with_plan


async def test_historical_notice_backfill_is_reviewed_and_not_delivered(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    _, plan = await make_client_with_plan(tenant_a, service_code=None)
    start = datetime.now(UTC) + timedelta(days=2)
    async with tenant_session(tenant_a.agency_id) as session:
        visit = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
            status=VisitStatus.cancelled,
            required_tasks=[],
        )
        session.add(visit)
        await session.flush()
        source = await record_audit(
            session,
            principal=tenant_a.principal(),
            agency_id=tenant_a.agency_id,
            action=AuditAction.visit_cancelled,
            entity_type="scheduled_visit",
            entity_id=visit.id,
            before_state={"status": "assigned", "caregiver_id": str(tenant_a.caregiver_id)},
            after_state={
                "status": "cancelled",
                "caregiver_id": None,
                "replacement_visit_id": str(uuid.uuid4()),
            },
        )
        source_id, occurred = str(source.id), source.occurred_at
    url = f"/v1/caregivers/{tenant_a.caregiver_id}/schedule-changes"
    request = {
        "start": (occurred - timedelta(minutes=1)).isoformat(),
        "end": datetime.now(UTC).isoformat(),
    }
    headers = tenant_a.headers()
    backfill = url + "/backfill"
    denied = await client.post(backfill, headers=tenant_a.headers(Role.scheduler), json=request)
    assert denied.status_code == 403
    foreign = await client.post(backfill, headers=tenant_b.headers(), json=request)
    assert foreign.status_code == 404
    preview = await client.post(backfill, headers=headers, json=request)
    assert preview.status_code == 200, preview.text
    result = preview.json()
    assert result["created"] == 0 and result["unverifiable"] == 0
    assert result["items"][0]["source_audit_id"] == source_id
    assert result["items"][0]["historical_only"] is True
    assert (await client.get(url, headers=headers)).json()["items"] == []
    payload = {**request, "expected_token": result["snapshot_token"]}
    first, second = await asyncio.gather(
        client.post(backfill, headers=headers, json=payload),
        client.post(backfill, headers=headers, json=payload),
    )
    assert sorted([first.status_code, second.status_code]) == [200, 409]
    history = await client.get(url, headers=headers, params={"unread_only": "false"})
    assert len(history.json()["items"]) == 1
    item = history.json()["items"][0]
    assert item["historical_only"] is True and item["receipt_id"] is None
    assert datetime.fromisoformat(item["original_change_at"]) == occurred
    assert (await client.get(url, headers=headers)).json()["items"] == []
    caregiver = tenant_a.headers(Role.caregiver)
    inbox = await client.get("/v1/my-schedule-changes", headers=caregiver)
    assert inbox.json()["items"] == []
    ack_url = f"/v1/my-schedule-changes/{item['notice_id']}/acknowledge"
    assert (await client.post(ack_url, headers=caregiver)).status_code == 404
    replay = await client.post(backfill, headers=headers, json=request)
    assert replay.json()["items"] == []
    async with tenant_session(tenant_a.agency_id) as session:
        rows = await session.execute(select(WebhookDelivery))
        assert rows.scalars().all() == []


async def test_gateway_opt_in_and_transactional_notice(
    client, tenant_a: TenantFixture
) -> None:
    for events in (
        [WebhookEvent.caregiver_schedule_changed.value],
        [WebhookEvent.evv_transmission_acknowledged.value],
    ):
        result = await client.post(
            "/v1/webhooks",
            headers=tenant_a.headers(),
            json={"url": "https://synthetic.example.test/receiver", "events": events},
        )
        assert result.status_code == 201, result.text
    start = datetime.now(UTC) + timedelta(days=1)
    recipient = tenant_a.caregiver_id
    assert recipient is not None

    async def issue(session):
        await schedule_notices.issue(
            session,
            principal=tenant_a.principal(),
            caregiver_id=recipient,
            visit_id=uuid.uuid4(),
            start=start,
            end=start + timedelta(hours=1),
            kind="assignment_replaced",
            source_audit_id=uuid.uuid4(),
        )

    with pytest.raises(RuntimeError, match="synthetic rollback"):
        async with tenant_session(tenant_a.agency_id) as session:
            await issue(session)
            raise RuntimeError("synthetic rollback")
    async with tenant_session(tenant_a.agency_id) as session:
        assert (await session.execute(select(WebhookDelivery))).scalars().all() == []
        await issue(session)
    async with tenant_session(tenant_a.agency_id) as session:
        delivery = (await session.execute(select(WebhookDelivery))).scalar_one()
        assert delivery.event == WebhookEvent.caregiver_schedule_changed
        assert set(delivery.payload) == {"notice_id", "caregiver_id", "status"}
        assert delivery.payload["caregiver_id"] == str(recipient)
        assert delivery.payload["status"] == "review_required"
    inbox = await client.get("/v1/my-schedule-changes", headers=tenant_a.headers(Role.caregiver))
    assert len(inbox.json()["items"]) == 1
    assert inbox.json()["items"][0]["notice_id"] == delivery.payload["notice_id"]
