"""Exercise the workforce worker on PostgreSQL and the existing exception queue."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from careos.core.audit import AuditAction
from careos.db.session import tenant_session
from careos.modules.audit.models import AuditLog
from careos.modules.credentialing.models import Caregiver
from careos.modules.scheduling import exceptions_service
from careos.modules.scheduling.models import ComplianceException, ScheduledVisit, VisitStatus
from careos.workers import runner, workforce
from tests.conftest import TenantFixture, make_client_with_plan


async def _visit(tenant, start, *, status=VisitStatus.assigned):
    _, plan_id = await make_client_with_plan(tenant, service_code=None)
    async with tenant_session(tenant.agency_id) as session:
        visit = ScheduledVisit(
            agency_id=tenant.agency_id,
            care_plan_id=plan_id,
            caregiver_id=tenant.caregiver_id,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
            status=status,
        )
        session.add(visit)
        await session.flush()
        return visit.id


async def _alerts(tenant, *, include_resolved=False):
    async with tenant_session(tenant.agency_id) as session:
        query = select(ComplianceException).where(ComplianceException.rule_key.in_(workforce.RULES))
        if not include_resolved:
            query = query.where(ComplianceException.resolved_at.is_(None))
        return list((await session.execute(query)).scalars().all())


async def test_worker_raises_refreshes_and_clears_current_conditions(
    tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    now = datetime.now(UTC)
    start = now + timedelta(hours=4)
    visit_id = await _visit(tenant_a, start)
    later = await _visit(tenant_a, now + timedelta(days=3))
    other = await _visit(tenant_b, start)
    async with tenant_session(tenant_a.agency_id) as session:
        caregiver = await session.get(Caregiver, tenant_a.caregiver_id)
        assert caregiver is not None
        caregiver.availability_windows = [
            {
                "start": start.isoformat(),
                "end": (start + timedelta(hours=1)).isoformat(),
                "available": False,
            }
        ]

    first = await workforce.monitor_agency(tenant_a.agency_id, now=now)
    assert first.examined == 2 and first.raised == 2
    alerts = await _alerts(tenant_a)
    assert {(a.rule_key, a.entity_id) for a in alerts} == {
        (workforce.RISK_RULE, visit_id),
        (workforce.CONFIRM_RULE, visit_id),
    }
    assert not await _alerts(tenant_b)
    second = await workforce.monitor_agency(tenant_a.agency_id, now=now)
    assert second.raised == 0 and second.refreshed == 2
    assert {a.id for a in await _alerts(tenant_a)} == {a.id for a in alerts}

    async with tenant_session(tenant_a.agency_id) as session:
        caregiver = await session.get(Caregiver, tenant_a.caregiver_id)
        visit = await session.get(ScheduledVisit, visit_id)
        assert caregiver is not None and visit is not None
        caregiver.availability_windows = []
        visit.status = VisitStatus.confirmed

    third = await workforce.monitor_agency(tenant_a.agency_id, now=now)
    assert third.resolved == 2
    assert not await _alerts(tenant_a)
    history = await _alerts(tenant_a, include_resolved=True)
    assert len(history) == 2
    assert all(a.details["resolution_source"] == "workforce_monitor" for a in history)
    async with tenant_session(tenant_a.agency_id) as session:
        visit = await session.get(ScheduledVisit, visit_id)
        future = await session.get(ScheduledVisit, later)
        assert visit is not None and visit.status == VisitStatus.confirmed
        assert future is not None and future.status == VisitStatus.assigned
        assert await session.get(ScheduledVisit, other) is None
        entries = list(
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action.in_(
                            (
                                AuditAction.workforce_alert_raised,
                                AuditAction.workforce_alert_resolved,
                            )
                        )
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(entries) == 4
        assert all(e.actor_user_id is None for e in entries)
        assert all(e.after_state["source"] == "workforce_monitor" for e in entries)


async def test_past_unconfirmed_visit_is_not_silently_resolved(tenant_a: TenantFixture) -> None:
    now = datetime.now(UTC)
    visit_id = await _visit(tenant_a, now + timedelta(hours=1))
    await workforce.monitor_agency(tenant_a.agency_id, now=now)
    later = await workforce.monitor_agency(tenant_a.agency_id, now=now + timedelta(hours=3))
    assert later.examined == 1 and later.resolved == 0
    alerts = await _alerts(tenant_a)
    assert [a.entity_id for a in alerts] == [visit_id]
    assert alerts[0].message == "Scheduled start passed without caregiver confirmation"
    aged = await workforce.monitor_agency(tenant_a.agency_id, now=now + timedelta(days=2))
    assert aged.examined == 0 and aged.resolved == 0
    assert [a.entity_id for a in await _alerts(tenant_a)] == [visit_id]
    async with tenant_session(tenant_a.agency_id) as session:
        visit = await session.get(ScheduledVisit, visit_id)
        assert visit is not None
        visit.status = VisitStatus.cancelled
    result = await workforce.monitor_agency(tenant_a.agency_id, now=now + timedelta(hours=3))
    assert result.resolved == 1


async def test_runner_wires_monitor_and_reopens_unresolved_condition(
    tenant_a: TenantFixture, tenant_b: TenantFixture
) -> None:
    start = datetime.now(UTC) + timedelta(hours=2)
    first = await _visit(tenant_a, start)
    second = await _visit(tenant_b, start)
    job = next(job for job in runner.default_jobs() if job.name == "workforce_monitor")
    summary = await runner.run_tick([job])
    assert summary.failed == 0 and summary.ran >= 2
    alert = (await _alerts(tenant_a))[0]
    assert alert.entity_id == first
    assert (await _alerts(tenant_b))[0].entity_id == second
    async with tenant_session(tenant_a.agency_id) as session:
        await exceptions_service.resolve_exception(
            session,
            principal=tenant_a.principal(),
            exception_id=alert.id,
            note="Reviewed, confirmation still outstanding",
        )
    result = await workforce.monitor_agency(tenant_a.agency_id)
    assert result.raised == 1
    reopened = (await _alerts(tenant_a))[0]
    assert reopened.id != alert.id and reopened.entity_id == first
    assert len(await _alerts(tenant_a, include_resolved=True)) == 2


async def test_exception_limit_applies_after_urgency_sort(tenant_a: TenantFixture) -> None:
    now = datetime.now(UTC)
    visit_id = await _visit(tenant_a, now + timedelta(hours=1))
    async with tenant_session(tenant_a.agency_id) as session:
        rows = [
            ComplianceException(
                agency_id=tenant_a.agency_id,
                rule_key=f"synthetic.rule_{index}",
                severity=severity,
                entity_type="visit",
                entity_id=visit_id,
                message="Synthetic test",
                details={},
                created_at=now + timedelta(seconds=index),
            )
            for index, severity in enumerate(("info", "warning", "critical", "critical"))
        ]
        session.add_all(rows)
        await session.flush()
        result = await exceptions_service.list_exceptions(session, limit=2)
        assert [r.id for r in result] == [rows[2].id, rows[3].id]


async def test_monitor_catches_recent_unconfirmed_start_on_first_pass(
    tenant_a: TenantFixture,
) -> None:
    now = datetime.now(UTC)
    recent = await _visit(tenant_a, now - timedelta(hours=2))
    await _visit(tenant_a, now - timedelta(days=2))
    run = await workforce.monitor_agency(tenant_a.agency_id, now=now)
    assert run.examined == 1 and run.raised == 1
    alerts = await _alerts(tenant_a)
    assert [a.entity_id for a in alerts] == [recent]
    assert alerts[0].message == "Scheduled start passed without caregiver confirmation"


async def test_scan_limit_fails_without_closing_existing_alerts(
    tenant_a: TenantFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    await _visit(tenant_a, now + timedelta(hours=1))
    await workforce.monitor_agency(tenant_a.agency_id, now=now)
    before = await _alerts(tenant_a)
    await _visit(tenant_a, now + timedelta(hours=3))
    monkeypatch.setattr(workforce, "MAX_SCAN", 1)
    with pytest.raises(RuntimeError, match="safety limit"):
        await workforce.monitor_agency(tenant_a.agency_id, now=now)
    after = await _alerts(tenant_a)
    assert [a.id for a in after] == [a.id for a in before]
    assert after[0].details == before[0].details
