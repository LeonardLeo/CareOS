"""Visit-wide evidence reconciliation, strictly review-only and append-only."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.core.audit import AuditAction, record_audit
from careos.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from careos.core.idempotency import hash_request
from careos.core.security import Principal
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling import (
    correction_review,
    offline_recovery,
    offline_review,
    recovery_integrity,
)
from careos.modules.scheduling.models import ComplianceException, ScheduledVisit

ENTITY = "evv_visit_reconciliation"
MAX_SOURCES = 100


def _records(principal: Principal, visit_id: uuid.UUID) -> Select[AuditLog]:
    return select(AuditLog).where(
        AuditLog.agency_id == principal.agency_id,
        AuditLog.entity_type == ENTITY,
        AuditLog.entity_id == visit_id,
        AuditLog.action == AuditAction.evv_reconciliation_recorded.value,
    )


async def _snapshot(
    session: AsyncSession, principal: Principal, visit_id: uuid.UUID
) -> dict[str, Any]:
    # All linked intake, source closure, correction creation/replacement and decision
    # paths serialize on this visit. Do not take source locks after the visit lock.
    baseline, fingerprint = await correction_review._baseline(session, principal, visit_id)
    visit = await session.get(ScheduledVisit, visit_id)
    assert visit is not None
    ref = str(visit_id)
    result = await session.execute(
        select(ComplianceException, AuditLog)
        .join(
            AuditLog,
            and_(
                AuditLog.agency_id == ComplianceException.agency_id,
                AuditLog.entity_id == ComplianceException.entity_id,
                AuditLog.entity_type == ComplianceException.entity_type,
            ),
        )
        .where(
            ComplianceException.agency_id == principal.agency_id,
            or_(
                and_(
                    ComplianceException.rule_key == offline_recovery.RULE,
                    AuditLog.action == AuditAction.evv_recovery_reported.value,
                    or_(
                        AuditLog.after_state["report"]["visit_id"].as_string() == ref,
                        ComplianceException.details["associated_visit_id"].as_string() == ref,
                        ComplianceException.details["association_candidate_visit_id"].as_string()
                        == ref,
                    ),
                ),
                and_(
                    ComplianceException.rule_key == offline_review.RULE,
                    AuditLog.action == AuditAction.evv_offline_submitted.value,
                    AuditLog.after_state["visit_id"].as_string() == ref,
                ),
            ),
        )
        .order_by(ComplianceException.id)
        .limit(MAX_SOURCES + 1)
    )
    rows = result.all()
    blockers: set[str] = set()
    if len(rows) > MAX_SOURCES:
        blockers.add("source_limit_exceeded")
    active_sources = 0
    sources: list[dict[str, Any]] = []
    eligible: list[str] = []
    pairs: set[tuple[datetime, datetime]] = set()
    # The snapshot token binds to immutable evidence IDs and current revision/decision.
    audit_refs: list[dict[str, Any]] = []
    for source, original in rows[:MAX_SOURCES]:
        recovery = source.rule_key == offline_recovery.RULE
        safety = (
            await offline_recovery.association_safety_status(session, principal, source)
            if recovery
            else None
        )
        if safety == "pending":
            blockers.add("association_safety_hold")
        elif safety == "withdrawn":
            # Preserve historical linkage in the view, but exclude it from candidate selection.
            sources.append(
                {
                    "source_case_id": str(source.id),
                    "source_kind": "recovery",
                    "closed": source.resolved_at is not None,
                    "disposition": source.details.get("recovery_disposition"),
                    "correction_case_id": source.details.get("correction_case_id"),
                    "correction_revision": None,
                    "review_status": None,
                    "proposed_clock_in": None,
                    "proposed_clock_out": None,
                    "baseline_current": None,
                    "requested_by_user_id": None,
                    "association_safety_status": safety,
                }
            )
            audit_refs.append(
                {"source_audit_id": str(original.id), "withdrawn": True}
            )
            continue
        active_sources += 1
        if recovery and source.details.get("association_pending_id"):
            blockers.add("pending_association")
        elif (
            recovery
            and safety != "pending"
            and await offline_recovery.effective_visit(session, principal, source, original) != ref
        ):
            blockers.add("inconsistent_revision")
        current_id = source.details.get("correction_case_id")
        disposition = source.details.get("recovery_disposition")
        closed = source.resolved_at is not None
        item: dict[str, Any] = {
            "source_case_id": str(source.id),
            "source_kind": "recovery" if recovery else "dispute",
            "closed": closed,
            "disposition": disposition,
            "correction_case_id": current_id,
            "correction_revision": None,
            "review_status": None,
            "proposed_clock_in": None,
            "proposed_clock_out": None,
            "baseline_current": None,
            "requested_by_user_id": None,
        }
        provenance: dict[str, Any] = {
            "source_audit_id": str(original.id),
            "closed_at": source.resolved_at.isoformat() if source.resolved_at else None,
        }
        if not closed:
            blockers.add("open_source")
        if recovery and closed and disposition is None:
            blockers.add("missing_recovery_disposition")
        if recovery and disposition == "referred_for_correction":
            if not current_id:
                blockers.add("missing_referred_proposal")
            if await recovery_integrity.referral_blocked(session, principal, source):
                blockers.add("recovery_integrity_blocked")
        if current_id:
            case = await session.get(ComplianceException, uuid.UUID(current_id))
            if (
                case is None
                or case.agency_id != principal.agency_id
                or case.rule_key != correction_review.RULE
                or case.entity_id != source.id
                or case.details.get("review_status") == "superseded"
            ):
                blockers.add("inconsistent_revision")
            else:
                requested = await correction_review._entry(
                    session,
                    principal,
                    correction_review._audit_id(case),
                    AuditAction.evv_correction_requested,
                )
                decided = await correction_review._entry(
                    session,
                    principal,
                    correction_review._audit_id(case),
                    AuditAction.evv_correction_decided,
                )
                state = requested.after_state if requested else None
                if (
                    requested is None
                    or requested.actor_user_id is None
                    or not state
                    or state["baseline"]["visit_id"] != ref
                ):
                    blockers.add("inconsistent_revision")
                else:
                    status = case.details["review_status"]
                    proposal = state["proposal"]
                    fresh = state["fingerprint"] == fingerprint
                    item.update(
                        correction_revision=case.details.get("revision", 1),
                        review_status=status,
                        proposed_clock_in=proposal["proposed_clock_in"],
                        proposed_clock_out=proposal["proposed_clock_out"],
                        baseline_current=fresh,
                        requested_by_user_id=str(requested.actor_user_id),
                    )
                    provenance["proposal_audit_id"] = str(requested.id)
                    provenance["decision_audit_id"] = str(decided.id) if decided else None
                    if status == "pending":
                        blockers.add("pending_proposal")
                    elif status not in {"rejected", "endorsed_for_external_review"} or (
                        decided is None
                        or (decided.after_state or {}).get("decision", {}).get("outcome") != status
                    ):
                        blockers.add("inconsistent_revision")
                    if status != "rejected":
                        pairs.add(
                            (
                                datetime.fromisoformat(proposal["proposed_clock_in"]),
                                datetime.fromisoformat(proposal["proposed_clock_out"]),
                            )
                        )
                    if status == "endorsed_for_external_review":
                        if not fresh:
                            blockers.add("stale_endorsement")
                        elif decided is not None:
                            eligible.append(current_id)
        if safety is not None:
            item["association_safety_status"] = safety
        sources.append(item)
        audit_refs.append(provenance)
    if not active_sources:
        blockers.add("no_linked_sources")
    # Rejected candidate links disappear from the source set, but their audit history
    # must prevent an older reconciliation snapshot from becoming current again.
    association_count = (
        await session.execute(
            select(func.count(AuditLog.id)).where(
                AuditLog.agency_id == principal.agency_id,
                AuditLog.entity_type == offline_recovery.ENTITY,
                AuditLog.action.in_(
                    [
                        AuditAction.evv_recovery_association_requested.value,
                        AuditAction.evv_recovery_association_decided.value,
                        AuditAction.evv_association_hold_requested.value,
                        AuditAction.evv_association_hold_decided.value,
                    ]
                ),
                AuditLog.after_state["visit_id"].as_string() == ref,
            )
        )
    ).scalar_one()
    token_data: dict[str, Any] = {
        "visit_id": ref,
        "baseline_fingerprint": fingerprint,
        "visit_updated_at": visit.updated_at.isoformat(),
        "sources": sources,
        "provenance": audit_refs,
        "blockers": sorted(blockers),
    }
    if association_count:
        token_data["association_event_count"] = association_count
    token = hash_request(token_data)
    return {
        "visit_id": ref,
        "baseline": baseline,
        "snapshot_token": token,
        "sources": sources,
        "distinct_candidate_times": len(pairs),
        "blockers": sorted(blockers),
        "eligible_case_ids": sorted(eligible) if not blockers else [],
        "applied": False,
    }


async def _latest(
    session: AsyncSession, principal: Principal, visit_id: uuid.UUID
) -> AuditLog | None:
    return (
        await session.execute(
            _records(principal, visit_id)
            .order_by(AuditLog.after_state["sequence"].as_integer().desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def read(
    session: AsyncSession, *, principal: Principal, visit_id: uuid.UUID
) -> dict[str, Any]:
    if principal.role not in correction_review.READERS:
        raise PermissionDeniedError("Visit reconciliation is not permitted")
    view = await _snapshot(session, principal, visit_id)
    latest = await _latest(session, principal, visit_id)
    state = latest.after_state or {} if latest else {}
    view["latest_decision"] = (
        {
            "decision_id": str(latest.id),
            "sequence": state["sequence"],
            "recorded_by_user_id": str(latest.actor_user_id),
            "recorded_at": latest.occurred_at,
            "decision": state["decision"],
            "current": state["decision"]["snapshot_token"] == view["snapshot_token"],
        }
        if latest
        else None
    )
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_reconciliation_viewed,
        entity_type=ENTITY,
        entity_id=visit_id,
    )
    return view


async def record(
    session: AsyncSession, *, principal: Principal, visit_id: uuid.UUID, payload: dict[str, Any]
) -> uuid.UUID:
    if principal.role not in correction_review.REVIEWERS:
        raise PermissionDeniedError("Visit reconciliation decision is not permitted")
    view = await _snapshot(session, principal, visit_id)
    previous = (
        await session.execute(
            _records(principal, visit_id).where(
                AuditLog.after_state["decision"]["request_reference"].as_string()
                == payload["request_reference"]
            )
        )
    ).scalar_one_or_none()
    if previous is not None:
        if (
            previous.actor_user_id == principal.user_id
            and (previous.after_state or {}).get("decision") == payload
        ):
            return previous.id
        raise ConflictError("Reconciliation request reference already used")
    if payload["snapshot_token"] != view["snapshot_token"]:
        raise ConflictError("Evidence or accepted record changed; refresh reconciliation")
    if view["blockers"]:
        raise ConflictError("Resolve all reconciliation blockers before recording a decision")
    if any(source["requested_by_user_id"] == str(principal.user_id) for source in view["sources"]):
        raise PermissionDeniedError("A different staff member must reconcile the visit")
    if (
        payload["outcome"] == "selected_for_external_review"
        and payload["selected_case_id"] not in view["eligible_case_ids"]
    ):
        raise ConflictError("Select an eligible current endorsed proposal")
    latest = await _latest(session, principal, visit_id)
    last = (latest.after_state or {}) if latest else {}
    # Never issue two decisions over the same evidence snapshot, even after later
    # snapshots. This is not authorization to execute, and history cannot be erased.
    already_decided = (
        await session.execute(
            _records(principal, visit_id)
            .where(
                AuditLog.after_state["decision"]["snapshot_token"].as_string()
                == view["snapshot_token"]
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if already_decided is not None:
        raise ConflictError("A decision already exists for this snapshot")
    entry = await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_reconciliation_recorded,
        entity_type=ENTITY,
        entity_id=visit_id,
        after_state={
            "sequence": int(last.get("sequence", 0)) + 1,
            "decision": payload,
            "snapshot": view,
            "applied": False,
        },
    )
    return entry.id


async def _require_visit(session: AsyncSession, principal: Principal, visit_id: uuid.UUID) -> None:
    if principal.role not in correction_review.READERS:
        raise PermissionDeniedError("Visit reconciliation history is not permitted")
    found = (
        await session.execute(
            select(ScheduledVisit.id).where(
                ScheduledVisit.id == visit_id, ScheduledVisit.agency_id == principal.agency_id
            )
        )
    ).scalar_one_or_none()
    if found is None:
        raise NotFoundError("Visit not found")


def _summary(entry: AuditLog) -> dict[str, Any]:
    state = entry.after_state or {}
    decision = state["decision"]
    return {
        "decision_id": str(entry.id),
        "sequence": state["sequence"],
        "recorded_by_user_id": str(entry.actor_user_id),
        "recorded_at": entry.occurred_at,
        "outcome": decision["outcome"],
        "selected_case_id": decision["selected_case_id"],
    }


async def history(
    session: AsyncSession,
    *,
    principal: Principal,
    visit_id: uuid.UUID,
    before_sequence: int | None,
    limit: int,
) -> dict[str, Any]:
    """Immutable sequence cursor; new records cannot shift an older page."""
    await _require_visit(session, principal, visit_id)
    query = _records(principal, visit_id)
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
    items = [_summary(entry) for entry in entries[:limit]]
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_reconciliation_history_viewed,
        entity_type=ENTITY,
        entity_id=visit_id,
        after_state={"returned": len(items), "history_page": True},
    )
    return {
        "items": items,
        "next_before_sequence": items[-1]["sequence"] if len(entries) > limit else None,
    }


async def historical_record(
    session: AsyncSession, *, principal: Principal, visit_id: uuid.UUID, decision_id: uuid.UUID
) -> dict[str, Any]:
    await _require_visit(session, principal, visit_id)
    entry = (
        await session.execute(_records(principal, visit_id).where(AuditLog.id == decision_id))
    ).scalar_one_or_none()
    if entry is None:
        raise NotFoundError("Reconciliation decision not found")
    state = entry.after_state or {}
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_reconciliation_history_viewed,
        entity_type=ENTITY,
        entity_id=visit_id,
        after_state={"decision_id": str(decision_id)},
    )
    return {
        **_summary(entry),
        "decision": state["decision"],
        "snapshot": state["snapshot"],
        "applied": False,
    }
