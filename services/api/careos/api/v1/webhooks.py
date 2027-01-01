"""Webhook subscription management (`05_API_Specification.md` Section 7).

Owner-admin only. A subscription decides where a stream of this agency's operational events is
sent, which makes it closer to a security setting than to a preference — the same reasoning
that keeps data export off the auditor role.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.api import schemas
from careos.api.deps import db_session
from careos.core.audit import AuditAction, record_audit
from careos.core.errors import ConflictError, NotFoundError, ValidationError
from careos.core.rbac import requires
from careos.core.security import Principal
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.webhooks import service
from careos.modules.webhooks.models import (
    DeliveryStatus,
    SubscriptionStatus,
    WebhookDelivery,
    WebhookEvent,
    WebhookSubscription,
)

router = APIRouter(tags=["webhooks"])


def _validate_events(events: list[str]) -> list[str]:
    """Reject an unknown event name rather than accepting a subscription that never fires.

    The failure this prevents is silent: a receiver subscribes to `evv.acknowledged`, gets a
    201, and waits forever for an event whose real name is `evv.transmission_acknowledged`.
    """
    known = {event.value for event in WebhookEvent}
    unknown = sorted(set(events) - known)
    if unknown:
        raise ValidationError(
            f"Unknown webhook event(s): {', '.join(unknown)}.",
            details={"unknown": unknown, "supported": sorted(known)},
        )
    return sorted(set(events))


@router.post("/webhooks", response_model=schemas.WebhookSubscriptionCreated, status_code=201)
async def create_subscription(
    payload: schemas.WebhookSubscriptionCreate,
    principal: Principal = Depends(requires(Role.owner_admin)),
    session: AsyncSession = Depends(db_session),
) -> schemas.WebhookSubscriptionCreated:
    """Register an endpoint to receive this agency's events.

    **The signing secret is in this response and in no other.** A receiver that loses it needs
    a new subscription. That is deliberate: a secret any list endpoint will hand back is a
    secret that leaks through every screenshot, proxy log, and cached response of that endpoint,
    and the recovery path for a lost one is cheap.
    """
    try:
        async with asyncio.timeout(10):
            await asyncio.to_thread(service.validate_subscription_url, payload.url)
    except TimeoutError as exc:
        raise ValidationError("Webhook destination validation timed out") from exc
    events = _validate_events(payload.events)

    subscription = WebhookSubscription(
        agency_id=principal.agency_id,
        url=payload.url,
        signing_secret=service.generate_signing_secret(),
        events=events,
        description=payload.description,
        status=SubscriptionStatus.active,
    )
    session.add(subscription)
    await session.flush()

    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.webhook_subscription_created,
        entity_type="webhook_subscription",
        entity_id=subscription.id,
        # Do not record URL query parameters or path tokens in the audit.
        after_state={"destination_host": urlparse(subscription.url).hostname, "events": events},
    )

    return schemas.WebhookSubscriptionCreated(
        id=subscription.id,
        url=subscription.url,
        events=subscription.events,
        status=subscription.status.value,
        description=subscription.description,
        disabled_reason=None,
        consecutive_failures=0,
        last_success_at=None,
        created_at=subscription.created_at,
        signing_secret=subscription.signing_secret,
    )


@router.get("/webhooks", response_model=list[schemas.WebhookSubscriptionOut])
async def list_subscriptions(
    principal: Principal = Depends(requires(Role.owner_admin, Role.auditor)),
    session: AsyncSession = Depends(db_session),
) -> list[schemas.WebhookSubscriptionOut]:
    """Every subscription for this agency. Never includes the signing secret."""
    result = await session.execute(
        select(WebhookSubscription).order_by(WebhookSubscription.created_at)
    )
    subscriptions = result.scalars().all()
    return [schemas.WebhookSubscriptionOut.model_validate(s) for s in subscriptions]


@router.patch("/webhooks/{subscription_id}", response_model=schemas.WebhookSubscriptionOut)
async def update_subscription(
    subscription_id: uuid.UUID,
    payload: schemas.WebhookSubscriptionUpdate,
    principal: Principal = Depends(requires(Role.owner_admin)),
    session: AsyncSession = Depends(db_session),
) -> schemas.WebhookSubscriptionOut:
    """Change what a subscription receives, or pause and resume it.

    Re-activating a subscription the system disabled clears its failure count and its reason.
    Without that, a fixed endpoint would be disabled again on its very next failure, since the
    counter would still be sitting at the threshold.
    """
    subscription = await session.get(
        WebhookSubscription, subscription_id, with_for_update=True, populate_existing=True
    )
    if subscription is None:
        raise NotFoundError("Webhook subscription not found")

    if payload.expected_status is not None and (
        subscription.status.value != payload.expected_status
        or subscription.consecutive_failures != payload.expected_consecutive_failures
    ):
        raise ConflictError("Subscription changed; review its current state")
    before = {
        "events": list(subscription.events or []),
        "status": subscription.status.value,
        "consecutive_failures": subscription.consecutive_failures,
    }

    if payload.events is not None:
        subscription.events = _validate_events(payload.events)
    if payload.description is not None:
        subscription.description = payload.description
    if payload.status is not None:
        if payload.status not in {SubscriptionStatus.active, SubscriptionStatus.paused}:
            raise ValidationError(
                "A subscription can be set to active or paused. `disabled` is set by the "
                "system after repeated delivery failure and is cleared by re-activating.",
                details={"status": payload.status},
            )
        subscription.status = SubscriptionStatus(payload.status)
        if subscription.status is SubscriptionStatus.active:
            subscription.consecutive_failures = 0
            subscription.disabled_reason = None

    await session.flush()
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.webhook_subscription_updated,
        entity_type="webhook_subscription",
        entity_id=subscription.id,
        before_state=before,
        after_state={
            "events": subscription.events,
            "status": subscription.status.value,
            "consecutive_failures": subscription.consecutive_failures,
        },
    )
    return schemas.WebhookSubscriptionOut.model_validate(subscription)


@router.get(
    "/webhooks/{subscription_id}/deliveries",
    response_model=list[schemas.WebhookDeliveryOut],
)
async def list_deliveries(
    subscription_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    status: DeliveryStatus | None = Query(default=None),
    delivery_id: uuid.UUID | None = Query(default=None),
    before_at: datetime | None = Query(default=None),
    before_id: uuid.UUID | None = Query(default=None),
    principal: Principal = Depends(requires(Role.owner_admin, Role.auditor)),
    session: AsyncSession = Depends(db_session),
) -> list[schemas.WebhookDeliveryOut]:
    """Recent delivery attempts, newest first.

    The reason this endpoint exists: "did you send it?" is the first question of every webhook
    integration, and an answer that requires database access is an answer only CareOS can give.
    """
    subscription = await session.get(WebhookSubscription, subscription_id)
    if subscription is None:
        raise NotFoundError("Webhook subscription not found")

    if (before_at is None) != (before_id is None):
        raise ValidationError("Both delivery cursor fields are required")
    if before_at is not None and before_at.utcoffset() is None:
        raise ValidationError("Delivery cursor timestamp must include an offset")
    if delivery_id is not None and (before_at is not None or status is not None):
        raise ValidationError("Exact delivery lookup cannot be combined with history filters")
    query = select(WebhookDelivery).where(
        WebhookDelivery.subscription_id == subscription_id,
        WebhookDelivery.agency_id == principal.agency_id,
    )
    if delivery_id is not None:
        query = query.where(WebhookDelivery.id == delivery_id)
    if status is not None:
        query = query.where(WebhookDelivery.status == status)
    if before_at is not None and before_id is not None:
        query = query.where(
            or_(
                WebhookDelivery.created_at < before_at,
                and_(
                    WebhookDelivery.created_at == before_at,
                    WebhookDelivery.id < before_id,
                ),
            )
        )
    deliveries = (
        (
            await session.execute(
                query.order_by(WebhookDelivery.created_at.desc(), WebhookDelivery.id.desc()).limit(
                    limit
                )
            )
        )
        .scalars()
        .all()
    )
    receipts = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == "webhook_delivery",
                AuditLog.entity_id.in_([row.id for row in deliveries]),
                AuditLog.action == AuditAction.webhook_delivery_requeued.value,
            )
        )
    ).scalars()
    recovered = {entry.entity_id: entry for entry in receipts}
    now = datetime.now(UTC)
    result = []
    for row in deliveries:
        view = schemas.WebhookDeliveryOut.model_validate(row)
        entry = recovered.get(row.id)
        if entry:
            view.recovery_receipt = schemas.WebhookRequeueReceipt.model_validate(
                {"receipt_id": str(entry.id), **(entry.after_state or {})["receipt"]}
            )
            view.recovery_blocked = "already_recovered"
        elif (
            row.status is not DeliveryStatus.abandoned
            or row.attempts < service.MAX_ATTEMPTS
            or row.last_attempt_at is None
            or row.next_attempt_at is not None
        ):
            view.recovery_blocked = "not_exhausted"
        elif row.created_at < now - timedelta(days=7):
            view.recovery_blocked = "expired"
        elif (
            subscription.status is not SubscriptionStatus.active
            or row.event.value not in subscription.events
        ):
            view.recovery_blocked = "inactive_subscription"
        result.append(view)
    return result


@router.post(
    "/webhooks/{subscription_id}/deliveries/{delivery_id}/requeue",
    response_model=schemas.WebhookRequeueReceipt,
    status_code=201,
)
async def requeue_delivery(
    subscription_id: uuid.UUID,
    delivery_id: uuid.UUID,
    payload: schemas.WebhookRequeueRequest,
    principal: Principal = Depends(requires(Role.owner_admin)),
    session: AsyncSession = Depends(db_session),
) -> schemas.WebhookRequeueReceipt:
    """Queue one extra bounded retry cycle; never send inline or reset event identity."""
    # Match the worker's lock order: delivery then subscription.
    delivery = (
        await session.execute(
            select(WebhookDelivery)
            .where(
                WebhookDelivery.id == delivery_id,
                WebhookDelivery.agency_id == principal.agency_id,
                WebhookDelivery.subscription_id == subscription_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if delivery is None:
        raise NotFoundError("Webhook delivery not found")
    request = payload.model_dump(mode="json")
    previous = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == "webhook_delivery",
                AuditLog.entity_id == delivery_id,
                AuditLog.action == AuditAction.webhook_delivery_requeued.value,
            )
        )
    ).scalar_one_or_none()
    if previous is not None:
        state = previous.after_state or {}
        if previous.actor_user_id == principal.user_id and state.get("request") == request:
            return schemas.WebhookRequeueReceipt.model_validate(
                {"receipt_id": str(previous.id), **state["receipt"]}
            )
        raise ConflictError("This delivery has already received its one manual recovery cycle")
    subscription = await session.get(
        WebhookSubscription, subscription_id, with_for_update=True, populate_existing=True
    )
    if subscription is None:
        raise NotFoundError("Webhook subscription not found")
    now = datetime.now(UTC)
    if (
        delivery.status is not DeliveryStatus.abandoned
        or delivery.attempts < service.MAX_ATTEMPTS
        or delivery.last_attempt_at is None
        or delivery.next_attempt_at is not None
        or delivery.created_at < now - timedelta(days=7)
    ):
        raise ConflictError("Only recently exhausted deliveries can be requeued")
    if (
        delivery.attempts != payload.expected_attempts
        or delivery.last_attempt_at != payload.expected_last_attempt_at
    ):
        raise ConflictError("Delivery state changed; review its current attempts")
    if (
        subscription.status is not SubscriptionStatus.active
        or delivery.event.value not in subscription.events
    ):
        raise ConflictError("Restore the active subscription and event before recovery")
    service.assert_payload_carries_no_phi(delivery.payload)
    prior = {
        "attempts": delivery.attempts,
        "status": delivery.status.value,
        "last_attempt_at": delivery.last_attempt_at.isoformat(),
        "last_response_status": delivery.last_response_status,
    }
    receipt = {
        "delivery_id": str(delivery.id),
        "request_reference": str(payload.request_reference),
        "queued_at": now.isoformat(),
        "previous_attempts": delivery.attempts,
        "delivery_id_preserved": True,
    }
    delivery.status = DeliveryStatus.pending
    delivery.attempts = 0
    delivery.next_attempt_at = now
    delivery.last_attempt_at = None
    delivery.last_response_status = None
    delivery.last_error = None
    event = await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.webhook_delivery_requeued,
        entity_type="webhook_delivery",
        entity_id=delivery.id,
        before_state=prior,
        after_state={"request": request, "receipt": receipt},
    )
    return schemas.WebhookRequeueReceipt.model_validate({"receipt_id": str(event.id), **receipt})
