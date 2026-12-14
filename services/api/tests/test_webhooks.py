"""Outbound webhooks (`05_API_Specification.md` Section 7).

A webhook is the only thing in this system that pushes data out to an address a customer typed
into a form. Three properties follow from that, and they are what these tests are mostly about.

**Payloads carry no PHI.** Section 7's own payload summaries are identifiers and statuses.
That is treated as the contract rather than as brevity, because the destination is a system
CareOS has no BAA with, reached over the public internet, chosen by a form field.

**Announcing is part of the transaction that caused it.** A rolled-back change must not have
told anybody it happened — the same reasoning that puts the audit row in the caller's
transaction, and the same failure the commit-boundary fix removed from the write path.

**The URL is attacker-influenced.** An unrestricted webhook is a request forwarder pointed at
whatever the agency likes, including the cloud metadata endpoint.
"""

from __future__ import annotations

import asyncio
import socket
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from careos.config import get_settings
from careos.db.session import begin_tenant_session, tenant_session
from careos.modules.agency.models import Role
from careos.modules.webhooks import service
from careos.modules.webhooks.models import (
    DeliveryStatus,
    SubscriptionStatus,
    WebhookDelivery,
    WebhookEvent,
    WebhookSubscription,
)
from tests.conftest import TenantFixture


async def _subscribe(client, tenant: TenantFixture, events: list[str] | None = None) -> dict:
    response = await client.post(
        "/v1/webhooks",
        headers=tenant.headers(Role.owner_admin),
        json={
            "url": "https://receiver.example.com/careos",
            "events": events or [WebhookEvent.evv_transmission_acknowledged.value],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


# --- No PHI leaves the building -------------------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        {"legal_name": "Ada Whitfield"},
        {"client": {"address": "412 Ashbury Lane"}},
        {"caregivers": [{"id": "x", "email": "nurse@example.com"}]},
        {"visit": {"geo": {"lat": 43.1, "lng": -77.6}}},
        {"dob": "1948-03-11"},
    ],
)
def test_a_payload_containing_phi_is_refused(payload: dict) -> None:
    """Checked at every depth, and on the field name rather than the value.

    A value-based check cannot tell a person's name from any other string, so it would only
    catch what it happened to recognise — which is not a boundary, it is a filter with gaps.
    """
    with pytest.raises(service.WebhookPayloadError):
        service.assert_payload_carries_no_phi(payload)


def test_an_identifier_only_payload_is_accepted() -> None:
    """The shape Section 7 actually describes."""
    service.assert_payload_carries_no_phi(
        {
            "evv_record_id": str(uuid.uuid4()),
            "scheduled_visit_id": str(uuid.uuid4()),
            "transmission_status": "acknowledged",
            "attempts": 1,
            "occurred_at": datetime.now(UTC).isoformat(),
        }
    )


async def test_the_evv_worker_announces_without_naming_anyone(
    client, tenant_a: TenantFixture
) -> None:
    """The producer that actually exists today, checked end to end.

    The guard above proves the rule is enforced; this proves the one caller obeys it, which is
    a different claim. A payload assembled from a visit is exactly where a caregiver's name
    would end up by accident.
    """
    from careos.modules.scheduling.models import EVVRecord, TransmissionStatus
    from careos.workers.evv_transmission import _announce

    await _subscribe(client, tenant_a)

    async with tenant_session(tenant_a.agency_id) as session:
        record = EVVRecord(
            agency_id=tenant_a.agency_id,
            scheduled_visit_id=uuid.uuid4(),
            transmission_attempts=1,
            transmission_status=TransmissionStatus.acknowledged,
        )
        # Not persisted: the payload is built from the object's fields, and what this asserts
        # is which of them are read.
        record.id = uuid.uuid4()
        await _announce(
            session,
            tenant_a.agency_id,
            record,
            WebhookEvent.evv_transmission_acknowledged,
        )

    async with tenant_session(tenant_a.agency_id) as session:
        deliveries = (await session.execute(select(WebhookDelivery))).scalars().all()

    assert len(deliveries) == 1
    # Raises if the producer ever starts including a name or an address.
    service.assert_payload_carries_no_phi(deliveries[0].payload)


# --- Signing --------------------------------------------------------------------------------


def test_a_signature_verifies_and_a_tampered_body_does_not() -> None:
    secret = service.generate_signing_secret()
    body = service.canonical_body({"event": "x", "id": "1"})
    header = service.sign(body, secret)

    assert service.verify(header, body, secret)
    assert not service.verify(header, body + b" ", secret)
    assert not service.verify(header, body, secret + "x")


def test_an_old_signature_is_rejected() -> None:
    """The timestamp is inside the signed material, which is what makes replay bounded.

    Signing the body alone would leave a captured delivery valid forever. This asserts the
    receiver-side check an integrator is told to implement, using the same code they would.
    """
    secret = service.generate_signing_secret()
    body = service.canonical_body({"id": "1"})
    stale = int((datetime.now(UTC) - timedelta(hours=2)).timestamp())
    header = service.sign(body, secret, timestamp=stale)

    assert not service.verify(header, body, secret)
    # ...and it is the age that rejected it, not the digest.
    assert service.verify(header, body, secret, tolerance=60 * 60 * 24)


def test_a_signature_cannot_be_forged_by_moving_the_timestamp() -> None:
    """Re-stamping a captured delivery must not produce a valid signature."""
    secret = service.generate_signing_secret()
    body = service.canonical_body({"id": "1"})
    original = service.sign(body, secret, timestamp=1_000_000)
    digest = original.split("v1=")[1]

    now = int(datetime.now(UTC).timestamp())
    assert not service.verify(f"t={now},v1={digest}", body, secret)


# --- Subscription management ----------------------------------------------------------------


async def test_the_signing_secret_is_returned_once_and_never_again(
    client, tenant_a: TenantFixture
) -> None:
    """A secret a list endpoint hands back leaks through every cached copy of that response."""
    created = await _subscribe(client, tenant_a)
    assert created["signing_secret"].startswith("whsec_")

    listed = await client.get("/v1/webhooks", headers=tenant_a.headers(Role.owner_admin))
    assert listed.status_code == 200
    assert "signing_secret" not in listed.text
    assert "whsec_" not in listed.text


async def test_an_unknown_event_name_is_refused(client, tenant_a: TenantFixture) -> None:
    """Otherwise a receiver subscribes to a typo, gets a 201, and waits forever."""
    response = await client.post(
        "/v1/webhooks",
        headers=tenant_a.headers(Role.owner_admin),
        json={"url": "https://receiver.example.com/x", "events": ["evv.acknowledged"]},
    )
    assert response.status_code == 422
    assert "evv.acknowledged" in response.text
    # The error names the real ones, so the fix does not require reading the spec.
    assert "evv.transmission_acknowledged" in response.text


@pytest.mark.parametrize("role", [Role.scheduler, Role.clinical_supervisor, Role.caregiver])
async def test_only_an_owner_admin_can_subscribe(
    client, tenant_a: TenantFixture, role: Role
) -> None:
    """Where an agency's event stream is sent is a security setting, not a preference."""
    response = await client.post(
        "/v1/webhooks",
        headers=tenant_a.headers(role),
        json={"url": "https://receiver.example.com/x", "events": ["claim.status_changed"]},
    )
    assert response.status_code == 403


async def test_subscriptions_do_not_cross_tenants(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    await _subscribe(client, tenant_a)
    listed = await client.get("/v1/webhooks", headers=tenant_b.headers(Role.owner_admin))
    assert listed.status_code == 200
    assert listed.json() == []


async def test_reactivating_clears_the_failure_count(client, tenant_a: TenantFixture) -> None:
    """Without this a fixed endpoint is disabled again on its very next failure.

    The counter would still be sitting at the threshold, so one more blip re-trips it — and
    the agency would reasonably conclude that re-enabling does not work.
    """
    created = await _subscribe(client, tenant_a)

    async with tenant_session(tenant_a.agency_id) as session:
        subscription = await session.get(WebhookSubscription, uuid.UUID(created["id"]))
        assert subscription is not None
        subscription.status = SubscriptionStatus.disabled
        subscription.consecutive_failures = service.FAILURES_BEFORE_DISABLE
        subscription.disabled_reason = "20 consecutive delivery failures."

    response = await client.patch(
        f"/v1/webhooks/{created['id']}",
        headers=tenant_a.headers(Role.owner_admin),
        json={"status": "active"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "active"
    assert body["consecutive_failures"] == 0
    assert body["disabled_reason"] is None


async def test_a_subscription_cannot_be_set_to_disabled_by_hand(
    client, tenant_a: TenantFixture
) -> None:
    """`disabled` means "the system turned this off", and it carries a reason.

    Letting a caller set it directly would produce a disabled subscription with no explanation,
    which is the state the reason field exists to prevent.
    """
    created = await _subscribe(client, tenant_a)
    response = await client.patch(
        f"/v1/webhooks/{created['id']}",
        headers=tenant_a.headers(Role.owner_admin),
        json={"status": "disabled"},
    )
    assert response.status_code == 422


# --- The URL is attacker-influenced ---------------------------------------------------------


def test_production_refuses_a_private_or_loopback_url(monkeypatch) -> None:
    """An unrestricted webhook is a request forwarder with CareOS's network position.

    `http://169.254.169.254/` is the cloud metadata endpoint; an internal admin service is the
    other obvious target. Checked in production only, because a local integration has nowhere
    else to point.
    """
    from careos.core.errors import ValidationError

    for key, value in {
        "CAREOS_ENVIRONMENT": "production",
        "CAREOS_JWT_SECRET": "a-real-production-secret-value",
        "CAREOS_EVV_USE_SANDBOX": "false",
        "CAREOS_CORS_ALLOWED_ORIGINS": '["https://app.careos.example"]',
        "CAREOS_RATE_LIMIT_BACKEND": "redis",
        "CAREOS_METRICS_TOKEN": "set-in-the-secrets-manager",
        "CAREOS_MFA_REQUIRED": "true",
        "CAREOS_SCREENING_ADAPTER": "vendor",
    }.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    try:
        assert get_settings().is_production
        with pytest.raises(ValidationError, match="private or loopback"):
            service.validate_subscription_url("https://localhost/hook")
        with pytest.raises(ValidationError, match="private or loopback"):
            service.validate_subscription_url("https://169.254.169.254/latest/meta-data/")
        # And plain http is refused outright in production.
        with pytest.raises(ValidationError, match="https"):
            service.validate_subscription_url("http://receiver.example.com/hook")
        # Use a deterministic public DNS fixture instead of making a network request.
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 0))],
        )
        assert service.validate_subscription_url("https://receiver.example.com/hook")
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_the_delivery_time_check_exists_separately_from_the_subscription_time_one() -> None:
    """DNS is not a promise.

    A hostname that resolved publicly when the subscription was created can resolve to
    169.254.169.254 by the time the worker connects, so the check immediately before the
    connection is the one that actually prevents the request.
    """
    import inspect

    from careos.workers import webhook_delivery

    source = inspect.getsource(webhook_delivery._deliver_one)
    assert "is_forbidden_target" in source, (
        "the worker must re-check the target at delivery time, not trust subscription time"
    )
    assert "follow_redirects=False" in inspect.getsource(webhook_delivery.drain_agency), (
        "following a redirect turns a validated URL back into an unvalidated one"
    )


# --- Delivery -------------------------------------------------------------------------------


async def test_only_subscribed_events_are_queued(client, tenant_a: TenantFixture) -> None:
    """An empty or narrow event list means narrow, not everything."""
    await _subscribe(client, tenant_a, events=[WebhookEvent.claim_status_changed.value])

    async with tenant_session(tenant_a.agency_id) as session:
        await service.enqueue(
            session,
            agency_id=tenant_a.agency_id,
            event=WebhookEvent.evv_transmission_rejected,
            payload={"evv_record_id": str(uuid.uuid4())},
        )

    async with tenant_session(tenant_a.agency_id) as session:
        assert (await session.execute(select(WebhookDelivery))).scalars().all() == []


async def test_a_rolled_back_change_announces_nothing(client, tenant_a: TenantFixture) -> None:
    """The transactional outbox, which is the whole reason enqueue takes a session.

    Calling the receiver inline would announce something that then rolled back, and no
    retraction is possible once it has been sent.
    """
    await _subscribe(client, tenant_a)

    class Rollback(RuntimeError):
        pass

    with pytest.raises(Rollback):
        async with tenant_session(tenant_a.agency_id) as session:
            await service.enqueue(
                session,
                agency_id=tenant_a.agency_id,
                event=WebhookEvent.evv_transmission_acknowledged,
                payload={"evv_record_id": str(uuid.uuid4())},
            )
            raise Rollback

    async with tenant_session(tenant_a.agency_id) as session:
        assert (await session.execute(select(WebhookDelivery))).scalars().all() == []


async def test_a_failing_receiver_retries_then_gives_up_and_disables(
    client, tenant_a: TenantFixture
) -> None:
    """Backoff, abandonment, and disablement, against a receiver that is simply not there.

    The URL points at a closed port, so every attempt fails for real rather than through a
    patched transport — the retry path is the one thing here that must work when nothing else
    does.
    """
    from careos.workers import webhook_delivery

    created = await _subscribe(client, tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        subscription = await session.get(WebhookSubscription, uuid.UUID(created["id"]))
        assert subscription is not None
        subscription.url = "http://127.0.0.1:1/hook"

    async with tenant_session(tenant_a.agency_id) as session:
        await service.enqueue(
            session,
            agency_id=tenant_a.agency_id,
            event=WebhookEvent.evv_transmission_acknowledged,
            payload={"evv_record_id": str(uuid.uuid4())},
        )

    # Each pass makes one attempt; the backoff is cleared between passes so the test does not
    # sit out the real six-hour wait.
    for _ in range(service.MAX_ATTEMPTS):
        await webhook_delivery.drain_agency(tenant_a.agency_id)
        async with tenant_session(tenant_a.agency_id) as session:
            for delivery in (await session.execute(select(WebhookDelivery))).scalars().all():
                if delivery.status is DeliveryStatus.failing:
                    delivery.next_attempt_at = datetime.now(UTC)

    async with tenant_session(tenant_a.agency_id) as session:
        delivery = (await session.execute(select(WebhookDelivery))).scalars().one()
        assert delivery.status is DeliveryStatus.abandoned
        assert delivery.attempts == service.MAX_ATTEMPTS
        assert delivery.last_error
        # Kept, not deleted: "did you try" has to stay answerable.
        assert delivery.payload


async def test_a_paused_subscription_stops_receiving(client, tenant_a: TenantFixture) -> None:
    """Queued-then-paused must not deliver. The agency has said they do not want these."""
    from careos.workers import webhook_delivery

    created = await _subscribe(client, tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        await service.enqueue(
            session,
            agency_id=tenant_a.agency_id,
            event=WebhookEvent.evv_transmission_acknowledged,
            payload={"evv_record_id": str(uuid.uuid4())},
        )

    paused = await client.patch(
        f"/v1/webhooks/{created['id']}",
        headers=tenant_a.headers(Role.owner_admin),
        json={"status": "paused"},
    )
    assert paused.status_code == 200

    run = await webhook_delivery.drain_agency(tenant_a.agency_id)
    assert run.attempted == 0
    assert run.abandoned == 1


async def test_deliveries_are_visible_to_the_agency(client, tenant_a: TenantFixture) -> None:
    """ "Did you send it?" is the first question of every webhook integration."""
    created = await _subscribe(client, tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        await service.enqueue(
            session,
            agency_id=tenant_a.agency_id,
            event=WebhookEvent.evv_transmission_acknowledged,
            payload={"evv_record_id": str(uuid.uuid4())},
        )

    response = await client.get(
        f"/v1/webhooks/{created['id']}/deliveries",
        headers=tenant_a.headers(Role.owner_admin),
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["event"] == WebhookEvent.evv_transmission_acknowledged.value
    assert body[0]["status"] == DeliveryStatus.pending.value


# --- The calendar-driven producer -----------------------------------------------------------


async def _credential_expiring_in(tenant: TenantFixture, days: int) -> uuid.UUID:
    from careos.modules.credentialing.models import Credential, VerificationStatus

    async with tenant_session(tenant.agency_id) as session:
        credential = Credential(
            agency_id=tenant.agency_id,
            caregiver_id=tenant.caregiver_id,
            credential_type="HHA",
            verification_status=VerificationStatus.verified,
            expiration_date=datetime.now(UTC).date() + timedelta(days=days),
        )
        session.add(credential)
        await session.flush()
        return credential.id


async def test_expiring_credential_is_announced_once_not_daily(
    client, tenant_a: TenantFixture, reference_data: None
) -> None:
    """The defect this producer exists to avoid.

    "Expires in 12 days" is true again tomorrow. A daily job without deduplication re-sends
    the same notice every day until the credential expires, which trains the receiver to
    ignore the event and is indistinguishable from a retry storm.
    """
    from careos.workers import credential_expiry

    await _subscribe(client, tenant_a, events=[WebhookEvent.credential_expiring_soon.value])
    credential_id = await _credential_expiring_in(tenant_a, days=12)

    first = await credential_expiry.announce_expiring_credentials(tenant_a.agency_id)
    assert first.queued == 1

    # A day later. Same credential, same horizon, one day fewer — not a new event.
    second = await credential_expiry.announce_expiring_credentials(
        tenant_a.agency_id, as_of=datetime.now(UTC).date() + timedelta(days=1)
    )
    assert second.considered == 1, "the credential is still expiring; it must still be seen"
    assert second.queued == 0

    async with tenant_session(tenant_a.agency_id) as session:
        deliveries = (await session.execute(select(WebhookDelivery))).scalars().all()
    assert len(deliveries) == 1
    assert deliveries[0].payload["credential_id"] == str(credential_id)


async def test_crossing_into_a_tighter_horizon_is_a_new_event(
    client, tenant_a: TenantFixture, reference_data: None
) -> None:
    """Otherwise 60/30/7 would be one reminder wearing three hats."""
    from careos.workers import credential_expiry

    await _subscribe(client, tenant_a, events=[WebhookEvent.credential_expiring_soon.value])
    await _credential_expiring_in(tenant_a, days=45)

    await credential_expiry.announce_expiring_credentials(tenant_a.agency_id)
    # 20 days later the same credential is inside the 30-day window.
    later = await credential_expiry.announce_expiring_credentials(
        tenant_a.agency_id, as_of=datetime.now(UTC).date() + timedelta(days=20)
    )
    assert later.queued == 1

    async with tenant_session(tenant_a.agency_id) as session:
        buckets = sorted(
            d.payload["bucket"] for d in (await session.execute(select(WebhookDelivery))).scalars()
        )
    assert buckets == [30, 60]


async def test_credential_notice_carries_no_caregiver_name(
    client, tenant_a: TenantFixture, reference_data: None
) -> None:
    """The dashboard query hands over `caregiver_name`; the payload must not carry it.

    Worth its own test because the temptation is real — the name is right there in
    `ExpiringCredential`, and including it would make the receiver's email nicer. It would
    also put a caregiver's legal name on an unauthenticated push to a URL from a form field.
    """
    from careos.workers import credential_expiry

    await _subscribe(client, tenant_a, events=[WebhookEvent.credential_expiring_soon.value])
    await _credential_expiring_in(tenant_a, days=5)
    await credential_expiry.announce_expiring_credentials(tenant_a.agency_id)

    async with tenant_session(tenant_a.agency_id) as session:
        delivery = (await session.execute(select(WebhookDelivery))).scalars().one()

    assert set(delivery.payload) == {
        "credential_id",
        "caregiver_id",
        "credential_type",
        "expiration_date",
        "days_until_expiry",
        "bucket",
        "already_expired",
    }
    serialized = service.canonical_body(delivery.payload).decode()
    assert tenant_a.caregiver.legal_name not in serialized


async def test_dedupe_is_per_subscription(
    client, tenant_a: TenantFixture, reference_data: None
) -> None:
    """A subscription added after the first run still gets the notice.

    Deduplication is about not repeating *to a receiver*, not about the event having been
    announced somewhere. Keying it per subscription is what keeps a second integration from
    silently receiving nothing.
    """
    from careos.workers import credential_expiry

    await _subscribe(client, tenant_a, events=[WebhookEvent.credential_expiring_soon.value])
    await _credential_expiring_in(tenant_a, days=5)
    await credential_expiry.announce_expiring_credentials(tenant_a.agency_id)

    second_receiver = await client.post(
        "/v1/webhooks",
        headers=tenant_a.headers(Role.owner_admin),
        json={
            "url": "https://second-receiver.example.com/careos",
            "events": [WebhookEvent.credential_expiring_soon.value],
        },
    )
    assert second_receiver.status_code == 201

    again = await credential_expiry.announce_expiring_credentials(tenant_a.agency_id)
    assert again.queued == 1

    async with tenant_session(tenant_a.agency_id) as session:
        subscriptions = {
            d.subscription_id for d in (await session.execute(select(WebhookDelivery))).scalars()
        }
    assert len(subscriptions) == 2


async def test_a_delivery_another_worker_holds_is_skipped_not_resent(
    client, tenant_a: TenantFixture
) -> None:
    """Two workers draining one agency must not both send the same delivery.

    Receivers are asked to deduplicate on `CareOS-Delivery`, but at-least-once is a concession
    to the network, not a reason to send twice on purpose. Simulated by holding the row lock in
    one transaction — which is exactly what a concurrent worker mid-delivery is doing — and
    asserting the drain skips rather than picks it up.
    """
    from careos.workers import webhook_delivery

    await _subscribe(client, tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        await service.enqueue(
            session,
            agency_id=tenant_a.agency_id,
            event=WebhookEvent.evv_transmission_acknowledged,
            payload={"evv_record_id": str(uuid.uuid4())},
        )

    holder = await begin_tenant_session(tenant_a.agency_id)
    try:
        locked = await holder.execute(
            select(WebhookDelivery).with_for_update(skip_locked=True).limit(1)
        )
        assert locked.scalars().first() is not None, "nothing to lock; the test proves nothing"

        # Bounded, because the failure mode without `SKIP LOCKED` is not a wrong answer but no
        # answer: the drain selects the row anyway and then blocks forever on the UPDATE,
        # waiting for a lock the holder never releases. Confirmed by removing the clause and
        # watching this hang. A test that hangs is a CI job that times out with nothing to
        # read, so the wait is capped and reported as what it is.
        try:
            run = await asyncio.wait_for(webhook_delivery.drain_agency(tenant_a.agency_id), 15)
        except TimeoutError:
            pytest.fail(
                "drain_agency blocked on a delivery another worker holds. It must select "
                "FOR UPDATE SKIP LOCKED and move on, not queue behind the lock."
            )
        assert run.attempted == 0
    finally:
        await holder.rollback()
        await holder.close()


async def test_completed_delivery_survives_interrupted_later_attempt(
    client, tenant_a: TenantFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from careos.workers import webhook_delivery

    await _subscribe(client, tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        for _ in range(2):
            await service.enqueue(
                session,
                agency_id=tenant_a.agency_id,
                event=WebhookEvent.evv_transmission_acknowledged,
                payload={"evv_record_id": str(uuid.uuid4())},
            )
    attempted = []

    async def interrupted(_client, delivery, _subscription):
        attempted.append(delivery.id)
        if len(attempted) == 2:
            raise asyncio.CancelledError()
        return True, 204, None

    monkeypatch.setattr(webhook_delivery, "_deliver_one", interrupted)
    with pytest.raises(asyncio.CancelledError):
        await webhook_delivery.drain_agency(tenant_a.agency_id)
    async with tenant_session(tenant_a.agency_id) as session:
        first = await session.get(WebhookDelivery, attempted[0])
        second = await session.get(WebhookDelivery, attempted[1])
        assert first is not None and second is not None
        assert first.status is DeliveryStatus.delivered
        assert first.attempts == 1
        assert second.status is DeliveryStatus.pending
        assert second.attempts == 0

    async def retry(_client, delivery, _subscription):
        assert delivery.id == attempted[1]
        return True, 204, None

    monkeypatch.setattr(webhook_delivery, "_deliver_one", retry)
    run = await webhook_delivery.drain_agency(tenant_a.agency_id)
    assert run.delivered == 1


async def test_receiver_response_body_is_not_buffered_or_logged(
    tenant_a: TenantFixture,
) -> None:
    import httpx

    from careos.workers import webhook_delivery

    class NeverRead(httpx.AsyncByteStream):
        async def __aiter__(self):
            raise AssertionError("Receiver body must not be read")
            yield b""  # pragma: no cover

    async def respond(request):
        assert request.headers[service.DELIVERY_HEADER]
        return httpx.Response(202, stream=NeverRead())

    subscription = WebhookSubscription(
        agency_id=tenant_a.agency_id,
        url="https://receiver.example.test/hook",
        signing_secret=service.generate_signing_secret(),
    )
    delivery = WebhookDelivery(
        id=uuid.uuid4(),
        agency_id=tenant_a.agency_id,
        event=WebhookEvent.evv_transmission_acknowledged,
        payload={"evv_record_id": str(uuid.uuid4())},
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        result = await webhook_delivery._deliver_one(http, delivery, subscription)
        assert result == (True, 202, None)


async def test_receiver_total_deadline_and_error_redaction(
    tenant_a: TenantFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    from careos.workers import webhook_delivery

    subscription = WebhookSubscription(
        agency_id=tenant_a.agency_id,
        url="https://receiver.example.test/hook",
        signing_secret=service.generate_signing_secret(),
    )
    delivery = WebhookDelivery(
        id=uuid.uuid4(),
        agency_id=tenant_a.agency_id,
        event=WebhookEvent.evv_transmission_acknowledged,
        payload={"evv_record_id": str(uuid.uuid4())},
    )

    async def slow(_request):
        await asyncio.sleep(1)
        return httpx.Response(200)

    monkeypatch.setattr(webhook_delivery, "DELIVERY_TIMEOUT_SECONDS", 0.05)
    async with httpx.AsyncClient(transport=httpx.MockTransport(slow)) as http:
        outcome = await webhook_delivery._deliver_one(http, delivery, subscription)
    assert outcome == (False, None, "TimeoutError")

    async def broken(request):
        raise httpx.ConnectError("synthetic confidential URL fragment", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(broken)) as http:
        outcome = await webhook_delivery._deliver_one(http, delivery, subscription)
    assert outcome == (False, None, "ConnectError")


async def test_reviewed_requeue_preserves_identity_and_prior_attempts(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from careos.core.audit import AuditAction
    from careos.modules.audit.models import AuditLog
    from careos.workers import webhook_delivery

    created = await _subscribe(client, tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        queued = await service.enqueue(
            session,
            agency_id=tenant_a.agency_id,
            event=WebhookEvent.evv_transmission_acknowledged,
            payload={"evv_record_id": str(uuid.uuid4())},
        )
        delivery = queued[0]
        await session.flush()
        delivery_id = delivery.id
        payload = dict(delivery.payload)
        delivery.status = DeliveryStatus.abandoned
        delivery.attempts = service.MAX_ATTEMPTS
        delivery.next_attempt_at = None
        last = datetime.now(UTC)
        delivery.last_attempt_at = last
        delivery.last_response_status = 503
    base = f"/v1/webhooks/{created['id']}/deliveries"
    url = f"{base}/{delivery_id}/requeue"
    headers = tenant_a.headers()
    request = {
        "request_reference": str(uuid.uuid4()),
        "expected_attempts": service.MAX_ATTEMPTS,
        "expected_last_attempt_at": last.isoformat(),
        "rationale": "Synthetic receiver repaired; deduplication confirmed.",
        "duplicate_delivery_acknowledged": True,
    }
    filtered = await client.get(base, headers=headers, params={"status": "abandoned"})
    assert filtered.status_code == 200 and len(filtered.json()) == 1
    assert (await client.post(url, headers=tenant_b.headers(), json=request)).status_code == 404
    denied = await client.post(url, headers=tenant_a.headers(Role.auditor), json=request)
    assert denied.status_code == 403
    stale = await client.post(url, headers=headers, json={**request, "expected_attempts": 99})
    assert stale.status_code == 409
    first, retry = await asyncio.gather(
        client.post(url, headers=headers, json=request),
        client.post(url, headers=headers, json=request),
    )
    assert first.status_code == retry.status_code == 201, first.text
    assert first.json() == retry.json()
    assert first.json()["delivery_id"] == str(delivery_id)
    assert first.json()["previous_attempts"] == service.MAX_ATTEMPTS
    async with tenant_session(tenant_a.agency_id) as session:
        delivery = await session.get(WebhookDelivery, delivery_id)
        assert delivery is not None
        assert delivery.payload == payload and delivery.attempts == 0
        assert delivery.status is DeliveryStatus.pending
        audit = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.action == AuditAction.webhook_delivery_requeued.value
                )
            )
        ).scalar_one()
        assert audit.before_state["attempts"] == service.MAX_ATTEMPTS
        assert audit.before_state["last_response_status"] == 503

    async def deliver(_client, row, _subscription):
        assert row.id == delivery_id and row.payload == payload
        return True, 204, None

    monkeypatch.setattr(webhook_delivery, "_deliver_one", deliver)
    run = await webhook_delivery.drain_agency(tenant_a.agency_id)
    assert run.delivered == 1
    replay = await client.post(url, headers=headers, json=request)
    assert replay.json() == first.json()
    different = {**request, "request_reference": str(uuid.uuid4())}
    assert (await client.post(url, headers=headers, json=different)).status_code == 409


async def test_manual_recovery_requires_active_subscription_and_recent_exhaustion(
    client, tenant_a: TenantFixture
) -> None:
    created = await _subscribe(client, tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        delivery = (
            await service.enqueue(
                session,
                agency_id=tenant_a.agency_id,
                event=WebhookEvent.evv_transmission_acknowledged,
                payload={"evv_record_id": str(uuid.uuid4())},
            )
        )[0]
        await session.flush()
        delivery_id = delivery.id
        delivery.status = DeliveryStatus.abandoned
        delivery.attempts = service.MAX_ATTEMPTS
        delivery.next_attempt_at = None
        last = datetime.now(UTC)
        delivery.last_attempt_at = last
    base = f"/v1/webhooks/{created['id']}"
    url = f"{base}/deliveries/{delivery_id}/requeue"
    headers = tenant_a.headers()
    request = {
        "request_reference": str(uuid.uuid4()),
        "expected_attempts": service.MAX_ATTEMPTS,
        "expected_last_attempt_at": last.isoformat(),
        "rationale": "Synthetic review.",
        "duplicate_delivery_acknowledged": True,
    }
    paused = await client.patch(base, headers=headers, json={"status": "paused"})
    assert paused.status_code == 200
    assert (await client.post(url, headers=headers, json=request)).status_code == 409
    resumed = await client.patch(base, headers=headers, json={"status": "active"})
    assert resumed.status_code == 200
    async with tenant_session(tenant_a.agency_id) as session:
        delivery = await session.get(WebhookDelivery, delivery_id)
        assert delivery is not None
        delivery.created_at = last - timedelta(days=8)
    assert (await client.post(url, headers=headers, json=request)).status_code == 409


async def test_removing_event_subscription_stops_previously_queued_delivery(
    client, tenant_a: TenantFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from careos.workers import webhook_delivery

    created = await _subscribe(client, tenant_a)
    async with tenant_session(tenant_a.agency_id) as session:
        await service.enqueue(
            session,
            agency_id=tenant_a.agency_id,
            event=WebhookEvent.evv_transmission_acknowledged,
            payload={"evv_record_id": str(uuid.uuid4())},
        )
    changed = await client.patch(
        f"/v1/webhooks/{created['id']}",
        headers=tenant_a.headers(),
        json={"events": [WebhookEvent.credential_expiring_soon.value]},
    )
    assert changed.status_code == 200

    async def must_not_send(*args):
        raise AssertionError("Removed event must not be delivered")

    monkeypatch.setattr(webhook_delivery, "_deliver_one", must_not_send)
    result = await webhook_delivery.drain_agency(tenant_a.agency_id)
    assert result.attempted == 0 and result.abandoned == 1
    async with tenant_session(tenant_a.agency_id) as session:
        delivery = (await session.execute(select(WebhookDelivery))).scalars().one()
        assert delivery.next_attempt_at is None
        assert delivery.status is DeliveryStatus.abandoned


async def test_reviewed_status_update_detects_stale_state(client, tenant_a: TenantFixture) -> None:
    created = await _subscribe(client, tenant_a)
    url = f"/v1/webhooks/{created['id']}"
    headers = tenant_a.headers()
    request = {
        "status": "paused",
        "expected_status": "active",
        "expected_consecutive_failures": 0,
    }
    bad = await client.patch(
        url, headers=headers, json={**request, "expected_consecutive_failures": 1}
    )
    assert bad.status_code == 409
    first = await client.patch(url, headers=headers, json=request)
    assert first.status_code == 200
    assert first.json()["status"] == "paused"
    assert (await client.patch(url, headers=headers, json=request)).status_code == 409
    partial = await client.patch(
        url, headers=headers, json={"status": "active", "expected_status": "paused"}
    )
    assert partial.status_code == 422
    resume = await client.patch(
        url,
        headers=headers,
        json={"status": "active", "expected_status": "paused", "expected_consecutive_failures": 0},
    )
    assert resume.status_code == 200
    assert resume.json()["status"] == "active"


@pytest.mark.parametrize(
    "url",
    [
        "https://user:secret@receiver.example.test/hook",
        "https://receiver.example.test/hook#fragment",
        "https://receiver.example.test:99999/hook",
        "https://receiver.example.test:0/hook",
        "https://receiver.example.test/invalid path",
        "https://receiver.example.test\\@other.example.test/hook",
        "file:///tmp/synthetic",
    ],
)
def test_ambiguous_webhook_destinations_are_rejected(url: str) -> None:
    from careos.core.errors import ValidationError

    with pytest.raises(ValidationError) as exc:
        service.validate_subscription_url(url)
    assert url not in str(exc.value)
    assert service.is_forbidden_target(url)


@pytest.mark.parametrize(
    "addresses",
    [
        [],
        ["8.8.8.8", "127.0.0.1"],
        ["100.64.0.1"],
        ["224.0.0.1"],
        ["::ffff:127.0.0.1"],
        ["fe80::1%eth0"],
        ["ff02::1"],
        ["not-an-address"],
    ],
)
def test_dns_preflight_fails_closed_for_nonpublic_or_invalid_answers(
    addresses, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0)) for address in addresses
        ],
    )
    assert service._is_private_host("synthetic.example.test")


def test_dns_failure_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def unresolved(*args, **kwargs):
        raise socket.gaierror("synthetic lookup failure")

    monkeypatch.setattr(socket, "getaddrinfo", unresolved)
    assert service._is_private_host("synthetic.example.test")


def test_dns_preflight_accepts_only_public_unicast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 0)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:4700:4700::1111", 0)),
        ],
    )
    assert not service._is_private_host("synthetic.example.test")


async def test_webhook_failures_escalate_and_only_success_clears_matching_warning(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from careos.core.audit import AuditAction
    from careos.modules.audit.models import AuditLog
    from careos.modules.scheduling.models import ComplianceException
    from careos.modules.webhooks import alerts
    from careos.workers import webhook_delivery

    created = await _subscribe(client, tenant_a)
    subscription_id = uuid.UUID(created["id"])
    async with tenant_session(tenant_a.agency_id) as session:
        subscription = await session.get(WebhookSubscription, subscription_id)
        assert subscription is not None
        subscription.consecutive_failures = service.FAILURES_BEFORE_DISABLE - 1
        delivery = (
            await service.enqueue(
                session,
                agency_id=tenant_a.agency_id,
                event=WebhookEvent.evv_transmission_acknowledged,
                payload={"evv_record_id": str(uuid.uuid4())},
            )
        )[0]
        await session.flush()
        first_id = delivery.id
        delivery.attempts = service.MAX_ATTEMPTS - 1

    async def fail(*args):
        return False, 503, "receiver returned 503"

    monkeypatch.setattr(webhook_delivery, "_deliver_one", fail)
    run = await webhook_delivery.drain_agency(tenant_a.agency_id)
    assert run.abandoned == run.subscriptions_disabled == 1
    assert (await webhook_delivery.drain_agency(tenant_a.agency_id)).attempted == 0
    async with tenant_session(tenant_a.agency_id) as session:
        query = select(ComplianceException).where(ComplianceException.rule_key.in_(alerts.RULES))
        warnings = (await session.execute(query)).scalars().all()
        assert len(warnings) == 2
        by_rule = {warning.rule_key: warning for warning in warnings}
        failed_alert = by_rule[alerts.DELIVERY_RULE].id
        subscription_alert = by_rule[alerts.SUBSCRIPTION_RULE].id
        assert all(warning.severity == "warning" for warning in warnings)
        assert all(
            "payload" not in warning.details and "url" not in warning.details
            for warning in warnings
        )
        first = await session.get(WebhookDelivery, first_id)
        assert first is not None
        last = first.last_attempt_at
    assert last is not None
    async with tenant_session(tenant_b.agency_id) as session:
        assert await session.get(ComplianceException, failed_alert) is None

    close_url = f"/v1/compliance-exceptions/{failed_alert}/resolve"
    denied = await client.post(
        close_url, headers=tenant_a.headers(Role.scheduler), json={"note": "Synthetic review"}
    )
    assert denied.status_code == 403
    no_note = await client.post(close_url, headers=tenant_a.headers(), json={})
    assert no_note.status_code == 409
    base = f"/v1/webhooks/{subscription_id}"
    activation = await client.patch(base, headers=tenant_a.headers(), json={"status": "active"})
    assert activation.status_code == 200
    async with tenant_session(tenant_a.agency_id) as session:
        warning = await session.get(ComplianceException, subscription_alert)
        assert warning is not None and warning.resolved_at is None
        next_delivery = (
            await service.enqueue(
                session,
                agency_id=tenant_a.agency_id,
                event=WebhookEvent.evv_transmission_acknowledged,
                payload={"evv_record_id": str(uuid.uuid4())},
            )
        )[0]
        await session.flush()
        second_id = next_delivery.id

    async def succeed(_client, row, _subscription):
        assert row.id in {first_id, second_id}
        return True, 204, None

    monkeypatch.setattr(webhook_delivery, "_deliver_one", succeed)
    assert (await webhook_delivery.drain_agency(tenant_a.agency_id)).delivered == 1
    async with tenant_session(tenant_a.agency_id) as session:
        warning = await session.get(ComplianceException, subscription_alert)
        failure = await session.get(ComplianceException, failed_alert)
        assert warning is not None and warning.resolved_at is not None
        assert failure is not None and failure.resolved_at is None
        assert warning.details["successful_delivery_id"] == str(second_id)
    recovery = await client.post(
        base + f"/deliveries/{first_id}/requeue",
        headers=tenant_a.headers(),
        json={
            "request_reference": str(uuid.uuid4()),
            "expected_attempts": service.MAX_ATTEMPTS,
            "expected_last_attempt_at": last.isoformat(),
            "rationale": "Synthetic repaired receiver.",
            "duplicate_delivery_acknowledged": True,
        },
    )
    assert recovery.status_code == 201, recovery.text
    async with tenant_session(tenant_a.agency_id) as session:
        failure = await session.get(ComplianceException, failed_alert)
        assert failure is not None and failure.resolved_at is None
    assert (await webhook_delivery.drain_agency(tenant_a.agency_id)).delivered == 1
    async with tenant_session(tenant_a.agency_id) as session:
        failure = await session.get(ComplianceException, failed_alert)
        assert failure is not None and failure.resolved_at is not None
        assert failure.details["successful_delivery_id"] == str(first_id)
        entries = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action.in_(
                            [
                                AuditAction.webhook_alert_raised.value,
                                AuditAction.webhook_alert_resolved.value,
                            ]
                        )
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(entries) == 4
        assert all(entry.actor_user_id is None for entry in entries)


async def test_delivery_history_cursor_and_exact_lookup_are_scoped(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    first = await _subscribe(client, tenant_a)
    second = await _subscribe(client, tenant_a)
    first_id = uuid.UUID(first["id"])
    second_id = uuid.UUID(second["id"])
    now = datetime.now(UTC)
    async with tenant_session(tenant_a.agency_id) as session:
        own_ids = [uuid.uuid4() for _ in range(3)]
        foreign_id = uuid.uuid4()
        for index, delivery_id in enumerate([*own_ids, foreign_id]):
            session.add(
                WebhookDelivery(
                    id=delivery_id,
                    agency_id=tenant_a.agency_id,
                    subscription_id=second_id if index == 3 else first_id,
                    event=WebhookEvent.evv_transmission_acknowledged,
                    payload={"evv_record_id": str(uuid.uuid4())},
                    created_at=now,
                    status=DeliveryStatus.pending,
                    attempts=0,
                )
            )
    url = f"/v1/webhooks/{first_id}/deliveries"
    headers = tenant_a.headers()
    first_page = await client.get(url, headers=headers, params={"limit": 2, "status": "pending"})
    assert first_page.status_code == 200, first_page.text
    rows = first_page.json()
    ordered = [str(value) for value in sorted(own_ids, reverse=True)]
    assert [row["id"] for row in rows] == ordered[:2]
    cursor = {"before_at": rows[-1]["created_at"], "before_id": rows[-1]["id"]}
    older = await client.get(url, headers=headers, params={**cursor, "status": "pending"})
    assert older.status_code == 200, older.text
    assert [row["id"] for row in older.json()] == ordered[2:]
    exact = await client.get(url, headers=headers, params={"delivery_id": ordered[-1]})
    assert exact.status_code == 200 and exact.json()[0]["id"] == ordered[-1]
    other = await client.get(url, headers=headers, params={"delivery_id": str(foreign_id)})
    assert other.status_code == 200 and other.json() == []
    denied = await client.get(
        url, headers=tenant_b.headers(), params={"delivery_id": ordered[-1]}
    )
    assert denied.status_code == 404
    missing = await client.get(url, headers=headers, params={"before_id": ordered[-1]})
    assert missing.status_code == 422
    naive = await client.get(
        url, headers=headers, params={**cursor, "before_at": "2026-01-01T00:00:00"}
    )
    assert naive.status_code == 422
    mixed = await client.get(url, headers=headers, params={**cursor, "delivery_id": ordered[-1]})
    assert mixed.status_code == 422
