"""Durable, minimum-detail notices for lost future assignments.

The append-only audit store is sufficient for this bounded first increment.
Acknowledgment means the caregiver read the historical change notice, not
that a new assignment, care delivery or EVV record was accepted.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from careos.core.audit import AuditAction, record_audit
from careos.core.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from careos.core.idempotency import hash_request
from careos.core.security import Principal
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.credentialing.models import Caregiver
from careos.modules.scheduling.models import ScheduledVisit
from careos.modules.webhooks import service as webhooks
from careos.modules.webhooks.models import WebhookEvent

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
    source_audit_id: uuid.UUID,
) -> None:
    notice = await record_audit(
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
            "source_audit_id": str(source_audit_id),
        },
    )
    # Opt-in gateway only. No client details, appointment time, phone,
    # email, free text or destination credentials leave this transaction.
    await webhooks.enqueue(
        session,
        agency_id=principal.agency_id,
        event=WebhookEvent.caregiver_schedule_changed,
        payload={
            "notice_id": str(notice.id),
            "caregiver_id": str(caregiver_id),
            "status": "review_required",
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
                    AuditLog.after_state["historical_only"].as_boolean().is_not(True),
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
                AuditLog.after_state["historical_only"].as_boolean().is_not(True),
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


async def history(
    session: AsyncSession,
    principal: Principal,
    caregiver_id: uuid.UUID,
    *,
    unread_only: bool,
    before_at: datetime | None,
    before_id: uuid.UUID | None,
) -> dict[str, Any]:
    if principal.role not in {
        Role.owner_admin,
        Role.scheduler,
        Role.clinical_supervisor,
        Role.auditor,
    }:
        raise PermissionDeniedError("Schedule change history not permitted")
    if (before_at is None) != (before_id is None):
        raise ValidationError("Both cursor fields are required")
    if before_at is not None and before_at.utcoffset() is None:
        raise ValidationError("Cursor timestamp must include an offset")
    caregiver = await session.get(Caregiver, caregiver_id)
    if caregiver is None or caregiver.agency_id != principal.agency_id:
        raise NotFoundError("Caregiver not found")
    ack = aliased(AuditLog)
    query = (
        select(AuditLog, ack)
        .outerjoin(
            ack,
            and_(
                ack.agency_id == AuditLog.agency_id,
                ack.entity_type == ACK_ENTITY,
                ack.entity_id == AuditLog.id,
                ack.action == ACKNOWLEDGED.value,
            ),
        )
        .where(
            AuditLog.agency_id == principal.agency_id,
            AuditLog.entity_type == ENTITY,
            AuditLog.entity_id == caregiver_id,
            AuditLog.action == ISSUED.value,
        )
    )
    if unread_only:
        query = query.where(
            ack.id.is_(None), AuditLog.after_state["historical_only"].as_boolean().is_not(True)
        )
    if before_at is not None and before_id is not None:
        query = query.where(
            or_(
                AuditLog.occurred_at < before_at,
                and_(AuditLog.occurred_at == before_at, AuditLog.id < before_id),
            )
        )
    rows = (
        await session.execute(
            query.order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc()).limit(PAGE_SIZE + 1)
        )
    ).all()
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.caregiver_schedule_change_history_viewed,
        entity_type="caregiver",
        entity_id=caregiver_id,
        after_state={"unread_only": unread_only, "returned_count": min(len(rows), PAGE_SIZE)},
    )
    return {
        "items": [
            {
                "notice_id": str(row.id),
                "kind": (row.after_state or {})["kind"],
                "visit_id": (row.after_state or {})["visit_id"],
                "scheduled_start": (row.after_state or {})["scheduled_start"],
                "scheduled_end": (row.after_state or {})["scheduled_end"],
                "issued_at": row.occurred_at,
                "historical_only": (row.after_state or {}).get("historical_only", False),
                "original_change_at": (row.after_state or {}).get("original_change_at"),
                "source_audit_id": (row.after_state or {}).get("source_audit_id"),
                "time_basis": (row.after_state or {}).get("time_basis"),
                "receipt_id": str(receipt.id) if receipt else None,
                "acknowledged_at": receipt.occurred_at if receipt else None,
            }
            for row, receipt in rows[:PAGE_SIZE]
        ],
        "more": len(rows) > PAGE_SIZE,
    }


async def backfill(
    session: AsyncSession,
    principal: Principal,
    caregiver_id: uuid.UUID,
    *,
    start: datetime,
    end: datetime,
    expected_token: str | None = None,
) -> dict[str, Any]:
    """Review a bounded historical interval; reconstruct records, never send old alerts."""
    if principal.role is not Role.owner_admin:
        raise PermissionDeniedError("Only an owner may reconstruct notice history")
    if start.utcoffset() is None or end.utcoffset() is None:
        raise ValidationError("Use offset-bearing timestamps")
    if not start < end <= datetime.now(UTC) or end - start > timedelta(days=31):
        raise ValidationError("Choose a completed interval of at most 31 days")
    caregiver = await session.get(
        Caregiver, caregiver_id, with_for_update=expected_token is not None
    )
    if caregiver is None or caregiver.agency_id != principal.agency_id:
        raise NotFoundError("Caregiver not found")
    source = AuditLog
    rows = (
        await session.execute(
            select(source, ScheduledVisit)
            .outerjoin(
                ScheduledVisit,
                and_(
                    ScheduledVisit.id == source.entity_id,
                    ScheduledVisit.agency_id == source.agency_id,
                ),
            )
            .where(
                source.agency_id == principal.agency_id,
                source.entity_type == "scheduled_visit",
                source.before_state["caregiver_id"].as_string() == str(caregiver_id),
                source.before_state["status"].as_string().in_(["assigned", "confirmed"]),
                source.occurred_at >= start,
                source.occurred_at < end,
                or_(
                    and_(
                        source.action == AuditAction.visit_assigned.value,
                        source.after_state["caregiver_id"].as_string().is_not(None),
                        source.after_state["caregiver_id"].as_string() != str(caregiver_id),
                    ),
                    and_(
                        source.action == AuditAction.visit_cancelled.value,
                        source.after_state["replacement_visit_id"].as_string().is_not(None),
                        source.after_state["caregiver_id"].as_string().is_(None),
                    ),
                ),
            )
            .order_by(source.occurred_at, source.id)
            .limit(501)
        )
    ).all()
    if len(rows) > 500:
        raise ValidationError("More than 500 source changes; choose a shorter interval")
    source_ids = [str(row.id) for row, _ in rows]
    visit_ids = [str(row.entity_id) for row, _ in rows]
    existing = (
        (
            await session.execute(
                select(AuditLog)
                .where(
                    AuditLog.agency_id == principal.agency_id,
                    AuditLog.entity_type == ENTITY,
                    AuditLog.entity_id == caregiver_id,
                    AuditLog.action == ISSUED.value,
                    or_(
                        and_(
                            AuditLog.occurred_at >= start,
                            AuditLog.occurred_at < end,
                            AuditLog.after_state["source_audit_id"].as_string().is_(None),
                            AuditLog.after_state["visit_id"].as_string().in_(visit_ids),
                        ),
                        AuditLog.after_state["source_audit_id"].as_string().in_(source_ids),
                    ),
                )
                .limit(1001)
            )
        )
        .scalars()
        .all()
    )
    if len(existing) > 1000:
        raise ValidationError("More than 1000 matching notices; choose a shorter interval")
    linked = {(row.after_state or {}).get("source_audit_id") for row in existing}
    # Older live notices had no source ID but were issued in the same transaction.
    legacy = {
        (
            (row.after_state or {}).get("visit_id"),
            (row.after_state or {}).get("kind"),
            row.occurred_at,
        )
        for row in existing
        if not (row.after_state or {}).get("source_audit_id")
    }
    candidates: list[dict[str, Any]] = []
    skipped: list[str] = []
    already_recorded: list[str] = []
    for row, visit in rows:
        kind = (
            "assignment_replaced"
            if row.action == AuditAction.visit_assigned.value
            else "assignment_released"
        )
        if str(row.id) in linked or (str(row.entity_id), kind, row.occurred_at) in legacy:
            already_recorded.append(str(row.id))
            continue
        before = row.before_state or {}
        # New events preserve the original time pair in append-only audit data.
        # Legacy moves retain the cancelled visit identity and its original times.
        # Do not silently fall back if a partial or malformed explicit snapshot exists.
        time_basis = "source_audit"
        try:
            if "scheduled_start" in before or "scheduled_end" in before:
                original_start = datetime.fromisoformat(before["scheduled_start"])
                original_end = datetime.fromisoformat(before["scheduled_end"])
            elif visit is not None:
                time_basis = "retained_visit"
                original_start, original_end = visit.scheduled_start, visit.scheduled_end
            else:
                raise ValueError("Missing original times")
            if (
                original_start.utcoffset() is None
                or original_end.utcoffset() is None
                or original_start <= row.occurred_at
                or original_end <= original_start
            ):
                raise ValueError("Invalid original times")
        except (KeyError, TypeError, ValueError):
            skipped.append(str(row.id))
            continue
        candidates.append(
            {
                "source_audit_id": str(row.id),
                "visit_id": str(row.entity_id),
                "kind": kind,
                "original_change_at": row.occurred_at.isoformat(),
                "scheduled_start": original_start.isoformat(),
                "scheduled_end": original_end.isoformat(),
                "time_basis": time_basis,
                "historical_only": True,
            }
        )
    token = hash_request(
        {
            "caregiver_id": str(caregiver_id),
            "start": start,
            "end": end,
            "items": candidates,
            "unverifiable_source_ids": skipped,
            "already_recorded_source_ids": already_recorded,
        }
    )
    if expected_token is not None:
        if expected_token != token:
            raise ConflictError("Historical reconstruction changed; review again")
        for item in candidates:
            await record_audit(
                session,
                principal=principal,
                agency_id=principal.agency_id,
                action=ISSUED,
                entity_type=ENTITY,
                entity_id=caregiver_id,
                after_state=item,
            )
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.caregiver_schedule_change_backfill_reviewed,
        entity_type="caregiver",
        entity_id=caregiver_id,
        after_state={
            "start": start.isoformat(),
            "end": end.isoformat(),
            "snapshot_token": token,
            "mode": "record" if expected_token is not None else "preview",
            "eligible": len(candidates),
            "unverifiable": len(skipped),
            "already_recorded": len(already_recorded),
        },
    )
    return {
        "items": candidates,
        "snapshot_token": token,
        "unverifiable": len(skipped),
        "created": len(candidates) if expected_token is not None else 0,
    }
