"""Operational integration warnings, separate from clinical compliance findings."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from careos.core.audit import AuditAction, record_audit
from careos.modules.scheduling.models import ComplianceException

DELIVERY_RULE = "webhook.delivery_exhausted"
SUBSCRIPTION_RULE = "webhook.subscription_disabled"
RULES = frozenset({DELIVERY_RULE, SUBSCRIPTION_RULE})


def _query(agency_id: uuid.UUID, rule: str, entity_type: str, entity_id: uuid.UUID):
    return (
        select(ComplianceException)
        .where(
            ComplianceException.agency_id == agency_id,
            ComplianceException.rule_key == rule,
            ComplianceException.entity_type == entity_type,
            ComplianceException.entity_id == entity_id,
            ComplianceException.resolved_at.is_(None),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def raise_alert(
    session: AsyncSession,
    *,
    agency_id: uuid.UUID,
    rule: str,
    entity_id: uuid.UUID,
    subscription_id: uuid.UUID,
    failures: int,
) -> None:
    """One open warning per failed entity. Call within the delivery transaction."""
    if rule not in RULES:
        raise ValueError("Unknown webhook alert rule")
    delivery = rule == DELIVERY_RULE
    entity_type = "webhook_delivery" if delivery else "webhook_subscription"
    message = (
        "Notification retries exhausted. Review the receiver and delivery history."
        if delivery
        else "Notification subscription disabled after repeated failures. Owner review required."
    )
    details = {
        "source": "webhook_worker",
        "subscription_id": str(subscription_id),
        "failure_count": failures,
    }
    existing = (
        await session.execute(_query(agency_id, rule, entity_type, entity_id))
    ).scalar_one_or_none()
    if existing is not None:
        existing.details = details
        return
    statement = (
        insert(ComplianceException)
        .values(
            agency_id=agency_id,
            rule_key=rule,
            severity="warning",
            entity_type=entity_type,
            entity_id=entity_id,
            message=message,
            details=details,
        )
        .on_conflict_do_nothing(
            index_elements=["agency_id", "rule_key", "entity_type", "entity_id"],
            index_where=ComplianceException.resolved_at.is_(None),
        )
        .returning(ComplianceException.id)
    )
    alert_id = (await session.execute(statement)).scalar_one_or_none()
    if alert_id is not None:
        await record_audit(
            session,
            principal=None,
            agency_id=agency_id,
            action=AuditAction.webhook_alert_raised,
            entity_type="compliance_exception",
            entity_id=alert_id,
            after_state={"rule_key": rule, "entity_id": str(entity_id), **details},
        )


async def resolve_after_delivery(
    session: AsyncSession,
    *,
    agency_id: uuid.UUID,
    delivery_id: uuid.UUID,
    subscription_id: uuid.UUID,
    status_code: int,
) -> None:
    """Only an actual successful receiver response closes the worker warnings."""
    if not 200 <= status_code < 300:
        raise ValueError("A successful receiver response is required")
    pairs = (
        (DELIVERY_RULE, "webhook_delivery", delivery_id),
        (SUBSCRIPTION_RULE, "webhook_subscription", subscription_id),
    )
    for rule, entity_type, entity_id in pairs:
        alert = (
            await session.execute(_query(agency_id, rule, entity_type, entity_id))
        ).scalar_one_or_none()
        if alert is None:
            continue
        alert.resolved_at = datetime.now(UTC)
        resolution: dict[str, Any] = {
            "resolution_source": "webhook_worker",
            "successful_delivery_id": str(delivery_id),
            "receiver_http_status": status_code,
            "resolution_note": "Receiver acknowledged a delivery; application processing unknown.",
        }
        alert.details = {**alert.details, **resolution}
        await record_audit(
            session,
            principal=None,
            agency_id=agency_id,
            action=AuditAction.webhook_alert_resolved,
            entity_type="compliance_exception",
            entity_id=alert.id,
            after_state={"rule_key": rule, **resolution},
        )
