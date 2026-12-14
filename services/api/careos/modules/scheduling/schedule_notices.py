"""Durable, minimum-detail notices for lost future assignments.

The append-only audit store is sufficient for this bounded first increment.
Acknowledgment means the caregiver read the historical change notice, not
that a new assignment, care delivery or EVV record was accepted.
"""

import uuid
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from careos.core.audit import AuditAction, record_audit
from careos.core.errors import NotFoundError, PermissionDeniedError
from careos.core.security import Principal
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.credentialing.models import Caregiver

ISSUED = AuditAction.caregiver_schedule_change_issued
ACKNOWLEDGED = AuditAction.caregiver_schedule_change_acknowledged
ENTITY = "caregiver_schedule_change"
ACK_ENTITY = "caregiver_schedule_change_receipt"
PAGE_SIZE = 50


async def issue(
    session: AsyncSession,
    *,
    principal: Principal,
    caregiver_id: uuid.UUID,
    visit_id: uuid.UUID,
    start: datetime,
    end: datetime,
    kind: Literal["assignment_replaced", "assignment_released"],
) -> None:
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=ISSUED,
        entity_type=ENTITY,
        entity_id=caregiver_id,
        after_state={
            "visit_id": str(visit_id),
            "kind": kind,
            "scheduled_start": start.isoformat(),
            "scheduled_end": end.isoformat(),
        },
    )


def _recipient(principal: Principal) -> uuid.UUID:
    if principal.role is not Role.caregiver or principal.caregiver_id is None:
        raise PermissionDeniedError("Caregiver account required")
    return principal.caregiver_id


async def list_unread(session: AsyncSession, principal: Principal) -> dict[str, Any]:
    recipient = _recipient(principal)
    ack = aliased(AuditLog)
    acknowledged = (
        select(ack.id)
        .where(
            ack.agency_id == principal.agency_id,
            ack.entity_type == ACK_ENTITY,
            ack.entity_id == AuditLog.id,
            ack.action == ACKNOWLEDGED.value,
        )
        .exists()
    )
    rows = list(
        (
            await session.execute(
                select(AuditLog)
                .where(
                    AuditLog.agency_id == principal.agency_id,
                    AuditLog.entity_type == ENTITY,
                    AuditLog.entity_id == recipient,
                    AuditLog.action == ISSUED.value,
                    ~acknowledged,
                )
                .order_by(AuditLog.occurred_at, AuditLog.id)
                .limit(PAGE_SIZE + 1)
            )
        ).scalars()
    )
    return {
        "items": [
            {
                "notice_id": str(row.id),
                "kind": (row.after_state or {})["kind"],
                "scheduled_start": (row.after_state or {})["scheduled_start"],
                "scheduled_end": (row.after_state or {})["scheduled_end"],
                "issued_at": row.occurred_at,
            }
            for row in rows[:PAGE_SIZE]
        ],
        "more": len(rows) > PAGE_SIZE,
    }


async def acknowledge(
    session: AsyncSession, principal: Principal, notice_id: uuid.UUID
) -> dict[str, Any]:
    recipient = _recipient(principal)
    # Serialize concurrent acknowledgments on the recipient, not the immutable audit row.
    caregiver = (
        await session.execute(
            select(Caregiver.id)
            .where(Caregiver.agency_id == principal.agency_id, Caregiver.id == recipient)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if caregiver is None:
        raise NotFoundError("Caregiver account not found")
    notice = (
        await session.execute(
            select(AuditLog.id).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == ENTITY,
                AuditLog.entity_id == recipient,
                AuditLog.action == ISSUED.value,
                AuditLog.id == notice_id,
            )
        )
    ).scalar_one_or_none()
    if notice is None:
        raise NotFoundError("Schedule change notice not found")
    receipt = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == ACK_ENTITY,
                AuditLog.entity_id == notice_id,
                AuditLog.action == ACKNOWLEDGED.value,
            )
        )
    ).scalar_one_or_none()
    if receipt is None:
        receipt = await record_audit(
            session,
            principal=principal,
            agency_id=principal.agency_id,
            action=ACKNOWLEDGED,
            entity_type=ACK_ENTITY,
            entity_id=notice_id,
            after_state={"caregiver_id": str(recipient)},
        )
    return {
        "notice_id": str(notice_id),
        "receipt_id": str(receipt.id),
        "acknowledged_at": receipt.occurred_at,
    }
