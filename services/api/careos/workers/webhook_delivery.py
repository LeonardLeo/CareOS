"""Delivering queued webhooks.

The other half of the transactional outbox in `careos.modules.webhooks.service`. Everything
here runs outside a request, which is the point: an agency's slow or unreachable endpoint costs
this worker time, not a caregiver's clock-in.

Shaped like `evv_transmission.py` — drain a bounded batch per agency, back off on failure,
give up loudly rather than retrying forever — because an operator who has learned one of these
should not have to learn the other.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from time import monotonic

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.core import metrics
from careos.db.session import tenant_session
from careos.modules.webhooks import alerts, service
from careos.modules.webhooks.models import (
    DeliveryStatus,
    SubscriptionStatus,
    WebhookDelivery,
    WebhookSubscription,
)

logger = structlog.get_logger(__name__)

#: A receiver gets this long to answer. Short on purpose: a webhook is a notification, and a
#: receiver that needs ten seconds to acknowledge one should be queueing it themselves.
DELIVERY_TIMEOUT_SECONDS = 10.0
# Leave headroom below the runner's 120-second agency deadline.
DRAIN_BUDGET_SECONDS = 90.0


@dataclass
class DeliveryRun:
    attempted: int = 0
    delivered: int = 0
    retrying: int = 0
    abandoned: int = 0
    subscriptions_disabled: int = 0


async def _select_due(session: AsyncSession, limit: int) -> list[WebhookDelivery]:
    now = datetime.now(UTC)
    result = await session.execute(
        select(WebhookDelivery)
        .where(
            WebhookDelivery.status.in_([DeliveryStatus.pending, DeliveryStatus.failing]),
            WebhookDelivery.next_attempt_at <= now,
        )
        .order_by(WebhookDelivery.next_attempt_at, WebhookDelivery.created_at, WebhookDelivery.id)
        .limit(limit)
        # Same lock the EVV worker takes, for the same reason: two workers draining one agency
        # would otherwise both select the same due rows and send the delivery twice. Receivers
        # are told to deduplicate on `CareOS-Delivery`, but "at least once" is a contract with
        # the network, not a licence to duplicate on purpose.
        .with_for_update(skip_locked=True)
    )
    return list(result.scalars().all())


async def _deliver_one(
    client: httpx.AsyncClient,
    delivery: WebhookDelivery,
    subscription: WebhookSubscription,
) -> tuple[bool, int | None, str | None]:
    """Attempt one delivery. Returns (succeeded, status code, error)."""
    # Re-checked here, not only when the subscription was created. DNS is not a promise: a
    # name that resolved publicly then can resolve to 169.254.169.254 now, and the check that
    # matters is the one immediately before the connection.
    deadline = monotonic() + DELIVERY_TIMEOUT_SECONDS
    try:
        async with asyncio.timeout(DELIVERY_TIMEOUT_SECONDS):
            forbidden = await asyncio.to_thread(service.is_forbidden_target, subscription.url)
    except TimeoutError:
        return False, None, "Target validation timed out"
    if forbidden:
        return False, None, "URL resolves to a private or loopback address"

    body = service.canonical_body(delivery.payload)
    headers = {
        "Content-Type": "application/json",
        service.SIGNATURE_HEADER: service.sign(body, subscription.signing_secret),
        service.EVENT_HEADER: delivery.event.value,
        # So a receiver can deduplicate. Retries reuse the id, which is what makes
        # at-least-once delivery safe for them to consume.
        service.DELIVERY_HEADER: str(delivery.id),
    }

    try:
        # A total deadline, not only httpx's per-read inactivity timeout.
        # Do not buffer an arbitrary receiver-controlled response body.
        async with asyncio.timeout(max(0, deadline - monotonic())):
            async with client.stream(
                "POST",
                subscription.url,
                content=body,
                headers=headers,
                timeout=DELIVERY_TIMEOUT_SECONDS,
            ) as response:
                status = response.status_code
    except (httpx.HTTPError, TimeoutError) as exc:
        # Exception strings can contain endpoint URLs and query credentials.
        return False, None, type(exc).__name__

    # Any 2xx counts. Receivers legitimately answer 200, 202, or 204, and insisting on one of
    # them would fail integrations that are working.
    if 200 <= status < 300:
        return True, status, None
    return False, status, f"receiver returned {status}"


async def drain_agency(agency_id: uuid.UUID, *, limit: int = 100) -> DeliveryRun:
    """Deliver up to `limit` due webhooks for one agency.

    Tenant-scoped for the same reason the EVV worker is: the session's tenant context drives
    RLS, so a bug here cannot reach another agency's queue.
    """
    run = DeliveryRun()

    if not 1 <= limit <= 100:
        raise ValueError("Webhook drain limit must be between 1 and 100")
    deadline = monotonic() + DRAIN_BUDGET_SECONDS
    async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
        for _ in range(limit):
            if monotonic() + DELIVERY_TIMEOUT_SECONDS > deadline:
                break
            # Commit each completed delivery independently. A later timeout or
            # cancellation must not roll back earlier acknowledged outcomes.
            async with tenant_session(agency_id) as session:
                due = await _select_due(session, 1)
                if not due:
                    break
                delivery = due[0]
                subscription = (
                    await session.execute(
                        select(WebhookSubscription)
                        .where(WebhookSubscription.id == delivery.subscription_id)
                        .with_for_update(skip_locked=True)
                    )
                ).scalar_one_or_none()
                if subscription is None:
                    # The FK guarantees existence. A locked subscription means
                    # another transaction is editing/delivering it; defer the row.
                    break
                if (
                    subscription.status is not SubscriptionStatus.active
                    or delivery.event.value not in subscription.events
                ):
                    delivery.status = DeliveryStatus.abandoned
                    delivery.next_attempt_at = None
                    delivery.last_error = "subscription no longer active for this event"
                    run.abandoned += 1
                    metrics.webhook_deliveries_total.labels(outcome="abandoned").inc()
                    continue

                run.attempted += 1
                delivery.attempts += 1
                delivery.last_attempt_at = datetime.now(UTC)

                ok, status_code, error = await _deliver_one(client, delivery, subscription)
                delivery.last_response_status = status_code
                delivery.last_error = error

                if ok:
                    delivery.status = DeliveryStatus.delivered
                    delivery.next_attempt_at = None
                    subscription.consecutive_failures = 0
                    subscription.last_success_at = datetime.now(UTC)
                    if status_code is not None and 200 <= status_code < 300:
                        await alerts.resolve_after_delivery(
                            session,
                            agency_id=agency_id,
                            delivery_id=delivery.id,
                            subscription_id=subscription.id,
                            status_code=status_code,
                        )
                    run.delivered += 1
                    metrics.webhook_deliveries_total.labels(outcome="delivered").inc()
                    continue

                subscription.consecutive_failures += 1
                if delivery.attempts >= service.MAX_ATTEMPTS:
                    delivery.status = DeliveryStatus.abandoned
                    delivery.next_attempt_at = None
                    run.abandoned += 1
                    metrics.webhook_deliveries_total.labels(outcome="abandoned").inc()
                    await alerts.raise_alert(
                        session,
                        agency_id=agency_id,
                        rule=alerts.DELIVERY_RULE,
                        entity_id=delivery.id,
                        subscription_id=subscription.id,
                        failures=delivery.attempts,
                    )
                    logger.warning(
                        "webhook.abandoned",
                        delivery_id=str(delivery.id),
                        webhook_event=delivery.event.value,
                        attempts=delivery.attempts,
                        last_error=error,
                    )
                else:
                    delivery.status = DeliveryStatus.failing
                    delivery.next_attempt_at = datetime.now(UTC) + timedelta(
                        seconds=service.RETRY_BACKOFF_SECONDS[delivery.attempts]
                    )
                    run.retrying += 1
                    metrics.webhook_deliveries_total.labels(outcome="retrying").inc()

                if subscription.consecutive_failures >= service.FAILURES_BEFORE_DISABLE:
                    # Stop the queue growing against a URL that is not coming back. Recorded in
                    # words rather than a flag, because the agency has to be able to find out
                    # why their webhooks stopped without reading the code.
                    subscription.status = SubscriptionStatus.disabled
                    subscription.disabled_reason = (
                        f"{subscription.consecutive_failures} consecutive delivery failures. "
                        f"Last error: {error}. Re-enable once the endpoint is reachable."
                    )
                    run.subscriptions_disabled += 1
                    metrics.webhook_subscriptions_disabled_total.inc()
                    await alerts.raise_alert(
                        session,
                        agency_id=agency_id,
                        rule=alerts.SUBSCRIPTION_RULE,
                        entity_id=subscription.id,
                        subscription_id=subscription.id,
                        failures=subscription.consecutive_failures,
                    )
                    logger.error(
                        "webhook.subscription_disabled",
                        subscription_id=str(subscription.id),
                        consecutive_failures=subscription.consecutive_failures,
                        last_error=error,
                    )

    return run
