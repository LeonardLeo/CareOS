"""Historical reconstruction and gateway outbox safety on real PostgreSQL."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from careos.core.audit import AuditAction, record_audit
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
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
    assert result["items"][0]["time_basis"] == "retained_visit"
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
    assert item["source_audit_id"] == source_id
    assert item["time_basis"] == "retained_visit"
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
        reviews = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action
                        == AuditAction.caregiver_schedule_change_backfill_reviewed.value
                    )
                )
            )
            .scalars()
            .all()
        )
        modes = sorted(row.after_state["mode"] for row in reviews)
        assert modes == ["preview", "preview", "record"]
        assert all(row.is_phi_access for row in reviews)


async def test_gateway_opt_in_and_transactional_notice(client, tenant_a: TenantFixture) -> None:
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



async def test_backfill_binds_unverifiable_sources_and_uses_original_times(
    client, tenant_a: TenantFixture
) -> None:
    _, plan = await make_client_with_plan(tenant_a, service_code=None)
    now = datetime.now(UTC)
    original = now + timedelta(days=1)
    historical_at = now - timedelta(hours=2)
    async with tenant_session(tenant_a.agency_id) as session:
        visit = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan,
            scheduled_start=original + timedelta(hours=4),
            scheduled_end=original + timedelta(hours=5),
            status=VisitStatus.cancelled,
            required_tasks=[],
        )
        session.add(visit)
        await session.flush()
        visit_id = visit.id
        source = AuditLog(
            agency_id=tenant_a.agency_id,
            action=AuditAction.visit_cancelled.value,
            entity_type="scheduled_visit",
            entity_id=visit_id,
            occurred_at=historical_at,
            before_state={
                "status": "assigned",
                "caregiver_id": str(tenant_a.caregiver_id),
                "scheduled_start": original.isoformat(),
                "scheduled_end": (original + timedelta(hours=1)).isoformat(),
            },
            after_state={"caregiver_id": None, "replacement_visit_id": str(uuid.uuid4())},
        )
        session.add(source)
        await session.flush()
        source_id = str(source.id)
        legacy_source = AuditLog(
            agency_id=tenant_a.agency_id,
            action=AuditAction.visit_cancelled.value,
            entity_type="scheduled_visit",
            entity_id=visit_id,
            occurred_at=historical_at - timedelta(minutes=1),
            before_state={"status": "assigned", "caregiver_id": str(tenant_a.caregiver_id)},
            after_state={"caregiver_id": None, "replacement_visit_id": str(uuid.uuid4())},
        )
        legacy_notice = AuditLog(
            agency_id=tenant_a.agency_id,
            action=schedule_notices.ISSUED.value,
            entity_type=schedule_notices.ENTITY,
            entity_id=tenant_a.caregiver_id,
            occurred_at=legacy_source.occurred_at,
            after_state={
                "visit_id": str(visit_id),
                "kind": "assignment_released",
                "scheduled_start": original.isoformat(),
                "scheduled_end": (original + timedelta(hours=1)).isoformat(),
            },
        )
        session.add_all([legacy_source, legacy_notice])
    url = f"/v1/caregivers/{tenant_a.caregiver_id}/schedule-changes/backfill"
    request = {
        "start": (now - timedelta(days=1)).isoformat(),
        "end": now.isoformat(),
    }
    headers = tenant_a.headers()
    first = (await client.post(url, headers=headers, json=request)).json()
    assert first["unverifiable"] == 0 and len(first["items"]) == 1
    assert first["items"][0]["source_audit_id"] == source_id
    assert first["items"][0]["time_basis"] == "source_audit"
    assert datetime.fromisoformat(first["items"][0]["scheduled_start"]) == original

    # An additional delayed audit changes the reviewed evidence even though its
    # partial original time snapshot cannot produce an eligible record.
    async with tenant_session(tenant_a.agency_id) as session:
        session.add(
            AuditLog(
                agency_id=tenant_a.agency_id,
                action=AuditAction.visit_cancelled.value,
                entity_type="scheduled_visit",
                entity_id=visit_id,
                occurred_at=historical_at + timedelta(minutes=1),
                before_state={
                    "status": "assigned",
                    "caregiver_id": str(tenant_a.caregiver_id),
                    "scheduled_start": original.isoformat(),
                },
                after_state={"caregiver_id": None, "replacement_visit_id": str(uuid.uuid4())},
            )
        )
    stale = await client.post(
        url, headers=headers, json={**request, "expected_token": first["snapshot_token"]}
    )
    assert stale.status_code == 409
    second = (await client.post(url, headers=headers, json=request)).json()
    assert second["unverifiable"] == 1 and second["items"] == first["items"]
    applied = await client.post(
        url, headers=headers, json={**request, "expected_token": second["snapshot_token"]}
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["created"] == 1
    repeat = (await client.post(url, headers=headers, json=request)).json()
    assert repeat["items"] == [] and repeat["unverifiable"] == 1
