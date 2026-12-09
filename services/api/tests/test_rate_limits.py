"""Rate limiting (`05_API_Specification.md` Section 9).

Two properties matter more than the rest, and they pull in opposite directions:

* **Clock-in and clock-out are never throttled.** Section 9 says so outright, and the reason is
  that an EVV record which could not be created because someone else's traffic filled the
  agency's budget becomes this caregiver's unpaid visit and the agency's compliance exception.
  A limiter that gets this wrong is worse than no limiter.
* **Login is limited.** The spec keys everything by agency, which cannot apply before a tenant
  is known — so under a literal reading the password form is the one place with no ceiling.

The suite as a whole runs with limits raised out of the way (see conftest). These tests tighten
the live policy instead, so what they assert is the real middleware path rather than a
reimplementation of it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from sqlalchemy import select

from careos.core.ratelimit import (
    AUTH_PATHS,
    EXEMPT_PATHS,
    InMemoryRateLimitStore,
    RateLimiter,
    RateLimitPolicy,
    Tier,
    assert_rate_limit_paths_exist,
    get_rate_limiter,
    tier_for,
)
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.credentialing.models import Caregiver
from careos.modules.scheduling import service as scheduling
from careos.modules.scheduling.models import CarePlan, ComplianceException
from careos.modules.scheduling.service import ANOMALOUS_VOLUME_RULE
from tests.conftest import TenantFixture, make_client_with_plan


@pytest.fixture
def tight_limits():
    """Tighten the running limiter, then restore it.

    Mutating the live instance rather than injecting a new one is deliberate: middleware and the
    login handler both reach it through `get_rate_limiter()`, so a substitute would have to be
    threaded through both and could drift from what production uses.

    The suite runs on the memory backend, so `store` here is always an `InMemoryRateLimitStore`
    and clearing it is a dict clear. `test_rate_limit_redis.py` covers the shared store with its
    own connection and its own keys.
    """
    limiter = get_rate_limiter()
    original = limiter.policy
    store = limiter.store
    assert isinstance(store, InMemoryRateLimitStore), (
        "the suite expects CAREOS_RATE_LIMIT_BACKEND=memory; see tests/conftest.py"
    )

    def apply(**overrides: int):
        limiter.policy = RateLimitPolicy(
            standard_per_minute=overrides.get("standard", 1_000_000),
            auth_per_minute=overrides.get("auth", 1_000_000),
            auth_per_ip_per_minute=overrides.get("auth_ip", 1_000_000),
            evv_anomaly_per_minute=overrides.get("evv", 1_000_000),
            signup_per_hour=overrides.get("signup", 1_000_000),
        )
        store.reset()
        return limiter

    yield apply
    limiter.policy = original
    store.reset()


# --- Tier assignment ------------------------------------------------------------------------


def test_clock_in_and_clock_out_are_exempt() -> None:
    """The one rule Section 9 states outright."""
    assert tier_for("/v1/visits/{visit_id}/clock-in", "POST") is Tier.exempt
    assert tier_for("/v1/visits/{visit_id}/clock-out", "POST") is Tier.exempt


def test_login_and_refresh_are_in_the_auth_tier() -> None:
    assert tier_for("/v1/auth/login", "POST") is Tier.auth
    assert tier_for("/v1/auth/refresh", "POST") is Tier.auth


def test_the_platform_console_login_is_in_the_auth_tier_too() -> None:
    """The password form in front of the most privileged principal in the system."""
    assert tier_for("/v1/platform/auth/login", "POST") is Tier.auth
    assert tier_for("/v1/platform/auth/refresh", "POST") is Tier.auth


def test_agency_signup_has_its_own_tier_but_reading_an_agency_does_not() -> None:
    """Same path, different exposure: POST is public sign-up, GET needs a token.

    Treating the path alone as pre-authentication would apply an address-keyed limit to ordinary
    authenticated reads, which is both wrong and easy to do by accident.

    Sign-up is its own tier rather than sharing the auth one because the abuse has a different
    shape and a different period. A sign-in ceiling is about guessing and is measured per
    minute; a sign-up creates a tenant, and one paced at a request a minute would sit under any
    per-minute limit forever while creating 1,440 agencies a day.
    """
    assert tier_for("/v1/agencies", "POST") is Tier.signup
    assert tier_for("/v1/agencies", "GET") is Tier.standard
    assert tier_for("/v1/agencies", "PATCH") is Tier.standard


def test_everything_else_is_standard() -> None:
    assert tier_for("/v1/clients", "GET") is Tier.standard
    assert tier_for("/v1/my-visits", "GET") is Tier.standard
    assert tier_for("/v1/visits/{visit_id}/assign", "POST") is Tier.standard


def test_the_exempt_list_stays_short() -> None:
    """A guard against exemptions accumulating.

    Every entry is an endpoint an attacker may call without limit, so growth here should require
    someone to change this number and think about why.
    """
    assert {
        "/health",
        "/v1/visits/{visit_id}/clock-in",
        "/v1/visits/{visit_id}/clock-out",
    } == EXEMPT_PATHS


def test_startup_check_rejects_a_path_that_no_longer_exists(app: FastAPI) -> None:
    """Renaming clock-in must not silently start throttling it."""
    assert_rate_limit_paths_exist(app)  # the real app passes

    rogue = FastAPI()  # no routes at all
    with pytest.raises(RuntimeError, match="not registered routes"):
        assert_rate_limit_paths_exist(rogue)


def test_declared_paths_are_all_registered(app: FastAPI) -> None:
    """The same assertion the app makes at boot, stated here so a failure names itself."""
    from careos.core.rbac import _iter_route_specs

    registered = {spec.path for spec in _iter_route_specs(app)}
    assert registered >= (EXEMPT_PATHS | AUTH_PATHS)


# --- The token bucket -----------------------------------------------------------------------


async def test_a_bucket_allows_its_limit_then_refuses() -> None:
    clock = [1000.0]
    store = InMemoryRateLimitStore(now=lambda: clock[0])

    for _ in range(5):
        assert (await store.consume("k", limit=5, window_seconds=60)).allowed

    refused = await store.consume("k", limit=5, window_seconds=60)
    assert not refused.allowed
    assert refused.remaining == 0
    # Never zero: a client told to retry after 0 seconds retries at once and is refused again.
    assert refused.retry_after >= 1


async def test_a_bucket_refills_over_time() -> None:
    clock = [1000.0]
    store = InMemoryRateLimitStore(now=lambda: clock[0])
    for _ in range(60):
        await store.consume("k", limit=60, window_seconds=60)
    assert not (await store.consume("k", limit=60, window_seconds=60)).allowed

    clock[0] += 2.0  # 60/minute is one per second
    assert (await store.consume("k", limit=60, window_seconds=60)).allowed


async def test_a_bucket_does_not_allow_a_double_burst_at_a_boundary() -> None:
    """The reason for a bucket rather than a fixed window.

    A fixed window lets a caller spend the whole allowance at the end of one window and again at
    the start of the next. Sixty requests then sixty more one second later is 120 in about a
    second, which is what this rules out.
    """
    clock = [1000.0]
    store = InMemoryRateLimitStore(now=lambda: clock[0])
    for _ in range(60):
        assert (await store.consume("k", limit=60, window_seconds=60)).allowed

    clock[0] += 1.0
    allowed_after_a_second = 0
    for _ in range(60):
        if (await store.consume("k", limit=60, window_seconds=60)).allowed:
            allowed_after_a_second += 1
    assert allowed_after_a_second == 1


async def test_keys_do_not_share_allowance() -> None:
    store = InMemoryRateLimitStore()
    assert (await store.consume("a", limit=1, window_seconds=60)).allowed
    assert not (await store.consume("a", limit=1, window_seconds=60)).allowed
    assert (await store.consume("b", limit=1, window_seconds=60)).allowed


async def test_pruning_keeps_partly_spent_buckets() -> None:
    """Eviction must not hand allowance back to an active caller."""
    store = InMemoryRateLimitStore(prune_at=1)
    await store.consume("spent", limit=2, window_seconds=60)  # 1 of 2 left
    await store.consume("full-x", limit=2, window_seconds=60)
    await store.consume("full-x", limit=2, window_seconds=60)  # spends it too

    # Force a prune with a fresh key.
    await store.consume("trigger", limit=2, window_seconds=60)
    # The partly-spent bucket must still refuse once its allowance runs out.
    assert (await store.consume("spent", limit=2, window_seconds=60)).allowed
    assert not (await store.consume("spent", limit=2, window_seconds=60)).allowed


async def test_a_limiter_returns_no_decision_for_an_exempt_tier() -> None:
    limiter = RateLimiter(
        RateLimitPolicy(
            standard_per_minute=1,
            auth_per_minute=1,
            auth_per_ip_per_minute=1,
            evv_anomaly_per_minute=1,
            signup_per_hour=1,
        )
    )
    assert await limiter.check(tier=Tier.exempt, agency_id="a", source_ip="1.2.3.4") is None


async def test_standard_tier_is_keyed_by_agency_not_address() -> None:
    """Two agencies behind one address must not consume each other's allowance."""
    limiter = RateLimiter(
        RateLimitPolicy(
            standard_per_minute=1,
            auth_per_minute=99,
            auth_per_ip_per_minute=99,
            evv_anomaly_per_minute=99,
            signup_per_hour=99,
        )
    )
    first = await limiter.check(tier=Tier.standard, agency_id="agency-a", source_ip="1.2.3.4")
    assert first is not None and first.allowed
    again = await limiter.check(tier=Tier.standard, agency_id="agency-a", source_ip="1.2.3.4")
    assert again is not None and not again.allowed

    other = await limiter.check(tier=Tier.standard, agency_id="agency-b", source_ip="1.2.3.4")
    assert other is not None and other.allowed


async def test_unauthenticated_standard_traffic_is_keyed_by_address() -> None:
    """Otherwise a flood with no token would have no key, and so no limit at all."""
    limiter = RateLimiter(
        RateLimitPolicy(
            standard_per_minute=1,
            auth_per_minute=99,
            auth_per_ip_per_minute=99,
            evv_anomaly_per_minute=99,
            signup_per_hour=99,
        )
    )
    first = await limiter.check(tier=Tier.standard, agency_id=None, source_ip="9.9.9.9")
    assert first is not None and first.allowed
    again = await limiter.check(tier=Tier.standard, agency_id=None, source_ip="9.9.9.9")
    assert again is not None and not again.allowed


async def test_login_attempts_are_counted_per_account_and_address() -> None:
    limiter = RateLimiter(
        RateLimitPolicy(
            standard_per_minute=99,
            auth_per_minute=2,
            auth_per_ip_per_minute=99,
            evv_anomaly_per_minute=99,
            signup_per_hour=99,
        )
    )
    for _ in range(2):
        assert (
            await limiter.check_login_attempt(source_ip="1.1.1.1", email="a@example.com")
        ).allowed
    assert not (
        await limiter.check_login_attempt(source_ip="1.1.1.1", email="a@example.com")
    ).allowed

    # A different account from the same address still has its own allowance; spraying is caught
    # by the per-address counter instead.
    assert (await limiter.check_login_attempt(source_ip="1.1.1.1", email="b@example.com")).allowed
    # And the same account from elsewhere, since the key is the pair.
    assert (await limiter.check_login_attempt(source_ip="2.2.2.2", email="a@example.com")).allowed


async def test_login_email_case_does_not_buy_a_fresh_bucket() -> None:
    limiter = RateLimiter(
        RateLimitPolicy(
            standard_per_minute=99,
            auth_per_minute=1,
            auth_per_ip_per_minute=99,
            evv_anomaly_per_minute=99,
            signup_per_hour=99,
        )
    )
    assert (await limiter.check_login_attempt(source_ip="1.1.1.1", email="Ada@Example.com")).allowed
    assert not (
        await limiter.check_login_attempt(source_ip="1.1.1.1", email="ada@example.com")
    ).allowed


async def test_evv_volume_is_flagged_but_never_refused() -> None:
    """Section 9's "abuse-detection heuristics instead" — detection, not throttling."""
    limiter = RateLimiter(
        RateLimitPolicy(
            standard_per_minute=99,
            auth_per_minute=99,
            auth_per_ip_per_minute=99,
            evv_anomaly_per_minute=2,
            signup_per_hour=99,
        )
    )
    assert await limiter.note_evv_volume(agency_id="a", caregiver_id="cg") is False
    assert await limiter.note_evv_volume(agency_id="a", caregiver_id="cg") is False
    # Third in the window is anomalous — reported to the caller, and the caller does not block.
    assert await limiter.note_evv_volume(agency_id="a", caregiver_id="cg") is True


async def test_anomalous_evv_volume_opens_a_compliance_exception(
    client, tenant_a: TenantFixture, tight_limits, reference_data: None
) -> None:
    """Detection that only increments a counter is detection nobody works.

    Clock-in spends the one-action-per-minute ceiling; clock-out is the anomalous request.
    Both must succeed (Section 9), and the open exception must land on the caregiver so the
    scheduler's queue surfaces it.
    """
    _client_id, plan_id = await make_client_with_plan(tenant_a)
    today = datetime.now(UTC).date()
    async with tenant_session(tenant_a.agency_id) as session:
        plan = await session.get(CarePlan, plan_id)
        assert plan is not None
        visits = await scheduling.generate_visits(
            session,
            principal=tenant_a.principal(),
            care_plan=plan,
            window=scheduling.GenerationWindow(
                start=today,
                end=today + timedelta(days=2),
            ),
            duration_minutes=60,
        )
        assert visits, "Expected visits within the effective care-plan dates"
        visit = visits[0]
        caregiver = await session.get(Caregiver, tenant_a.caregiver_id)
        assert caregiver is not None
        await scheduling.assign_caregiver(
            session, principal=tenant_a.principal(), visit=visit, caregiver=caregiver
        )
        visit_id = visit.id
        clock_in_at = visit.scheduled_start
        clock_out_at = visit.scheduled_end

    headers = tenant_a.headers(Role.owner_admin)
    tight_limits(evv=1)

    clock_in = await client.post(
        f"/v1/visits/{visit_id}/clock-in",
        headers={**headers, "Idempotency-Key": f"ci-{uuid.uuid4()}"},
        json={
            "timestamp": clock_in_at.isoformat(),
            "capture_method": "mobile_gps",
            "client_local_uuid": str(uuid.uuid4()),
        },
    )
    assert clock_in.status_code == 201, clock_in.text

    clock_out = await client.post(
        f"/v1/visits/{visit_id}/clock-out",
        headers={**headers, "Idempotency-Key": f"co-{uuid.uuid4()}"},
        json={
            "timestamp": clock_out_at.isoformat(),
            "client_local_uuid": str(uuid.uuid4()),
        },
    )
    assert clock_out.status_code == 200, clock_out.text
    assert clock_out.status_code != 429

    async with tenant_session(tenant_a.agency_id) as session:
        rows = (
            (
                await session.execute(
                    select(ComplianceException).where(
                        ComplianceException.rule_key == ANOMALOUS_VOLUME_RULE,
                        ComplianceException.entity_type == "caregiver",
                        ComplianceException.entity_id == tenant_a.caregiver_id,
                        ComplianceException.resolved_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
    assert len(rows) == 1
    assert rows[0].severity == "warning"
    assert rows[0].details["per_minute_ceiling"] == 1


# --- Over HTTP ------------------------------------------------------------------------------


async def test_a_standard_endpoint_returns_429_with_retry_after(
    client, tenant_a: TenantFixture, tight_limits
) -> None:
    tight_limits(standard=2)
    headers = tenant_a.headers(Role.owner_admin)

    assert (await client.get("/v1/clients", headers=headers)).status_code == 200
    assert (await client.get("/v1/clients", headers=headers)).status_code == 200

    refused = await client.get("/v1/clients", headers=headers)
    assert refused.status_code == 429
    assert refused.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
    # The header matters more than the body: a client that has to parse JSON to learn when to
    # come back will mostly retry immediately instead.
    assert int(refused.headers["Retry-After"]) >= 1


async def test_rate_limit_headers_are_present_before_the_limit_is_reached(
    client, tenant_a: TenantFixture, tight_limits
) -> None:
    """A client should be able to slow down before it is turned away, not after."""
    tight_limits(standard=5)
    response = await client.get("/v1/clients", headers=tenant_a.headers(Role.owner_admin))
    assert response.status_code == 200
    assert response.headers["RateLimit-Limit"] == "5"
    assert int(response.headers["RateLimit-Remaining"]) < 5


async def test_clock_in_is_never_throttled(client, tenant_a: TenantFixture, tight_limits) -> None:
    """The property this whole module exists to protect.

    The standard budget is set to zero-in-practice and a clock-in still goes through. Asserting
    "not 429" rather than "201" keeps the test about throttling: a clock-in can legitimately fail
    a compliance gate, and that is a different answer with a different status.
    """
    from tests.conftest import make_client_with_plan

    tight_limits(standard=1)
    headers = tenant_a.headers(Role.owner_admin)

    # Set the visit up before tightening bites — this is the part that needs standard requests.
    _client_id, plan_id = await make_client_with_plan(tenant_a)
    today = datetime.now(UTC).date()
    tight_limits(standard=1_000_000)
    generated = await client.post(
        f"/v1/care-plans/{plan_id}/generate-visits",
        headers=headers,
        json={
            "window_start": today.isoformat(),
            "window_end": (today + timedelta(days=2)).isoformat(),
            "duration_minutes": 60,
        },
    )
    assert generated.status_code == 201, generated.text
    assert generated.json(), "Expected generated visits within the effective care-plan dates"
    visit_id = generated.json()[0]["id"]

    # Now spend the entire standard allowance.
    tight_limits(standard=1)
    assert (await client.get("/v1/clients", headers=headers)).status_code == 200
    assert (await client.get("/v1/clients", headers=headers)).status_code == 429

    clock_in = await client.post(
        f"/v1/visits/{visit_id}/clock-in",
        headers={**headers, "Idempotency-Key": f"ci-{uuid.uuid4()}"},
        json={
            "timestamp": generated.json()[0]["scheduled_start"],
            "capture_method": "mobile_gps",
            "client_local_uuid": str(uuid.uuid4()),
        },
    )
    assert clock_in.status_code != 429, clock_in.text


async def test_the_clock_in_preflight_is_not_throttled_either(client, tight_limits) -> None:
    """Exempting the clock-in is worth nothing if a browser cannot ask permission to send it.

    A cross-origin POST carrying `Authorization` and `Idempotency-Key` is preceded by an
    `OPTIONS` preflight, and a browser that gets a 429 there never sends the clock-in at all.
    The preflight matches no declared route method, so it resolved to the standard tier and was
    refused along with everything else once an agency's budget was spent — which defeated
    Section 9's one hard rule for every browser client, and the caregiver app is one.

    It passes now because `CORSMiddleware` sits outermost and answers preflights before the
    limiter runs. That is load-bearing, not incidental, so it is asserted here rather than left
    to the middleware registration order looking tidy. Verified against the previous ordering:
    this returned 429.
    """
    tight_limits(standard=1)
    for _ in range(3):
        await client.get("/v1/clients")  # spend the address's allowance

    preflight = await client.options(
        f"/v1/visits/{uuid.uuid4()}/clock-in",
        headers={
            "Origin": "http://localhost:3001",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,idempotency-key",
        },
    )
    assert preflight.status_code != 429, (
        "the clock-in preflight was throttled, so a browser can never send the clock-in that "
        "Section 9 exempts"
    )


async def test_health_is_never_throttled(client, tight_limits) -> None:
    """A throttled health check removes a healthy instance from rotation under load."""
    tight_limits(standard=1)
    for _ in range(5):
        assert (await client.get("/health")).status_code == 200


async def test_repeated_bad_passwords_for_one_account_are_refused(
    client, tenant_a: TenantFixture, tight_limits
) -> None:
    """Brute force against one account. The gap that made this increment worth doing."""
    tight_limits(auth=3, auth_ip=1_000_000)
    email = f"target-{uuid.uuid4().hex[:8]}@example.com"

    seen = []
    for _ in range(5):
        response = await client.post(
            "/v1/auth/login", json={"email": email, "password": "wrong-password-guess"}
        )
        seen.append(response.status_code)

    # The first few are ordinary auth failures; then the limiter takes over.
    assert 401 in seen
    assert seen[-1] == 429
    assert seen.count(429) == 2


async def test_a_correct_password_does_not_escape_the_limit(
    client, tenant_a: TenantFixture, tight_limits
) -> None:
    """Allowance is spent before the password is checked.

    Charging only failures would let an attacker who has one working credential probe without
    limit, and the counter is also what makes a successful guess visible.
    """
    password = "a-sufficiently-long-password"
    email = f"real-{uuid.uuid4().hex[:8]}@example.com"
    invited = await client.post(
        f"/v1/agencies/{tenant_a.agency_id}/users",
        headers=tenant_a.headers(Role.owner_admin),
        json={"email": email, "role": "scheduler", "initial_password": password},
    )
    assert invited.status_code == 201

    tight_limits(auth=2, auth_ip=1_000_000)
    assert (
        await client.post("/v1/auth/login", json={"email": email, "password": password})
    ).status_code == 200
    assert (
        await client.post("/v1/auth/login", json={"email": email, "password": password})
    ).status_code == 200
    exhausted = await client.post("/v1/auth/login", json={"email": email, "password": password})
    assert exhausted.status_code == 429
    assert int(exhausted.headers["Retry-After"]) >= 1


async def test_credential_spraying_across_accounts_is_refused(client, tight_limits) -> None:
    """Per-account limits alone would miss this: one guess against thousands of addresses."""
    tight_limits(auth=1_000_000, auth_ip=3)

    statuses = [
        (
            await client.post(
                "/v1/auth/login",
                json={"email": f"spray-{i}@example.com", "password": "one-common-password"},
            )
        ).status_code
        for i in range(5)
    ]
    assert statuses[-1] == 429


async def test_agency_signup_is_limited(client, tight_limits) -> None:
    """Unlimited tenant creation from an unauthenticated endpoint is a database-filling vector."""
    tight_limits(signup=2)

    def body(n: int) -> dict:
        suffix = uuid.uuid4().hex[:8]
        return {
            "legal_name": f"Spam Agency {n} {suffix}",
            "service_states": ["NY"],
            "service_lines": ["home_care"],
            "accepted_payer_types": ["medicaid_waiver"],
            "owner_email": f"spam-{suffix}@example.com",
            "owner_password": "a-sufficiently-long-password",
            "owner_full_name": "Spam Owner",
        }

    statuses = [(await client.post("/v1/agencies", json=body(n))).status_code for n in range(4)]
    assert 429 in statuses


async def test_signing_up_does_not_spend_the_sign_in_allowance(client, tight_limits) -> None:
    """Separate buckets, so a burst of sign-ups cannot lock a network out of signing in.

    The two limits share a source address and nothing else. Before they had separate tiers, a
    handful of sign-up attempts from an office NAT would eat the auth allowance for everyone
    behind it — a denial of service on the product, caused by the anti-abuse control.
    """
    tight_limits(signup=1, auth_ip=3)

    suffix = uuid.uuid4().hex[:8]
    first = await client.post(
        "/v1/agencies",
        json={
            "legal_name": f"First Agency {suffix}",
            "service_states": ["NY"],
            "service_lines": ["home_care"],
            "accepted_payer_types": ["medicaid_waiver"],
            "owner_email": f"first-{suffix}@example.com",
            "owner_password": "a-sufficiently-long-password",
        },
    )
    assert first.status_code == 201
    # The sign-up bucket is now spent.
    second = await client.post(
        "/v1/agencies",
        json={
            "legal_name": f"Second Agency {suffix}",
            "service_states": ["NY"],
            "service_lines": ["home_care"],
            "accepted_payer_types": ["medicaid_waiver"],
            "owner_email": f"second-{suffix}@example.com",
            "owner_password": "a-sufficiently-long-password",
        },
    )
    assert second.status_code == 429

    # And signing in from the same address still works.
    signin = await client.post(
        "/v1/auth/login",
        json={"email": f"first-{suffix}@example.com", "password": "a-sufficiently-long-password"},
    )
    assert signin.status_code == 200


# --- Backend selection ------------------------------------------------------------------------


def test_ci_provides_a_redis_for_the_shared_store() -> None:
    """The shared store's tests skip themselves without a Redis. CI may not let that happen.

    It lives here rather than beside them because a module-level `skipif` applies to every test
    in its file regardless of definition order — so this guard, placed there, was skipped by
    exactly the condition it exists to catch, and the skip summary is the only place that
    showed it.
    """
    import os

    if os.environ.get("CI") and not os.environ.get("CAREOS_TEST_REDIS_URL"):
        pytest.fail(
            "CAREOS_TEST_REDIS_URL is unset in CI, so tests/test_rate_limit_redis.py skipped "
            "itself and the shared rate-limit store was never exercised. Restore the redis "
            "service on the workflow job rather than deleting this test."
        )


def _production_settings(**overrides):
    from careos.config import Settings

    return Settings(
        environment="production",
        jwt_secret="a-real-production-secret-value",
        evv_use_sandbox=False,
        cors_allowed_origins=["https://app.careos.example"],
        metrics_token="set-in-the-secrets-manager",
        # Every production requirement except the one under test is satisfied here, so a
        # failure names the guard this file is about. `validate_settings` raises on the first
        # unmet one, so an incomplete config would make these pass for the wrong reason.
        mfa_required=True,
        screening_adapter="vendor",
        **overrides,
    )


def test_production_refuses_in_process_buckets() -> None:
    """The guarantee this increment is actually about.

    In-process buckets in a multi-instance deployment enforce N times the published ceiling
    while the `RateLimit-*` headers keep reporting the published one — a limiter that looks
    correct from the outside and is not. Nothing about the running system reveals it, so the
    only place it can be caught is at boot.
    """
    from careos.config import validate_settings

    with pytest.raises(RuntimeError, match="must be 'redis' in production"):
        validate_settings(_production_settings(rate_limit_backend="memory"))

    # And the configuration that is fine boots.
    assert validate_settings(_production_settings(rate_limit_backend="redis")) is not None


def test_the_backend_is_chosen_by_configuration_not_by_reachability() -> None:
    """Falling back to memory when Redis happens to be down at boot is the failure this avoids.

    Under that design a deployment's ceiling would depend on whether one socket connected during
    startup, and the difference would never appear again. The store is built from the setting;
    an unreachable Redis is handled at request time by the breaker instead, where it is logged.
    """
    from careos.core.ratelimit import (
        InMemoryRateLimitStore,
        RedisRateLimitStore,
        build_rate_limit_store,
    )

    memory = build_rate_limit_store(_production_settings(rate_limit_backend="memory"))
    assert isinstance(memory, InMemoryRateLimitStore)

    # Nothing is listening on this port; construction must still yield the Redis store.
    redis_store = build_rate_limit_store(
        _production_settings(rate_limit_backend="redis", redis_url="redis://127.0.0.1:1/0")
    )
    assert isinstance(redis_store, RedisRateLimitStore)


def test_a_literal_path_resolves_to_itself_not_to_a_wildcard_sibling(app: FastAPI) -> None:
    """`/v1/visits/gaps` and `/v1/visits/{visit_id}` both match that URL.

    Whichever wins decides the tier, so the more specific template has to. The first version
    ordered templates by length, which picked the *parameterized* one because it is the longer
    string. Both are standard-tier today, so nothing broke — the bug would have surfaced the
    first time a literal route needed an exemption its wildcard sibling did not have.
    """
    from careos.core.ratelimit import resolve_route_path

    resolved = resolve_route_path(app, "/v1/visits/gaps", "GET")
    assert resolved is not None
    assert resolved[0] == "/v1/visits/gaps"


def test_a_clock_in_url_resolves_to_the_exempt_template(app: FastAPI) -> None:
    """The exemption has to apply to every visit id, not to a literal path nobody requests."""
    from careos.core.ratelimit import resolve_route_path

    resolved = resolve_route_path(app, f"/v1/visits/{uuid.uuid4()}/clock-in", "POST")
    assert resolved is not None
    assert resolved[0] == "/v1/visits/{visit_id}/clock-in"
    assert tier_for(resolved[0], "POST") is Tier.exempt
