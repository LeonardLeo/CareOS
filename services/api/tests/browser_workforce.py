"""Opt-in full-stack browser test, run explicitly by the workforce browser CI job."""

import asyncio
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy import select

from careos.config import get_settings
from careos.core.audit import AuditAction
from careos.core.security import create_token
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.credentialing.models import Caregiver, EmploymentStatus, ExclusionCheckStatus
from careos.modules.scheduling.models import (
    CarePlan,
    ComplianceException,
    EVVRecord,
    ScheduledVisit,
    VisitStatus,
)
from careos.modules.webhooks.models import (
    DeliveryStatus,
    SubscriptionStatus,
    WebhookDelivery,
    WebhookEvent,
    WebhookSubscription,
)
from careos.workers import workforce
from tests.conftest import TenantFixture, make_client_with_plan
from tests.test_correction_review import make_reviewer

ROOT = Path(__file__).resolve().parents[3]
WEB = ROOT / "apps" / "admin-web"
MOBILE = ROOT / "apps" / "caregiver-app"


async def wait_ready(url: str) -> None:
    async with httpx.AsyncClient() as client:
        for _ in range(100):
            try:
                response = await client.get(url, timeout=2)
                if response.is_success:
                    return
            except httpx.RequestError:
                pass
            await asyncio.sleep(0.5)
    raise RuntimeError(f"Service did not start: {url}")


async def test_workforce_browser(tenant_a: TenantFixture, tmp_path: Path, monkeypatch) -> None:
    # Use a wider lead time for this deterministic synthetic visit two days ahead.
    monkeypatch.setattr(get_settings(), "worker_confirmation_lead_hours", 72)
    _, plan_id = await make_client_with_plan(
        tenant_a, service_code=None, legal_name="Synthetic Client A"
    )
    start = (datetime.now(UTC) + timedelta(days=2)).replace(second=0, microsecond=0)
    end = start + timedelta(hours=1)
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    series_first = midnight + timedelta(days=10)
    series_last = series_first + timedelta(days=7)
    async with tenant_session(tenant_a.agency_id) as session:
        original = await session.get(Caregiver, tenant_a.caregiver_id)
        assert original is not None
        original.legal_name = "Morgan Reed"
        alternative = Caregiver(
            agency_id=tenant_a.agency_id,
            legal_name="Avery Chen",
            employment_status=EmploymentStatus.active,
            exclusion_check_status=ExclusionCheckStatus.cleared,
            availability_windows=[
                {"start": start.isoformat(), "end": end.isoformat(), "available": True}
            ],
            geo_lat=40.7128,
            geo_lng=-74.0060,
        )
        visit = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            caregiver_id=original.id,
            scheduled_start=start,
            scheduled_end=end,
            status=VisitStatus.confirmed,
        )
        carry = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            scheduled_start=midnight - timedelta(hours=2),
            scheduled_end=midnight + timedelta(hours=2),
            status=VisitStatus.open,
        )
        night = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            scheduled_start=midnight + timedelta(hours=47),
            scheduled_end=midnight + timedelta(hours=51),
            status=VisitStatus.open,
        )
        simultaneous = ScheduledVisit(
            agency_id=tenant_a.agency_id,
            care_plan_id=plan_id,
            scheduled_start=midnight + timedelta(hours=47, minutes=30),
            scheduled_end=midnight + timedelta(hours=49),
            status=VisitStatus.open,
        )
        session.add_all([alternative, visit, carry, night, simultaneous])
        await session.flush()
        original_id, alternative_id, visit_id = original.id, alternative.id, visit.id
        carry_id, night_id, simultaneous_id = carry.id, night.id, simultaneous.id

    reviewer_id = await make_reviewer(tenant_a)
    env = dict(os.environ)
    env.update(
        CAREOS_API_URL="http://127.0.0.1:8100",
        WORKFORCE_BROWSER_SESSION=tenant_a.token(),
        CORRECTION_REVIEWER_SESSION=tenant_a.token(Role.clinical_supervisor, reviewer_id),
        WORKFORCE_REPLACEMENT_SESSION=create_token(
            user_id=tenant_a.owner_id,
            agency_id=tenant_a.agency_id,
            role=Role.caregiver,
            token_type="access",
            caregiver_id=alternative_id,
        ),
        WORKFORCE_CAREGIVER=str(original_id),
        WORKFORCE_VISIT=str(visit_id),
        WORKFORCE_START=start.strftime("%Y-%m-%dT%H:%M"),
        WORKFORCE_END=end.strftime("%Y-%m-%dT%H:%M"),
        WORKFORCE_CARRY=str(carry_id),
        WORKFORCE_NIGHT=str(night_id),
        WORKFORCE_SIMULTANEOUS=str(simultaneous_id),
        WORKFORCE_SERIES_FIRST=series_first.date().isoformat(),
        WORKFORCE_SERIES_LAST=series_last.date().isoformat(),
        WORKFORCE_SERIES_WEEKDAY=str((series_first.weekday() + 1) % 7),
    )
    processes = []
    monitor_task: asyncio.Task | None = None

    async def monitor_for_browser() -> None:
        while True:
            await workforce.monitor_agency(tenant_a.agency_id)
            await asyncio.sleep(0.5)

    with (tmp_path / "api.log").open("w") as api_log, (tmp_path / "web.log").open("w") as web_log:
        try:
            processes.append(
                await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "careos.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8100",
                    env=env,
                    stdout=api_log,
                    stderr=api_log,
                )
            )
            await wait_ready("http://127.0.0.1:8100/health")
            processes.append(
                await asyncio.create_subprocess_exec(
                    "node",
                    "node_modules/next/dist/bin/next",
                    "start",
                    "-H",
                    "127.0.0.1",
                    "-p",
                    "3100",
                    cwd=WEB,
                    env=env,
                    stdout=web_log,
                    stderr=web_log,
                )
            )
            await wait_ready("http://127.0.0.1:3100/login")
            processes.append(
                await asyncio.create_subprocess_exec(
                    "node",
                    "node_modules/vite/bin/vite.js",
                    "preview",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "3001",
                    "--strictPort",
                    cwd=MOBILE,
                    env=env,
                    stdout=web_log,
                    stderr=web_log,
                )
            )
            await wait_ready("http://127.0.0.1:3001/")
            monitor_task = asyncio.create_task(monitor_for_browser())
            browser = await asyncio.create_subprocess_exec(
                "node", "scripts/check-workforce-browser.mjs", cwd=WEB, env=env
            )
            processes.append(browser)
            browser_wait = asyncio.create_task(browser.wait())
            try:
                done, _ = await asyncio.wait(
                    (browser_wait, monitor_task),
                    timeout=150,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if monitor_task in done:
                    monitor_task.result()
                    raise AssertionError("Workforce monitor exited unexpectedly")
                assert browser_wait in done, "Browser journey timed out"
                assert browser_wait.result() == 0
            finally:
                if not browser_wait.done():
                    browser_wait.cancel()
                    await asyncio.gather(browser_wait, return_exceptions=True)
            async with tenant_session(tenant_a.agency_id) as session:
                updated = await session.get(ScheduledVisit, visit_id)
                assert updated is not None
                assert updated.caregiver_id == alternative_id
                assert updated.status == VisitStatus.confirmed
                original = await session.get(Caregiver, original_id)
                assert original is not None
                actual = original.availability_windows
                assert len(actual) == 5
                expected = [
                    (start, end, False),
                    (series_first + timedelta(hours=22), series_first + timedelta(hours=23), True),
                    (series_first + timedelta(hours=23), series_first + timedelta(days=1), False),
                    (series_first + timedelta(days=1), series_first + timedelta(hours=26), True),
                    (series_last + timedelta(hours=22), series_last + timedelta(hours=26), True),
                ]
                for interval, (left, right, available) in zip(actual, expected, strict=True):
                    assert interval["available"] is available
                    assert datetime.fromisoformat(interval["start"]) == left
                    assert datetime.fromisoformat(interval["end"]) == right
            # Independent visits exercise both a former and a restored caregiver.
            dispute_rule = "evv.offline_assignment_dispute"
            for restored in (False, True):
                _, dispute_plan = await make_client_with_plan(
                    tenant_a, service_code=None, legal_name="Synthetic Disputed Visit"
                )
                now = datetime.now(UTC)
                dispute_start = now + timedelta(hours=4 if restored else 2)
                timezone = "UTC" if now.date() == dispute_start.date() else "America/Los_Angeles"
                async with tenant_session(tenant_a.agency_id) as session:
                    disputed = ScheduledVisit(
                        agency_id=tenant_a.agency_id,
                        care_plan_id=dispute_plan,
                        caregiver_id=original_id,
                        scheduled_start=dispute_start,
                        scheduled_end=dispute_start + timedelta(hours=1),
                        status=VisitStatus.confirmed,
                    )
                    session.add(disputed)
                    await session.flush()
                    dispute_id = disputed.id
                env.update(
                    DISPUTE_VISIT=str(dispute_id),
                    DISPUTE_ORIGINAL_TOKEN=tenant_a.token(Role.caregiver),
                    DISPUTE_REPLACEMENT=str(alternative_id),
                    DISPUTE_TIMEZONE=timezone,
                    DISPUTE_RESTORE="1" if restored else "0",
                )
                dispute_browser = await asyncio.create_subprocess_exec(
                    "node", "scripts/check-offline-review-browser.mjs", cwd=WEB, env=env
                )
                processes.append(dispute_browser)
                assert await asyncio.wait_for(dispute_browser.wait(), timeout=150) == 0
                async with tenant_session(tenant_a.agency_id) as session:
                    current = await session.get(ScheduledVisit, dispute_id)
                    expected_caregiver = original_id if restored else alternative_id
                    assert current is not None and current.caregiver_id == expected_caregiver
                    assert current.status == VisitStatus.assigned
                    evv = await session.execute(
                        select(EVVRecord).where(EVVRecord.scheduled_visit_id == dispute_id)
                    )
                    assert evv.scalar_one_or_none() is None
                    cases = list(
                        (
                            await session.execute(
                                select(ComplianceException).where(
                                    ComplianceException.rule_key == dispute_rule,
                                    ComplianceException.details["visit_id"].as_string()
                                    == str(dispute_id),
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    assert len(cases) == 2
                    assert sum(case.resolved_at is not None for case in cases) == 1
                    assert {case.details["action_kind"] for case in cases} == {
                        "clock_in",
                        "clock_out",
                    }
            async with tenant_session(tenant_a.agency_id) as session:
                evv_before = (await session.execute(select(EVVRecord.id))).scalars().all()
            async with tenant_session(tenant_a.agency_id) as session:
                correction_source = (
                    await session.execute(
                        select(ComplianceException).where(
                            ComplianceException.rule_key == dispute_rule,
                            ComplianceException.resolved_at.is_not(None),
                            ComplianceException.details["visit_id"].as_string() == str(dispute_id),
                        )
                    )
                ).scalar_one()
                source_id = correction_source.id
                open_source_id = (
                    await session.execute(
                        select(ComplianceException.id).where(
                            ComplianceException.rule_key == dispute_rule,
                            ComplianceException.resolved_at.is_(None),
                            ComplianceException.details["visit_id"].as_string() == str(dispute_id),
                        )
                    )
                ).scalar_one()
            env["CORRECTION_SOURCE"] = str(source_id)
            env["RECONCILIATION_OPEN_SOURCE"] = str(open_source_id)
            correction_browser = await asyncio.create_subprocess_exec(
                "node", "scripts/check-correction-review-browser.mjs", cwd=WEB, env=env
            )
            processes.append(correction_browser)
            assert await asyncio.wait_for(correction_browser.wait(), timeout=120) == 0
            async with tenant_session(tenant_a.agency_id) as session:
                corrections = (
                    (
                        await session.execute(
                            select(ComplianceException).where(
                                ComplianceException.rule_key == "evv.correction_review_required"
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                assert len(corrections) == 3
                original_chain = [row for row in corrections if row.entity_id == source_id]
                old, current = sorted(original_chain, key=lambda row: row.details["revision"])
                assert old.details["review_status"] == "superseded"
                assert old.details["superseded_by_case_id"] == str(current.id)
                assert current.details["previous_case_id"] == str(old.id)
                assert current.resolved_by_user_id == reviewer_id
                assert current.details["review_status"] == "endorsed_for_external_review"
                assert old.entity_id == current.entity_id == source_id
                reconciled = (
                    await session.execute(
                        select(AuditLog).where(
                            AuditLog.action == AuditAction.evv_reconciliation_recorded.value,
                            AuditLog.entity_id == dispute_id,
                        )
                    )
                ).scalar_one()
                assert reconciled.actor_user_id == reviewer_id
                assert reconciled.after_state is not None
                assert reconciled.after_state["applied"] is False
                assert reconciled.after_state["snapshot"]["distinct_candidate_times"] == 2
                impact = (
                    await session.execute(
                        select(AuditLog).where(
                            AuditLog.action == AuditAction.evv_correction_impact_recorded.value,
                            AuditLog.entity_id == dispute_id,
                        )
                    )
                ).scalar_one()
                assert impact.actor_user_id == reviewer_id
                assert impact.after_state is not None
                assessment = impact.after_state["snapshot"]
                assert assessment["reconciliation_decision_id"] == str(reconciled.id)
                assert assessment["execution_allowed"] is False
                assert assessment["applied"] is False
                assert assessment["exposure"]["financial_impact_assessed"] is False
                assert assessment["exposure"]["exposure"] == "no_local_record"
                visit = await session.get(ScheduledVisit, dispute_id)
                assert visit is not None and visit.status == VisitStatus.assigned
                assert visit.caregiver_id == original_id
                evv = await session.execute(
                    select(EVVRecord).where(EVVRecord.scheduled_visit_id == dispute_id)
                )
                assert evv.scalar_one_or_none() is None
            env["RECOVERY_ASSOCIATION_VISIT"] = str(dispute_id)
            recovery_browser = await asyncio.create_subprocess_exec(
                "node", "scripts/check-offline-recovery-browser.mjs", cwd=WEB, env=env
            )
            processes.append(recovery_browser)
            assert await asyncio.wait_for(recovery_browser.wait(), timeout=120) == 0
            async with tenant_session(tenant_a.agency_id) as session:
                case = (
                    await session.execute(
                        select(ComplianceException).where(
                            ComplianceException.rule_key == "evv.offline_recovery_required"
                        )
                    )
                ).scalar_one()
                assert case.resolved_at is not None
                assert case.details["report_status"] == "unverified"
                assert case.details["recovery_disposition"] == "external_followup"
                entry = (
                    await session.execute(
                        select(AuditLog).where(
                            AuditLog.action == AuditAction.evv_recovery_reported.value
                        )
                    )
                ).scalar_one()
                assert entry.after_state is not None
                assert entry.after_state["report"]["visit_id"] is None
                assert entry.after_state["report"]["device_action_reference"] is None
                assert case.details["associated_visit_id"] == str(dispute_id)
                association = (
                    await session.execute(
                        select(AuditLog).where(
                            AuditLog.action == AuditAction.evv_recovery_association_decided.value
                        )
                    )
                ).scalar_one()
                assert association.actor_user_id == reviewer_id
                assert association.after_state is not None
                assert association.after_state["identity_verified"] is False
                digest = (
                    await session.execute(
                        select(AuditLog).where(
                            AuditLog.action == AuditAction.evv_recovery_digest_observed.value
                        )
                    )
                ).scalar_one()
                assert digest.actor_user_id == reviewer_id
                assert digest.after_state is not None
                assert digest.after_state["matches_reported_digest"] is True
                assert digest.after_state["file_verified_by_server"] is False
                assert case.details["association_safety_status"] == "withdrawn"
                hold = (
                    await session.execute(
                        select(AuditLog).where(
                            AuditLog.action == AuditAction.evv_association_hold_decided.value
                        )
                    )
                ).scalar_one()
                assert hold.actor_user_id == reviewer_id
                assert hold.after_state is not None
                assert hold.after_state["identity_verified"] is False
                assert hold.after_state["applied"] is False
                evv_after = (await session.execute(select(EVVRecord.id))).scalars().all()
                assert set(evv_before) == set(evv_after)

            rota_client, rota_plan = await make_client_with_plan(
                tenant_a, service_code=None, legal_name="Synthetic Rota Client"
            )
            rota_start = (datetime.now(UTC) + timedelta(days=14)).replace(
                hour=16, minute=0, second=0, microsecond=0
            )
            async with tenant_session(tenant_a.agency_id) as session:
                plan = await session.get(CarePlan, rota_plan)
                assert plan is not None
                plan.effective_start = rota_start.date()
                plan.visit_frequency_rule = {
                    "rrule": "FREQ=DAILY;COUNT=3",
                    "start_hour": 9,
                    "timezone": "America/Phoenix",
                }
                first = ScheduledVisit(
                    agency_id=tenant_a.agency_id,
                    care_plan_id=rota_plan,
                    scheduled_start=rota_start,
                    scheduled_end=rota_start + timedelta(minutes=45),
                    status=VisitStatus.open,
                )
                cancelled = ScheduledVisit(
                    agency_id=tenant_a.agency_id,
                    care_plan_id=rota_plan,
                    scheduled_start=rota_start + timedelta(days=1),
                    scheduled_end=rota_start + timedelta(days=1, hours=1),
                    status=VisitStatus.cancelled,
                )
                session.add_all([first, cancelled])
                await session.flush()
                preserved = [first.id, cancelled.id]
            env["ROTA_CLIENT"] = str(rota_client)
            env["ROTA_PLAN"] = str(rota_plan)
            env["ROTA_START"] = rota_start.date().isoformat()
            env["ROTA_END"] = (rota_start + timedelta(days=2)).date().isoformat()
            rota_browser = await asyncio.create_subprocess_exec(
                "node", "scripts/check-rota-review-browser.mjs", cwd=WEB, env=env
            )
            processes.append(rota_browser)
            assert await asyncio.wait_for(rota_browser.wait(), timeout=120) == 0
            async with tenant_session(tenant_a.agency_id) as session:
                generated = (
                    (
                        await session.execute(
                            select(ScheduledVisit)
                            .where(ScheduledVisit.care_plan_id == rota_plan)
                            .order_by(ScheduledVisit.scheduled_start)
                        )
                    )
                    .scalars()
                    .all()
                )
                assert len(generated) == 3
                assert [row.id for row in generated[:2]] == preserved
                assert generated[0].scheduled_end == rota_start + timedelta(minutes=45)
                assert generated[1].status == VisitStatus.cancelled
                assert generated[2].status == VisitStatus.open
                assert generated[2].caregiver_id is None
                assert generated[2].scheduled_start == rota_start + timedelta(days=2)
                assert generated[2].scheduled_end == rota_start + timedelta(days=2, hours=1)
                selected_caregiver = await session.get(Caregiver, tenant_a.caregiver_id)
                assert selected_caregiver is not None
                selected_caregiver.availability_windows = [
                    *selected_caregiver.availability_windows,
                    {
                        "start": rota_start.isoformat(),
                        "end": (rota_start + timedelta(hours=1)).isoformat(),
                        "available": True,
                    },
                ]
            env["ROTA_CAREGIVER"] = str(tenant_a.caregiver_id)
            recurring_browser = await asyncio.create_subprocess_exec(
                "node", "scripts/check-recurring-assignment-browser.mjs", cwd=WEB, env=env
            )
            processes.append(recurring_browser)
            assert await asyncio.wait_for(recurring_browser.wait(), timeout=120) == 0
            async with tenant_session(tenant_a.agency_id) as session:
                rows = (
                    (
                        await session.execute(
                            select(ScheduledVisit)
                            .where(ScheduledVisit.care_plan_id == rota_plan)
                            .order_by(ScheduledVisit.scheduled_start)
                        )
                    )
                    .scalars()
                    .all()
                )
                assert rows[0].caregiver_id == tenant_a.caregiver_id
                assert rows[0].status == VisitStatus.assigned
                assert rows[1].status == VisitStatus.cancelled
                assert rows[2].status == VisitStatus.open
                assert rows[2].caregiver_id is None
                edited_id = rows[2].id
                replace_id = rows[0].id
                target = await session.get(Caregiver, alternative_id)
                assert target is not None
                target.availability_windows = [
                    *target.availability_windows,
                    {
                        "start": rota_start.isoformat(),
                        "end": (rota_start + timedelta(minutes=45)).isoformat(),
                        "available": True,
                    },
                ]
                # Synthetic pre-notice release, outside the rota editing window.
                # Backdated audit fixture represents an imported historical event.
                historical_start = rota_start + timedelta(days=10)
                historical_visit = ScheduledVisit(
                    agency_id=tenant_a.agency_id,
                    care_plan_id=rota_plan,
                    scheduled_start=historical_start,
                    scheduled_end=historical_start + timedelta(hours=1),
                    status=VisitStatus.cancelled,
                    required_tasks=[],
                )
                session.add(historical_visit)
                await session.flush()
                historical_source = AuditLog(
                    agency_id=tenant_a.agency_id,
                    action=AuditAction.visit_cancelled.value,
                    entity_type="scheduled_visit",
                    entity_id=historical_visit.id,
                    occurred_at=datetime.now(UTC) - timedelta(hours=2),
                    before_state={
                        "status": "assigned",
                        "caregiver_id": str(alternative_id),
                        "scheduled_start": historical_start.isoformat(),
                        "scheduled_end": (historical_start + timedelta(hours=1)).isoformat(),
                    },
                    after_state={
                        "status": "cancelled",
                        "caregiver_id": None,
                        "replacement_visit_id": str(uuid.uuid4()),
                    },
                )
                session.add(historical_source)
                await session.flush()
                historical_source_id = str(historical_source.id)
            env["ROTA_EDIT_VISIT"] = str(edited_id)
            env["ROTA_REPLACE_VISIT"] = str(replace_id)
            env["ROTA_REPLACE_CAREGIVER"] = str(alternative_id)
            env["ROTA_HISTORICAL_SOURCE"] = historical_source_id
            edit_browser = await asyncio.create_subprocess_exec(
                "node", "scripts/check-rota-edit-browser.mjs", cwd=WEB, env=env
            )
            processes.append(edit_browser)
            assert await asyncio.wait_for(edit_browser.wait(), timeout=120) == 0
            async with tenant_session(tenant_a.agency_id) as session:
                original = await session.get(ScheduledVisit, edited_id)
                assert original is not None
                assert original.status == VisitStatus.cancelled
                replacement = (
                    await session.execute(
                        select(ScheduledVisit).where(
                            ScheduledVisit.care_plan_id == rota_plan,
                            ScheduledVisit.scheduled_start
                            == rota_start + timedelta(days=2, hours=2),
                        )
                    )
                ).scalar_one()
                assert replacement.status == VisitStatus.open
                assert replacement.caregiver_id is None
                assert replacement.scheduled_end == rota_start + timedelta(days=2, hours=3)
                reassigned = await session.get(ScheduledVisit, replace_id)
                assert reassigned is not None
                assert reassigned.caregiver_id is None
                assert reassigned.status == VisitStatus.cancelled
                assert reassigned.scheduled_start == rota_start
                assert reassigned.scheduled_end == rota_start + timedelta(minutes=45)
                moved_assignment = (
                    await session.execute(
                        select(ScheduledVisit).where(
                            ScheduledVisit.care_plan_id == rota_plan,
                            ScheduledVisit.scheduled_start == rota_start + timedelta(hours=2),
                        )
                    )
                ).scalar_one()
                assert moved_assignment.status == VisitStatus.open
                assert moved_assignment.caregiver_id is None
                assert moved_assignment.scheduled_end == rota_start + timedelta(hours=2, minutes=45)
                reconstructed = (
                    await session.execute(
                        select(AuditLog).where(
                            AuditLog.action
                            == AuditAction.caregiver_schedule_change_issued.value,
                            AuditLog.after_state["source_audit_id"].as_string()
                            == historical_source_id,
                        )
                    )
                ).scalar_one()
                assert reconstructed.after_state["historical_only"] is True
                assert reconstructed.after_state["time_basis"] == "source_audit"
                assert reconstructed.entity_id == alternative_id
                assert (
                    await session.execute(
                        select(WebhookDelivery).where(
                            WebhookDelivery.payload["notice_id"].as_string()
                            == str(reconstructed.id)
                        )
                    )
                ).scalar_one_or_none() is None
                subscription = WebhookSubscription(
                    agency_id=tenant_a.agency_id,
                    url="https://synthetic.example.test/receiver",
                    signing_secret="synthetic-browser-fixture-only",
                    events=[WebhookEvent.evv_transmission_acknowledged.value],
                    status=SubscriptionStatus.active,
                )
                session.add(subscription)
                await session.flush()
                delivery = WebhookDelivery(
                    agency_id=tenant_a.agency_id,
                    subscription_id=subscription.id,
                    event=WebhookEvent.evv_transmission_acknowledged,
                    payload={"evv_record_id": str(edited_id)},
                    status=DeliveryStatus.abandoned,
                    attempts=6,
                    last_attempt_at=datetime.now(UTC),
                    last_response_status=503,
                    last_error="synthetic-private-error-marker",
                )
                session.add(delivery)
                await session.flush()
                subscription_id, delivery_id = subscription.id, delivery.id
            env["WEBHOOK_SUBSCRIPTION"] = str(subscription_id)
            env["WEBHOOK_DELIVERY"] = str(delivery_id)
            env["WEBHOOK_AUDITOR_SESSION"] = tenant_a.token(Role.auditor)
            webhook_browser = await asyncio.create_subprocess_exec(
                "node", "scripts/check-webhook-recovery-browser.mjs", cwd=WEB, env=env
            )
            processes.append(webhook_browser)
            assert await asyncio.wait_for(webhook_browser.wait(), timeout=120) == 0
            async with tenant_session(tenant_a.agency_id) as session:
                delivery = await session.get(WebhookDelivery, delivery_id)
                assert delivery is not None
                assert delivery.status == DeliveryStatus.pending
                assert delivery.attempts == 0
                assert delivery.payload == {"evv_record_id": str(edited_id)}
        except Exception:
            # Disposable synthetic data only. Include server diagnostics on failed CI runs.
            print((tmp_path / "api.log").read_text()[-8000:])
            print((tmp_path / "web.log").read_text()[-8000:])
            raise
        finally:
            if monitor_task is not None:
                monitor_task.cancel()
                await asyncio.gather(monitor_task, return_exceptions=True)
            for process in reversed(processes):
                if process.returncode is None:
                    process.terminate()
                    try:
                        await asyncio.wait_for(process.wait(), timeout=5)
                    except TimeoutError:
                        process.kill()
                        await process.wait()
