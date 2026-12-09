"""Shared read-only eligibility assessment for the API and workforce worker."""

from sqlalchemy.ext.asyncio import AsyncSession

from careos.core.errors import ComplianceGateError
from careos.modules.credentialing.models import Caregiver
from careos.modules.scheduling import service
from careos.modules.scheduling.models import ScheduledVisit


async def assignment_failure(
    session: AsyncSession, *, visit: ScheduledVisit, caregiver: Caregiver | None
) -> str | None:
    if caregiver is None:
        return "Assigned caregiver record is missing"
    try:
        await service.assert_assignable(session, caregiver=caregiver, visit=visit)
    except ComplianceGateError as exc:
        return str(exc)
    overlap = await service.find_overlapping_visit(
        session, caregiver_id=caregiver.id, visit=visit
    )
    if overlap is not None:
        return "Caregiver is assigned to an overlapping visit"
    return None
