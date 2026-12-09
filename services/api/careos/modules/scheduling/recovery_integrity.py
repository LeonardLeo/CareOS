"""Independent external digest observations; no evidence bytes are collected or verified."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.core.audit import AuditAction, record_audit
from careos.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from careos.core.security import Principal
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling import offline_recovery
from careos.modules.scheduling.models import ComplianceException

MAX_EVENTS = 500
REVIEWERS = frozenset({Role.owner_admin, Role.clinical_supervisor})


def _entries(
    principal: Principal, case: ComplianceException, action: AuditAction
) -> Select[AuditLog]:
    return select(AuditLog).where(
        AuditLog.agency_id == principal.agency_id,
        AuditLog.entity_type == offline_recovery.ENTITY,
        AuditLog.entity_id == case.entity_id,
        AuditLog.action == action.value,
    )


async def _case(
    session: AsyncSession, principal: Principal, case_id: uuid.UUID, *, write: bool
) -> ComplianceException:
    case = (
        await session.execute(
            select(ComplianceException)
            .where(
                ComplianceException.id == case_id,
                ComplianceException.agency_id == principal.agency_id,
                ComplianceException.rule_key == offline_recovery.RULE,
            )
            .with_for_update(read=not write)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if case is None:
        raise NotFoundError("Recovery case not found")
    return case


def _observation(entry: AuditLog) -> dict[str, Any]:
    state = entry.after_state or {}
    return {
        "observation_id": str(entry.id),
        "sequence": state["sequence"],
        "observation": state["observation"],
        "recorded_by_user_id": str(entry.actor_user_id),
        "recorded_at": entry.occurred_at,
        "expected_sha256": state["expected_sha256"],
        "matches_reported_digest": state["matches_reported_digest"],
        "file_verified_by_server": False,
    }


async def _snapshot(
    session: AsyncSession, principal: Principal, case: ComplianceException
) -> dict[str, Any]:
    # Bounded review. Overflow is an explicit blocker, not silent truncation.
    events = list(
        (
            await session.execute(
                _entries(principal, case, AuditAction.evv_recovery_event_recorded)
                .where(
                    AuditLog.after_state["event"]["kind"].as_string().in_(
                        ["external_artifact_registered", "external_transfer_recorded"]
                    )
                )
                .order_by(AuditLog.after_state["sequence"].as_integer())
                .limit(MAX_EVENTS + 1)
            )
        ).scalars()
    )
    observations = list(
        (
            await session.execute(
                _entries(principal, case, AuditAction.evv_recovery_digest_observed)
                .order_by(AuditLog.after_state["sequence"].as_integer())
                .limit(MAX_EVENTS + 1)
            )
        ).scalars()
    )
    truncated = len(events) > MAX_EVENTS or len(observations) > MAX_EVENTS
    artifacts: dict[str, dict[str, Any]] = {}
    for entry in events[:MAX_EVENTS]:
        state = entry.after_state or {}
        event = state["event"]
        ref = event["artifact_reference"]
        if event["kind"] == "external_artifact_registered":
            if ref in artifacts:
                truncated = True
                continue
            artifacts[ref] = {
                "artifact_reference": ref,
                "registered_by_user_id": str(entry.actor_user_id),
                "reported_sha256": event["sha256"],
                "latest_observation": None,
                "observation_current": False,
                "mismatch_recorded": False,
                "file_verified_by_server": False,
            }
        artifact = artifacts.get(ref)
        if artifact is None:
            truncated = True
            continue
        artifact.update(
            custody_sequence=state["sequence"],
            latest_custodian_reference=event["custodian_reference"],
            latest_custody_actor_id=str(entry.actor_user_id),
        )
    for entry in observations[:MAX_EVENTS]:
        obs = _observation(entry)
        artifact = artifacts.get(obs["observation"]["artifact_reference"])
        if artifact is None:
            truncated = True
            continue
        artifact["latest_observation"] = obs
        artifact["observation_current"] = (
            obs["observation"]["custody_sequence"] == artifact["custody_sequence"]
        )
        # A later matching digest cannot erase a recorded discrepancy.
        if not obs["matches_reported_digest"]:
            artifact["mismatch_recorded"] = True
    items = [artifacts[ref] for ref in sorted(artifacts)]
    return {
        "artifacts": items,
        "truncated": truncated,
        "referral_blocked": truncated
        or any(
            item["mismatch_recorded"]
            or not item["observation_current"]
            or not item["latest_observation"]["matches_reported_digest"]
            for item in items
        ),
    }


async def referral_blocked(
    session: AsyncSession, principal: Principal, case: ComplianceException
) -> bool:
    return bool((await _snapshot(session, principal, case))["referral_blocked"])


async def read(
    session: AsyncSession, *, principal: Principal, case_id: uuid.UUID
) -> dict[str, Any]:
    if principal.role not in offline_recovery.WRITERS | {Role.auditor}:
        raise PermissionDeniedError("Recovery integrity review is not permitted")
    case = await _case(session, principal, case_id, write=False)
    result = await _snapshot(session, principal, case)
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_recovery_integrity_viewed,
        entity_type=offline_recovery.ENTITY,
        entity_id=case.entity_id,
    )
    return result


async def observe(
    session: AsyncSession, *, principal: Principal, case_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    if principal.role not in REVIEWERS:
        raise PermissionDeniedError("Independent digest observation is not permitted")
    case = await _case(session, principal, case_id, write=True)
    existing = (
        await session.execute(
            _entries(principal, case, AuditAction.evv_recovery_digest_observed).where(
                AuditLog.after_state["observation"]["observation_reference"].as_string()
                == payload["observation_reference"]
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if (
            existing.actor_user_id == principal.user_id
            and (existing.after_state or {}).get("observation") == payload
        ):
            return _observation(existing)
        raise ConflictError("Digest observation reference already used")
    if case.resolved_at is not None:
        raise ConflictError("Closed reports cannot receive new digest observations")
    view = await _snapshot(session, principal, case)
    if view["truncated"]:
        raise ConflictError("Integrity review exceeds supported history limit")
    artifact = next(
        (
            item
            for item in view["artifacts"]
            if item["artifact_reference"] == payload["artifact_reference"]
        ),
        None,
    )
    if artifact is None:
        raise NotFoundError("Registered external artifact not found")
    if payload["custody_sequence"] != artifact["custody_sequence"]:
        raise ConflictError("Custody changed; refresh independent digest observation")
    if str(principal.user_id) in {
        artifact["registered_by_user_id"],
        artifact["latest_custody_actor_id"],
    }:
        raise PermissionDeniedError("A different staff member must observe the artifact digest")
    sequence = int(case.details.get("digest_observation_count", 0)) + 1
    if sequence > MAX_EVENTS:
        raise ConflictError("Integrity observation limit reached")
    case.details = {**case.details, "digest_observation_count": sequence}
    entry = await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_recovery_digest_observed,
        entity_type=offline_recovery.ENTITY,
        entity_id=case.entity_id,
        after_state={
            "sequence": sequence,
            "observation": payload,
            "expected_sha256": artifact["reported_sha256"],
            "matches_reported_digest": payload["observed_sha256"] == artifact["reported_sha256"],
            "file_verified_by_server": False,
        },
    )
    return _observation(entry)


async def history(
    session: AsyncSession,
    *,
    principal: Principal,
    case_id: uuid.UUID,
    before_sequence: int | None,
    limit: int,
) -> dict[str, Any]:
    if principal.role not in offline_recovery.WRITERS | {Role.auditor}:
        raise PermissionDeniedError("Recovery integrity review is not permitted")
    case = await _case(session, principal, case_id, write=False)
    query = _entries(principal, case, AuditAction.evv_recovery_digest_observed)
    if before_sequence is not None:
        query = query.where(AuditLog.after_state["sequence"].as_integer() < before_sequence)
    entries = list(
        (
            await session.execute(
                query.order_by(AuditLog.after_state["sequence"].as_integer().desc()).limit(
                    limit + 1
                )
            )
        ).scalars()
    )
    items = [_observation(entry) for entry in entries[:limit]]
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_recovery_integrity_viewed,
        entity_type=offline_recovery.ENTITY,
        entity_id=case.entity_id,
        after_state={"history_page": True, "returned": len(items)},
    )
    return {
        "items": items,
        "next_before_sequence": items[-1]["sequence"] if len(entries) > limit else None,
    }
