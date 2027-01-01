"""Gateway records must survive an attempted schedule-event downgrade."""

import asyncio
import os
import sys
import uuid

import pytest

from careos.db.session import tenant_session
from careos.modules.webhooks.models import (
    DeliveryStatus,
    SubscriptionStatus,
    WebhookDelivery,
    WebhookEvent,
    WebhookSubscription,
)
from tests.conftest import TenantFixture


@pytest.mark.parametrize("populated", ["subscription", "delivery"])
async def test_schedule_notice_event_refuses_populated_downgrade(
    tenant_a: TenantFixture, populated: str
) -> None:
    event = WebhookEvent.caregiver_schedule_changed
    async with tenant_session(tenant_a.agency_id) as session:
        subscription = WebhookSubscription(
            agency_id=tenant_a.agency_id,
            url="https://synthetic.example.test/receiver",
            signing_secret="synthetic-rollback-test",
            events=[event.value] if populated == "subscription" else [],
            status=SubscriptionStatus.active,
        )
        session.add(subscription)
        await session.flush()
        subscription_id = subscription.id
        delivery_id = None
        if populated == "delivery":
            delivery = WebhookDelivery(
                agency_id=tenant_a.agency_id,
                subscription_id=subscription_id,
                event=event,
                payload={
                    "notice_id": str(uuid.uuid4()),
                    "caregiver_id": str(tenant_a.caregiver_id),
                    "status": "review_required",
                },
                status=DeliveryStatus.pending,
                attempts=0,
            )
            session.add(delivery)
            await session.flush()
            delivery_id = delivery.id

    assert os.environ["CAREOS_ENVIRONMENT"] == "test"
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "alembic",
        "downgrade",
        "0015_recovery_evidence",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=30)
    assert process.returncode != 0
    assert b"Downgrade refused: schedule notice gateway records exist" in stdout + stderr

    async with tenant_session(tenant_a.agency_id) as session:
        retained = await session.get(WebhookSubscription, subscription_id)
        assert retained is not None
        assert retained.events == ([event.value] if populated == "subscription" else [])
        if delivery_id is not None:
            retained_delivery = await session.get(WebhookDelivery, delivery_id)
            assert retained_delivery is not None
            assert retained_delivery.event == event
            assert retained_delivery.status == DeliveryStatus.pending
