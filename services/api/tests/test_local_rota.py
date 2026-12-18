"""Local recurrence preserves wall-clock time and rejects unsafe DST times."""

import asyncio
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from careos.core.errors import ConflictError, ValidationError
from careos.db.session import tenant_session
from careos.modules.credentialing.models import Caregiver, Credential, VerificationStatus
from careos.modules.scheduling.models import CarePlan, ScheduledVisit, VisitStatus
from careos.modules.scheduling.recurrence_time import plan_timezone, resolve_wall_time
from careos.modules.scheduling.service import (
    GenerationWindow,
    _materialize_occurrences,
    credential_covers_visit,
)
from tests.conftest import TenantFixture, make_client_with_plan


def test_local_daily_recurrence_preserves_hour_across_spring_transition() -> None:
    start = date(2026, 3, 7)
    rule = {"rrule": "FREQ=DAILY;COUNT=3", "start_hour": 9, "timezone": "America/New_York"}
    assert _materialize_occurrences(rule, GenerationWindow(start, date(2026, 3, 9)), start) == [
        datetime(2026, 3, 7, 14, tzinfo=UTC),
        datetime(2026, 3, 8, 13, tzinfo=UTC),
        datetime(2026, 3, 9, 13, tzinfo=UTC),
    ]


@pytest.mark.parametrize(
    ("day", "hour"),
    [(date(2026, 3, 8), 2), (date(2026, 11, 1), 1)],
)
def test_ambiguous_and_nonexistent_occurrences_block(day: date, hour: int) -> None:
    rule = {
        "rrule": "FREQ=DAILY;COUNT=1",
        "start_hour": hour,
        "start_minute": 30,
        "timezone": "America/New_York",
    }
    with pytest.raises(ConflictError):
        _materialize_occurrences(rule, GenerationWindow(day, day), day)


def test_legacy_utc_and_plan_anchor_are_preserved() -> None:
    start = date(2026, 3, 7)
    rule = {"rrule": "FREQ=DAILY;COUNT=3", "start_hour": 9}
    assert _materialize_occurrences(
        rule, GenerationWindow(date(2026, 3, 8), date(2026, 3, 12)), start
    ) == [datetime(2026, 3, 8, 9, tzinfo=UTC), datetime(2026, 3, 9, 9, tzinfo=UTC)]


def test_local_midnight_maps_to_previous_utc_date_in_positive_offset() -> None:
    zone = plan_timezone({"timezone": "Pacific/Auckland"})
    assert resolve_wall_time(datetime(2026, 12, 10), zone) == datetime(2026, 12, 9, 11, tzinfo=UTC)


@pytest.mark.parametrize("value", ["Invalid/Zone", "../UTC", "", 123])
def test_invalid_timezone_fails_closed(value: object) -> None:
    with pytest.raises(ValidationError):
        plan_timezone({"timezone": value})


def test_local_rule_cannot_replace_plan_anchor() -> None:
    day = date(2026, 3, 7)
    rule = {
        "rrule": "DTSTART:20260301T090000\nRRULE:FREQ=DAILY;COUNT=3",
        "timezone": "America/New_York",
    }
    with pytest.raises(ConflictError):
        _materialize_occurrences(rule, GenerationWindow(day, day), day)


def test_credential_issue_date_must_cover_local_and_utc_dates() -> None:
    visit = ScheduledVisit(
        scheduled_start=datetime(2027, 1, 5, 3, tzinfo=UTC),
        scheduled_end=datetime(2027, 1, 5, 4, tzinfo=UTC),
    )
    credential = Credential(
        credential_type="RN",
        verification_status=VerificationStatus.verified,
        issue_date=date(2027, 1, 5),
    )
    zone = plan_timezone({"timezone": "America/New_York"})
    assert credential_covers_visit(credential, visit)
    assert not credential_covers_visit(credential, visit, zone)
    credential.issue_date = date(2027, 1, 4)
    assert credential_covers_visit(credential, visit, zone)


async def test_local_generation_and_weekday_assignment(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    client_id, _ = await make_client_with_plan(tenant_a, service_code=None)
    day = datetime.now(UTC).date() + timedelta(days=14)
    rule = {"rrule": "FREQ=DAILY;COUNT=1", "start_hour": 22, "timezone": "America/New_York"}
    body = {
        "visit_frequency_rule": rule,
        "effective_start": day.isoformat(),
        "effective_end": day.isoformat(),
        "authorized_tasks": [],
    }
    headers = tenant_a.headers()
    create_url = f"/v1/clients/{client_id}/care-plans"
    invalid = {**body, "visit_frequency_rule": {**rule, "timezone": "localtime"}}
    assert (await client.post(create_url, headers=headers, json=invalid)).status_code == 422
    created = await client.post(create_url, headers=headers, json=body)
    assert created.status_code == 201, created.text
    plan_id = created.json()["id"]
    root = f"/v1/care-plans/{plan_id}"
    params = {"window_start": day.isoformat(), "window_end": day.isoformat()}
    denied = await client.get(
        root + "/generation-preview", headers=tenant_b.headers(), params=params
    )
    assert denied.status_code == 404
    response = await client.get(root + "/generation-preview", headers=headers, params=params)
    assert response.status_code == 200, response.text
    view = response.json()
    assert view["timezone"] == "America/New_York"
    expected = resolve_wall_time(
        datetime.combine(day, datetime.min.time()).replace(hour=22), plan_timezone(rule)
    )
    assert datetime.fromisoformat(view["items"][0]["start"]) == expected
    assert expected.date() == day + timedelta(days=1)
    generate = root + "/generate-visits"
    assert (await client.post(generate, headers=headers, json=params)).status_code == 409
    result = await client.post(
        generate, headers=headers, json={**params, "preview_token": view["snapshot_token"]}
    )
    assert result.status_code == 201, result.text
    visit_id = result.json()[0]["id"]
    caregiver_id = tenant_a.caregiver_id
    assert caregiver_id is not None
    async with tenant_session(tenant_a.agency_id) as session:
        caregiver = await session.get(Caregiver, caregiver_id)
        assert caregiver is not None
        caregiver.availability_windows = [
            {
                "start": expected.isoformat(),
                "end": (expected + timedelta(hours=1)).isoformat(),
                "available": True,
            }
        ]
    saved = await client.post(
        root + "/rota-template",
        headers=headers,
        json={
            "request_reference": str(uuid.uuid4()),
            "expected_version": 0,
            "effective_start": day.isoformat(),
            "effective_end": day.isoformat(),
            "rules": [{"weekday": day.weekday(), "caregiver_id": str(caregiver_id)}],
            "rationale": "Local weekday continuity.",
        },
    )
    assert saved.status_code == 201, saved.text
    review = await client.get(root + "/rota-assignment-preview", headers=headers, params=params)
    assert review.status_code == 200, review.text
    snapshot = review.json()
    assert snapshot["timezone"] == "America/New_York"
    assert snapshot["counts"] == {"eligible": 1}
    applied = await client.post(
        root + "/rota-assignment-apply",
        headers=headers,
        json={
            **params,
            "request_reference": str(uuid.uuid4()),
            "snapshot_token": snapshot["snapshot_token"],
            "acknowledge_unfilled_exceptions": True,
        },
    )
    assert applied.status_code == 201, applied.text
    assert applied.json()["assigned_visit_ids"] == [visit_id]


async def test_cross_plan_generation_race_holds_second_occurrence(
    client, tenant_a: TenantFixture
) -> None:
    client_id, first = await make_client_with_plan(tenant_a, service_code=None)
    day = datetime.now(UTC).date() + timedelta(days=14)
    async with tenant_session(tenant_a.agency_id) as session:
        plan = await session.get(CarePlan, first)
        assert plan is not None
        plan.effective_start = day
        plan.visit_frequency_rule = {"rrule": "FREQ=DAILY;COUNT=1", "start_hour": 9}
        other = CarePlan(
            agency_id=tenant_a.agency_id,
            client_id=client_id,
            effective_start=day,
            authorized_tasks=[],
            visit_frequency_rule=plan.visit_frequency_rule,
        )
        session.add(other)
        await session.flush()
        second = other.id
    headers = tenant_a.headers()
    params = {"window_start": day.isoformat(), "window_end": day.isoformat()}
    roots = [f"/v1/care-plans/{plan}" for plan in (first, second)]
    previews = await asyncio.gather(
        *(
            client.get(root + "/generation-preview", headers=headers, params=params)
            for root in roots
        )
    )
    assert all(response.status_code == 200 for response in previews)
    results = await asyncio.gather(
        *(
            client.post(
                root + "/generate-visits",
                headers=headers,
                json={**params, "preview_token": preview.json()["snapshot_token"]},
            )
            for root, preview in zip(roots, previews, strict=True)
        )
    )
    assert sorted(response.status_code for response in results) == [201, 409]
    failed_index = next(i for i, response in enumerate(results) if response.status_code == 409)
    failed_root = roots[failed_index]
    review = await client.get(failed_root + "/generation-preview", headers=headers, params=params)
    assert review.status_code == 200, review.text
    blocked = review.json()
    assert blocked["counts"]["conflict"] == 1
    assert blocked["items"][0]["overlap_count"] == 1
    async with tenant_session(tenant_a.agency_id) as session:
        rows = (
            (
                await session.execute(
                    select(ScheduledVisit).where(ScheduledVisit.care_plan_id.in_([first, second]))
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 1
        assert rows[0].status == VisitStatus.open
