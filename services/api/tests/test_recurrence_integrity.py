"""Scheduling windows must not change the underlying care-plan recurrence."""

import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from careos.core.errors import ConflictError, ValidationError
from careos.db.session import tenant_session
from careos.modules.scheduling import service
from careos.modules.scheduling.models import CarePlan, ScheduledVisit
from tests.conftest import TenantFixture, make_client_with_plan


def test_finite_recurrence_does_not_restart_in_a_later_window() -> None:
    anchor = date(2026, 1, 1)
    rule = {"rrule": "FREQ=DAILY;COUNT=3", "start_hour": 9}
    later = service.GenerationWindow(anchor + timedelta(days=1), anchor + timedelta(days=10))
    occurrences = service._materialize_occurrences(rule, later, anchor)
    assert [value.date() for value in occurrences] == [
        anchor + timedelta(days=1),
        anchor + timedelta(days=2),
    ]
    after_end = service.GenerationWindow(anchor + timedelta(days=3), later.end)
    assert service._materialize_occurrences(rule, after_end, anchor) == []


def test_interval_is_anchored_to_plan_start() -> None:
    anchor = date(2026, 1, 1)
    rule = {"rrule": "FREQ=DAILY;INTERVAL=2", "start_hour": 9}
    window = service.GenerationWindow(anchor + timedelta(days=1), anchor + timedelta(days=5))
    assert service._materialize_occurrences(rule, window, anchor) == [
        datetime(2026, 1, 3, 9, tzinfo=UTC),
        datetime(2026, 1, 5, 9, tzinfo=UTC),
    ]


def test_invalid_rule_and_window_raise_domain_errors() -> None:
    anchor = date(2026, 1, 1)
    window = service.GenerationWindow(anchor, anchor + timedelta(days=1))
    with pytest.raises(ConflictError):
        service._materialize_occurrences({"rrule": "FREQ=DAILY", "start_hour": 25}, window, anchor)
    with pytest.raises(ValidationError):
        service._materialize_occurrences(
            {"rrule": "FREQ=DAILY"},
            service.GenerationWindow(window.end, window.start),
            anchor,
        )


def test_high_frequency_expansion_stops_at_visit_limit() -> None:
    anchor = date(2026, 1, 1)
    with pytest.raises(ConflictError, match="visit limit"):
        service._materialize_occurrences(
            {"rrule": "FREQ=SECONDLY"},
            service.GenerationWindow(anchor, anchor),
            anchor,
        )


async def test_concurrent_generation_does_not_duplicate_visits(tenant_a: TenantFixture) -> None:
    _, plan_id = await make_client_with_plan(tenant_a, service_code=None)
    async with tenant_session(tenant_a.agency_id) as session:
        plan = await session.get(CarePlan, plan_id)
        assert plan is not None
        anchor = plan.effective_start
        plan.visit_frequency_rule = {"rrule": "FREQ=DAILY;COUNT=5", "start_hour": 9}
        plan.effective_end = anchor + timedelta(days=2)

    async def generate() -> int:
        async with tenant_session(tenant_a.agency_id) as session:
            plan = await session.get(CarePlan, plan_id)
            assert plan is not None
            rows = await service.generate_visits(
                session,
                principal=tenant_a.principal(),
                care_plan=plan,
                window=service.GenerationWindow(anchor, anchor + timedelta(days=10)),
                duration_minutes=60,
            )
            return len(rows)

    counts = await asyncio.wait_for(asyncio.gather(generate(), generate()), timeout=15)
    assert sorted(counts) == [0, 3]
    async with tenant_session(tenant_a.agency_id) as session:
        count = (
            await session.execute(
                select(func.count())
                .select_from(ScheduledVisit)
                .where(ScheduledVisit.care_plan_id == plan_id)
            )
        ).scalar_one()
    assert count == 3
