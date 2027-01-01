"""Compliance-exception queue.

The rules engine already writes to `compliance_exception`, and the EVV worker escalates
exhausted transmissions there, but nothing could read the queue back. That made the table a
write-only sink — findings were recorded and then invisible, which is worse than not
recording them, because it looks like coverage.

`09_UX_Design_and_User_Flows.md` principle 3 puts exception queues in front of schedulers as
their default view, so this is the read side of that.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.core.audit import AuditAction, record_audit
from careos.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from careos.core.security import Principal
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling import offline_recovery, recovery_integrity
from careos.modules.scheduling.models import ComplianceException, ScheduledVisit
from careos.modules.webhooks import alerts as webhook_alerts

#: Severity order for the queue. Critical first — these block billing or mean a caregiver
#: cannot legally work — then warning, then info.
_SEVERITY_RANK = {"critical": 0, "warning": 1, "info": 2}


@dataclass(slots=True)
class ExceptionSummary:
    total_open: int
    by_severity: dict[str, int]


async def list_exceptions(
    session: AsyncSession,
    *,
    include_resolved: bool = False,
    severity: str | None = None,
    limit: int = 200,
) -> list[ComplianceException]:
    """Open exceptions, most severe first, then oldest first within a severity.

    Oldest-first within a band on purpose: an exception that has sat unresolved for a week
    is a worse problem than one raised an hour ago, and a newest-first queue buries it.
    """
    query = select(ComplianceException)
    if not include_resolved:
        query = query.where(ComplianceException.resolved_at.is_(None))
    if severity:
        query = query.where(ComplianceException.severity == severity)

    severity_rank = case(_SEVERITY_RANK, value=ComplianceException.severity, else_=9)
    query = query.order_by(severity_rank, ComplianceException.created_at, ComplianceException.id)
    return list((await session.execute(query.limit(limit))).scalars().all())


async def summarize(session: AsyncSession) -> ExceptionSummary:
    rows = (
        await session.execute(
            select(ComplianceException.severity, func.count())
            .where(ComplianceException.resolved_at.is_(None))
            .group_by(ComplianceException.severity)
        )
    ).all()
    by_severity = {row[0]: row[1] for row in rows}
    return ExceptionSummary(total_open=sum(by_severity.values()), by_severity=by_severity)


async def resolve_exception(
    session: AsyncSession,
    *,
    principal: Principal,
    exception_id: uuid.UUID,
    note: str | None = None,
    recovery_disposition: str | None = None,
) -> ComplianceException:
    """Mark an exception resolved.

    Resolution is an audited act by a named person, not a silent dismissal: someone is
    asserting the underlying problem is dealt with, and an auditor may later ask who.
    """
    exception = (
        await session.execute(
            select(ComplianceException)
            .where(ComplianceException.id == exception_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if exception is None or exception.agency_id != principal.agency_id:
        raise NotFoundError("Compliance exception not found")
    if exception.resolved_at is not None:
        raise ConflictError("This exception is already resolved")
    if exception.rule_key == "evv.correction_review_required":
        raise ConflictError("Use the independent correction review workflow")
    if exception.rule_key in webhook_alerts.RULES:
        if principal.role is not Role.owner_admin:
            raise PermissionDeniedError("Only an owner/admin may close an integration warning")
        if not (note or "").strip():
            raise ConflictError("Document the external follow-up before closing this warning")

    if (
        exception.rule_key
        in {
            "evv.offline_assignment_dispute",
            "evv.offline_recovery_required",
        }
        and not (note or "").strip()
    ):
        raise ConflictError("Document the review outcome before closing disputed evidence")

    if exception.rule_key == "evv.offline_recovery_required":
        if exception.details.get("association_pending_id"):
            raise ConflictError("Complete the pending association review before closure")
        safety = await offline_recovery.association_safety_status(session, principal, exception)
        if safety == "pending":
            raise ConflictError("Resolve the association safety hold before closure")
        if safety == "withdrawn" and recovery_disposition == "referred_for_correction":
            raise ConflictError("Withdrawn association cannot be referred for correction")
        if recovery_disposition not in {
            "external_followup",
            "evidence_unavailable",
            "duplicate_report",
            "referred_for_correction",
        }:
            raise ConflictError("Select a recovery disposition before closing the report")
        if recovery_disposition == "referred_for_correction" and (
            await recovery_integrity.referral_blocked(session, principal, exception)
        ):
            raise ConflictError("Unresolved artifact integrity concerns block referral")
        exception.details = {**exception.details, "recovery_disposition": recovery_disposition}
    elif recovery_disposition is not None:
        raise ConflictError("Recovery disposition is only valid for a recovery report")

    # Source row first, then visit; reconciliation only locks the visit.
    if exception.rule_key in {"evv.offline_assignment_dispute", "evv.offline_recovery_required"}:
        recovery = exception.rule_key == "evv.offline_recovery_required"
        action = (
            AuditAction.evv_recovery_reported if recovery else AuditAction.evv_offline_submitted
        )
        original = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.agency_id == principal.agency_id,
                    AuditLog.entity_type == exception.entity_type,
                    AuditLog.entity_id == exception.entity_id,
                    AuditLog.action == action.value,
                )
            )
        ).scalar_one_or_none()
        if original is None:
            raise ConflictError("Original evidence report is unavailable")
        state = original.after_state or {}
        visit_ref = (
            await offline_recovery.historical_visit(session, principal, exception, original)
            if recovery
            else state.get("visit_id")
        )
        if visit_ref:
            linked = (
                await session.execute(
                    select(ScheduledVisit.id)
                    .where(
                        ScheduledVisit.id == uuid.UUID(visit_ref),
                        ScheduledVisit.agency_id == principal.agency_id,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if linked is None:
                raise ConflictError("Linked visit is unavailable")

    exception.resolved_at = datetime.now(UTC)
    exception.resolved_by_user_id = principal.user_id
    if note:
        exception.details = {**(exception.details or {}), "resolution_note": note}
    await session.flush()

    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.compliance_exception_resolved,
        entity_type="compliance_exception",
        entity_id=exception.id,
        after_state={
            "rule_key": exception.rule_key,
            "note": note,
            "recovery_disposition": recovery_disposition,
        },
    )
    return exception
