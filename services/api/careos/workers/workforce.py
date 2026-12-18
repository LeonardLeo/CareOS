"""Periodic, tenant-scoped workforce warnings. Never change visits or EVV records."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert

from careos.config import get_settings
from careos.core.audit import AuditAction, record_audit
from careos.db.session import tenant_session
from careos.modules.credentialing.models import Caregiver
from careos.modules.scheduling.models import ComplianceException, ScheduledVisit, VisitStatus
from careos.modules.scheduling.risk import assignment_failure

RISK_RULE = "workforce.assignment_ineligible"
CONFIRM_RULE = "workforce.confirmation_due"
RULES = (RISK_RULE, CONFIRM_RULE)
HORIZON = timedelta(days=14)
LATE_LOOKBACK = timedelta(days=1)
MAX_SCAN = 5000


@dataclass(slots=True)
class WorkforceRun:
    examined: int = 0
    raised: int = 0
    refreshed: int = 0
    resolved: int = 0


async def monitor_agency(agency_id: uuid.UUID, *, now: datetime | None = None) -> WorkforceRun:
    """Inspect upcoming work and previously raised alerts, scoped by RLS.

    A confirmation reminder is due inside the configured lead time, or for assigned
    visits whose start passed within the last day. This is an operational warning,
    not a regulatory finding. Past unresolved alerts are retained
    for human review; crossing a time boundary must not imply that care was delivered.
    """
    now = now or datetime.now(UTC)
    lead = timedelta(hours=get_settings().worker_confirmation_lead_hours)
    run = WorkforceRun()
    async with tenant_session(agency_id) as session:
        rows = (
            await session.execute(
                select(ScheduledVisit, Caregiver)
                .outerjoin(Caregiver, Caregiver.id == ScheduledVisit.caregiver_id)
                .where(
                    ScheduledVisit.agency_id == agency_id,
                    or_(
                        and_(
                            ScheduledVisit.status.in_(
                                (VisitStatus.assigned, VisitStatus.confirmed)
                            ),
                            ScheduledVisit.scheduled_start >= now,
                            ScheduledVisit.scheduled_start < now + HORIZON,
                        ),
                        and_(
                            ScheduledVisit.status == VisitStatus.assigned,
                            ScheduledVisit.scheduled_start < now,
                            ScheduledVisit.scheduled_start >= now - LATE_LOOKBACK,
                        ),
                    ),
                )
                .order_by(ScheduledVisit.scheduled_start, ScheduledVisit.id)
                .limit(MAX_SCAN + 1)
            )
        ).all()
        if len(rows) > MAX_SCAN:
            raise RuntimeError("Workforce scan exceeds safety limit; no alerts changed")

        open_alerts = (
            (
                await session.execute(
                    select(ComplianceException)
                    .where(
                        ComplianceException.agency_id == agency_id,
                        ComplianceException.entity_type == "visit",
                        ComplianceException.rule_key.in_(RULES),
                        ComplianceException.resolved_at.is_(None),
                    )
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        open_by_key = {(alert.rule_key, alert.entity_id): alert for alert in open_alerts}
        seen: set[tuple[str, uuid.UUID]] = set()
        checked: set[tuple[str, uuid.UUID]] = set()

        for visit, caregiver in rows:
            run.examined += 1
            findings = []
            if visit.scheduled_start >= now:
                checked.add((RISK_RULE, visit.id))
                reason = await assignment_failure(session, visit=visit, caregiver=caregiver)
                if reason:
                    findings.append((RISK_RULE, "critical", reason))
            checked.add((CONFIRM_RULE, visit.id))
            if visit.status is VisitStatus.assigned and visit.scheduled_start <= now + lead:
                message = (
                    "Scheduled start passed without caregiver confirmation"
                    if visit.scheduled_start < now
                    else "Upcoming visit awaits caregiver confirmation"
                )
                findings.append((CONFIRM_RULE, "warning", message))
            for rule, severity, message in findings:
                key = (rule, visit.id)
                seen.add(key)
                details = {
                    "source": "workforce_monitor",
                    "caregiver_id": str(visit.caregiver_id) if visit.caregiver_id else None,
                    "scheduled_start": visit.scheduled_start.isoformat(),
                    "remediation": "Review the current assignment and contact the care team.",
                }
                existing = open_by_key.get(key)
                if existing is not None:
                    existing.message = message
                    existing.details = details
                    existing.severity = severity
                    run.refreshed += 1
                    continue
                stmt = (
                    insert(ComplianceException)
                    .values(
                        agency_id=agency_id,
                        rule_key=rule,
                        severity=severity,
                        entity_type="visit",
                        entity_id=visit.id,
                        message=message,
                        details=details,
                    )
                    .on_conflict_do_nothing(
                        index_elements=["agency_id", "rule_key", "entity_type", "entity_id"],
                        index_where=ComplianceException.resolved_at.is_(None),
                    )
                    .returning(ComplianceException.id)
                )
                alert_id = (await session.execute(stmt)).scalar_one_or_none()
                if alert_id is not None:
                    await record_audit(
                        session,
                        principal=None,
                        agency_id=agency_id,
                        action=AuditAction.workforce_alert_raised,
                        entity_type="compliance_exception",
                        entity_id=alert_id,
                        after_state={
                            "source": "workforce_monitor",
                            "rule_key": rule,
                            "visit_id": str(visit.id),
                        },
                    )
                    run.raised += 1

        for key, alert in open_by_key.items():
            if key in seen:
                continue
            # Only clear an alert if its condition was actually checked, or the visit
            # was cancelled. Past missed/unconfirmed work stays visible for review.
            current_visit = await session.get(
                ScheduledVisit, alert.entity_id, populate_existing=True
            )
            cleared = key in checked or (
                current_visit is not None and current_visit.status is VisitStatus.cancelled
            )
            if (
                current_visit is not None
                and alert.rule_key == CONFIRM_RULE
                and current_visit.status
                in (VisitStatus.confirmed, VisitStatus.in_progress, VisitStatus.completed)
            ):
                cleared = True
            if cleared:
                alert.resolved_at = now
                alert.details = {
                    **alert.details,
                    "resolution_note": "Condition no longer present in workforce review",
                    "resolution_source": "workforce_monitor",
                }
                await record_audit(
                    session,
                    principal=None,
                    agency_id=agency_id,
                    action=AuditAction.workforce_alert_resolved,
                    entity_type="compliance_exception",
                    entity_id=alert.id,
                    after_state={
                        "source": "workforce_monitor",
                        "rule_key": alert.rule_key,
                        "visit_id": str(alert.entity_id),
                    },
                )
                run.resolved += 1
        await session.flush()
    return run
