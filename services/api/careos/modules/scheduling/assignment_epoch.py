"""Assignment generation derived from immutable, tenant-scoped replacement events."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.selectable import ScalarSelect

from careos.core.audit import AuditAction
from careos.core.errors import PermissionDeniedError
from careos.core.security import Principal
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling.models import ScheduledVisit


def assignment_epoch_expression() -> ScalarSelect[int]:
    """Count actual caregiver changes, excluding initial assignment and acknowledgment."""
    before = AuditLog.before_state["caregiver_id"].as_string()
    after = AuditLog.after_state["caregiver_id"].as_string()
    return (
        select(func.count(AuditLog.id))
        .where(
            AuditLog.agency_id == ScheduledVisit.agency_id,
            AuditLog.entity_type == "scheduled_visit",
            AuditLog.entity_id == ScheduledVisit.id,
            AuditLog.action == AuditAction.visit_assigned.value,
            before.is_not(None),
            after.is_not(None),
            before != after,
        )
        .correlate(ScheduledVisit)
        .scalar_subquery()
    )


async def current_epoch(session: AsyncSession, visit: ScheduledVisit) -> int:
    """The caller must hold the visit row lock when using this for a mutation."""
    result = await session.execute(
        select(assignment_epoch_expression())
        .select_from(ScheduledVisit)
        .where(
            ScheduledVisit.id == visit.id,
            ScheduledVisit.agency_id == visit.agency_id,
        )
    )
    return int(result.scalar_one())


async def require_current_epoch(
    session: AsyncSession,
    *,
    visit: ScheduledVisit,
    principal: Principal,
    captured_epoch: int | None,
) -> None:
    """Legacy unversioned requests remain compatible only before any known replacement."""
    if principal.role is not Role.caregiver:
        return
    epoch = await current_epoch(session, visit)
    if captured_epoch != epoch and not (captured_epoch is None and epoch == 0):
        raise PermissionDeniedError("Assignment changed; preserve evidence for office review")
