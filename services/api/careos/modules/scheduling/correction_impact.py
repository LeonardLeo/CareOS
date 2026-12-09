"""Phase-one correction impact assessment: no clinical, vendor or financial writes."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.core.audit import AuditAction, record_audit
from careos.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from careos.core.idempotency import hash_request
from careos.core.security import Principal
from careos.modules.audit.models import AuditLog
from careos.modules.reference.models import EVVAggregatorRef
from careos.modules.scheduling import correction_review, reconciliation
from careos.modules.scheduling.models import EVVRecord, ScheduledVisit, TransmissionStatus

ENTITY = "evv_correction_impact"

# These are intentionally not satisfiable through this Phase 1 workflow.
EXECUTION_BLOCKERS = (
    "evidence_and_identity_not_independently_verified",
    "correction_execution_authority_not_approved",
    "payer_correction_rules_not_approved",
    "financial_impact_not_assessed",
    "external_records_not_verified",
    "vendor_correction_protocol_not_validated",
)


def _records(principal: Principal, visit_id: uuid.UUID) -> Select[AuditLog]:
    return select(AuditLog).where(
        AuditLog.agency_id == principal.agency_id,
        AuditLog.entity_type == ENTITY,
        AuditLog.entity_id == visit_id,
        AuditLog.action == AuditAction.evv_correction_impact_recorded.value,
    )


def _delta(start: str | None, end: str | None) -> float | None:
    if start is None or end is None:
        return None
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


async def _snapshot(
    session: AsyncSession, principal: Principal, visit_id: uuid.UUID
) -> dict[str, Any]:
    # Reconciliation takes the visit then EVV lock. Retain both until the assessment
    # read or handoff audit commits. No locks on Phase 3 tables; no billing logic.
    view = await reconciliation._snapshot(session, principal, visit_id)
    latest = await reconciliation._latest(session, principal, visit_id)
    state = (latest.after_state or {}) if latest else {}
    decision = state.get("decision", {})
    current = bool(latest and decision.get("snapshot_token") == view["snapshot_token"])
    selected = decision.get("selected_case_id") if current else None
    blockers: set[str] = set()
    if not current:
        blockers.add("no_current_reconciliation")
    elif decision.get("outcome") != "selected_for_external_review":
        blockers.add("no_selected_candidate")
    candidate = (
        next(
            (source for source in view["sources"] if source["correction_case_id"] == selected),
            None,
        )
        if selected
        else None
    )
    if current and selected and (selected not in view["eligible_case_ids"] or candidate is None):
        blockers.add("candidate_not_eligible")
        candidate = None
    if view["blockers"]:
        blockers.add("reconciliation_blocked")
    visit = await session.get(ScheduledVisit, visit_id)
    assert visit is not None
    evv = (
        await session.get(EVVRecord, uuid.UUID(view["baseline"]["evv_id"]))
        if view["baseline"]["evv_id"]
        else None
    )
    if evv is not None and evv.agency_id != principal.agency_id:
        raise NotFoundError("Visit record unavailable")
    mapping = (
        await session.get(EVVAggregatorRef, visit.service_state)
        if visit.service_state
        else None
    )
    prior_in = view["baseline"]["clock_in_time"]
    prior_out = view["baseline"]["clock_out_time"]
    proposed_in = candidate["proposed_clock_in"] if candidate else None
    proposed_out = candidate["proposed_clock_out"] if candidate else None
    recorded_seconds = _delta(prior_in, prior_out)
    proposed_seconds = _delta(proposed_in, proposed_out)
    timing = {
        "recorded_clock_in": prior_in,
        "recorded_clock_out": prior_out,
        "proposed_clock_in": proposed_in,
        "proposed_clock_out": proposed_out,
        "recorded_duration_seconds": recorded_seconds,
        "proposed_duration_seconds": proposed_seconds,
        "duration_delta_seconds": (
            proposed_seconds - recorded_seconds
            if proposed_seconds is not None and recorded_seconds is not None
            else None
        ),
        "clock_in_delta_seconds": _delta(prior_in, proposed_in),
        "clock_out_delta_seconds": _delta(prior_out, proposed_out),
    }
    if evv is None:
        exposure = "no_local_record"
    elif evv.transmission_status == TransmissionStatus.acknowledged:
        exposure = "acknowledged"
    elif (
        evv.transmission_status != TransmissionStatus.pending
        or evv.transmission_attempts
        or evv.last_transmission_at
        or evv.aggregator_key
        or evv.six_element_snapshot is not None
        or evv.aggregator_response_payload
    ):
        exposure = "possible_external_exposure"
    else:
        exposure = "local_record_no_transmission_evidence"
    facts = {
        "evv_record_present": evv is not None,
        "transmission_status": evv.transmission_status.value if evv else None,
        "transmission_attempts": evv.transmission_attempts if evv else 0,
        "last_transmission_at": (
            evv.last_transmission_at.isoformat() if evv and evv.last_transmission_at else None
        ),
        "vendor_reference_present": bool(evv and evv.aggregator_key),
        "transmitted_snapshot_present": bool(evv and evv.six_element_snapshot is not None),
        "exposure": exposure,
        "service_state": visit.service_state,
        "payer_type": visit.payer_type,
        "service_type_code": visit.service_type_code,
        "authorization_link_present": visit.authorization_id is not None,
        "aggregator_mapping_present": mapping is not None,
        "aggregator_submission_sandbox_validated": mapping.sandbox_validated if mapping else None,
        "financial_impact_assessed": False,
        "external_records_verified": False,
    }
    snapshot: dict[str, Any] = {
        "visit_id": str(visit_id),
        "reconciliation_decision_id": str(latest.id) if latest else None,
        "reconciliation_current": current,
        "selected_case_id": selected if candidate else None,
        "source_count": len(view["sources"]),
        "timing": timing,
        "exposure": facts,
        "handoff_blockers": sorted(blockers),
        "execution_blockers": list(EXECUTION_BLOCKERS),
        "execution_allowed": False,
        "applied": False,
    }
    # The token also binds non-displayed lineage identifiers. Mapping verification is
    # the current submission mapping only, never historical routing or correction support.
    snapshot["snapshot_token"] = hash_request(
        {
            "assessment": snapshot,
            "reconciliation_token": view["snapshot_token"],
            "authorization_id": str(visit.authorization_id) if visit.authorization_id else None,
            "mapping_updated_at": mapping.updated_at.isoformat() if mapping else None,
        }
    )
    return snapshot


def _record_view(entry: AuditLog) -> dict[str, Any]:
    state = entry.after_state or {}
    return {
        "assessment_id": str(entry.id),
        "sequence": state["sequence"],
        "recorded_by_user_id": str(entry.actor_user_id),
        "recorded_at": entry.occurred_at,
        "handoff": state["handoff"],
        "snapshot": state["snapshot"],
    }


async def read(
    session: AsyncSession, *, principal: Principal, visit_id: uuid.UUID
) -> dict[str, Any]:
    if principal.role not in correction_review.READERS:
        raise PermissionDeniedError("Correction impact assessment is not permitted")
    snapshot = await _snapshot(session, principal, visit_id)
    latest = (
        await session.execute(
            _records(principal, visit_id)
            .order_by(AuditLog.after_state["sequence"].as_integer().desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    snapshot["latest_handoff"] = _record_view(latest) if latest else None
    snapshot["latest_handoff_current"] = bool(
        latest
        and (latest.after_state or {})["snapshot"]["snapshot_token"] == snapshot["snapshot_token"]
    )
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_correction_impact_viewed,
        entity_type=ENTITY,
        entity_id=visit_id,
    )
    return snapshot


async def record(
    session: AsyncSession, *, principal: Principal, visit_id: uuid.UUID, payload: dict[str, Any]
) -> uuid.UUID:
    if principal.role not in correction_review.REVIEWERS:
        raise PermissionDeniedError("Correction impact handoff is not permitted")
    snapshot = await _snapshot(session, principal, visit_id)
    previous = (
        await session.execute(
            _records(principal, visit_id).where(
                AuditLog.after_state["handoff"]["request_reference"].as_string()
                == payload["request_reference"]
            )
        )
    ).scalar_one_or_none()
    if previous is not None:
        if (
            previous.actor_user_id == principal.user_id
            and (previous.after_state or {}).get("handoff") == payload
        ):
            return previous.id
        raise ConflictError("Handoff reference already used")
    if payload["snapshot_token"] != snapshot["snapshot_token"]:
        raise ConflictError("Correction impact changed; refresh assessment")
    if snapshot["handoff_blockers"]:
        raise ConflictError("A current eligible reconciliation selection is required")
    existing = (
        await session.execute(
            _records(principal, visit_id)
            .where(
                AuditLog.after_state["snapshot"]["snapshot_token"].as_string()
                == snapshot["snapshot_token"]
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError("A handoff already exists for this snapshot")
    latest = (
        await session.execute(
            _records(principal, visit_id)
            .order_by(AuditLog.after_state["sequence"].as_integer().desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    state = (latest.after_state or {}) if latest else {}
    entry = await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_correction_impact_recorded,
        entity_type=ENTITY,
        entity_id=visit_id,
        after_state={
            "sequence": int(state.get("sequence", 0)) + 1,
            "handoff": payload,
            "snapshot": snapshot,
        },
    )
    return entry.id


async def historical(
    session: AsyncSession,
    *,
    principal: Principal,
    visit_id: uuid.UUID,
    assessment_id: uuid.UUID,
) -> dict[str, Any]:
    await reconciliation._require_visit(session, principal, visit_id)
    entry = (
        await session.execute(_records(principal, visit_id).where(AuditLog.id == assessment_id))
    ).scalar_one_or_none()
    if entry is None:
        raise NotFoundError("Correction impact handoff not found")
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_correction_impact_history_viewed,
        entity_type=ENTITY,
        entity_id=visit_id,
        after_state={"assessment_id": str(assessment_id)},
    )
    return _record_view(entry)


async def history(
    session: AsyncSession,
    *,
    principal: Principal,
    visit_id: uuid.UUID,
    before_sequence: int | None,
    limit: int,
) -> dict[str, Any]:
    await reconciliation._require_visit(session, principal, visit_id)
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
    items = []
    for entry in entries[:limit]:
        state = entry.after_state or {}
        items.append(
            {
                "assessment_id": str(entry.id),
                "sequence": state["sequence"],
                "recorded_by_user_id": str(entry.actor_user_id),
                "recorded_at": entry.occurred_at,
                "selected_case_id": state["snapshot"]["selected_case_id"],
            }
        )
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_correction_impact_history_viewed,
        entity_type=ENTITY,
        entity_id=visit_id,
        after_state={"returned": len(items), "history_page": True},
    )
    return {
        "items": items,
        "next_before_sequence": items[-1]["sequence"] if len(entries) > limit else None,
    }
