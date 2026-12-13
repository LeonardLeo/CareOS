"""Clients, care plans, and visit generation (`05_API_Specification.md` Section 4)."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.api import schemas
from careos.api.deps import db_session
from careos.core.audit import AuditAction, record_audit
from careos.core.crypto import encrypt_field
from careos.core.errors import NotFoundError
from careos.core.rbac import requires
from careos.core.security import Principal
from careos.modules.agency.models import Role
from careos.modules.scheduling import rota_assignment, rota_edit
from careos.modules.scheduling import service as scheduling_service
from careos.modules.scheduling.models import CarePlan, Client
from careos.modules.scheduling.recurrence_time import plan_timezone

router = APIRouter(tags=["clients"])


@router.post("/clients", response_model=schemas.ClientOut, status_code=201)
async def create_client(
    payload: schemas.ClientCreate,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.ClientOut:
    client = Client(
        agency_id=principal.agency_id,
        legal_name=payload.legal_name,
        # DOB and street address are field-encrypted before they reach Postgres
        # (`08_Security_Architecture.md` Section 3). `geo_lat`/`geo_lng` stay in the clear
        # because the geofence rule needs to compute against them.
        dob_encrypted=encrypt_field(payload.dob.isoformat() if payload.dob else None),
        address_encrypted=encrypt_field(payload.address),
        geo_lat=payload.geo_lat,
        geo_lng=payload.geo_lng,
        service_state=payload.service_state,
        primary_payer_type=payload.primary_payer_type,
    )
    session.add(client)
    await session.flush()

    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.client_created,
        entity_type="client",
        entity_id=client.id,
        after_state={"legal_name": client.legal_name, "service_state": client.service_state},
    )
    return schemas.ClientOut.model_validate(client)


@router.get("/clients/{client_id}", response_model=schemas.ClientOut)
async def get_client(
    client_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.ClientOut:
    client = await session.get(Client, client_id)
    if client is None:
        raise NotFoundError("Client not found")

    # HIPAA's audit-control requirement covers reads of PHI, not only writes
    # (`08_Security_Architecture.md` Section 4), so viewing a client record is itself an
    # audited event.
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.client_viewed,
        entity_type="client",
        entity_id=client.id,
    )
    return schemas.ClientOut.model_validate(client)


@router.post(
    "/clients/{client_id}/care-plans",
    response_model=schemas.CarePlanOut,
    status_code=201,
)
async def create_care_plan(
    client_id: uuid.UUID,
    payload: schemas.CarePlanCreate,
    principal: Principal = Depends(requires(Role.owner_admin, Role.clinical_supervisor)),
    session: AsyncSession = Depends(db_session),
) -> schemas.CarePlanOut:
    client = await session.get(Client, client_id)
    if client is None:
        raise NotFoundError("Client not found")

    zone = plan_timezone(payload.visit_frequency_rule)
    care_plan = CarePlan(
        agency_id=principal.agency_id,
        client_id=client.id,
        authorized_tasks=payload.authorized_tasks,
        visit_frequency_rule=payload.visit_frequency_rule,
        effective_start=payload.effective_start,
        effective_end=payload.effective_end,
        clinical_supervisor_id=payload.clinical_supervisor_id,
        default_service_type_code=payload.default_service_type_code,
    )
    session.add(care_plan)
    await session.flush()

    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.care_plan_created,
        entity_type="care_plan",
        entity_id=care_plan.id,
        after_state={
            "client_id": str(client.id),
            "effective_start": payload.effective_start.isoformat(),
            "timezone": zone.key,
        },
    )
    return schemas.CarePlanOut.model_validate(care_plan)


@router.get(
    "/care-plans/{care_plan_id}/generation-preview",
    response_model=schemas.GenerationPreview,
)
async def preview_generation(
    care_plan_id: uuid.UUID,
    window_start: date,
    window_end: date,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
    duration_minutes: int = Query(default=60, ge=1, le=1440),
) -> schemas.GenerationPreview:
    plan = await session.get(CarePlan, care_plan_id)
    if plan is None:
        raise NotFoundError("Care plan not found")
    result = await scheduling_service.preview_generation(
        session,
        principal=principal,
        care_plan=plan,
        window=scheduling_service.GenerationWindow(window_start, window_end),
        duration_minutes=duration_minutes,
    )
    return schemas.GenerationPreview.model_validate(result)


@router.post(
    "/care-plans/{care_plan_id}/generate-visits",
    response_model=list[schemas.VisitOut],
    status_code=201,
)
async def generate_visits(
    care_plan_id: uuid.UUID,
    payload: schemas.GenerateVisitsRequest,
    principal: Principal = Depends(requires(Role.owner_admin, Role.scheduler)),
    session: AsyncSession = Depends(db_session),
) -> list[schemas.VisitOut]:
    """Materialize `scheduled_visit` rows from the plan's recurrence rule.

    Re-running over an overlapping window is safe — visits already generated for the same
    start time are skipped — so no Idempotency-Key is required here. There are no external
    side effects at this point in the flow.
    """
    care_plan = await session.get(CarePlan, care_plan_id)
    if care_plan is None:
        raise NotFoundError("Care plan not found")

    visits = await scheduling_service.generate_visits(
        session,
        principal=principal,
        care_plan=care_plan,
        window=scheduling_service.GenerationWindow(
            start=payload.window_start, end=payload.window_end
        ),
        duration_minutes=payload.duration_minutes,
        preview_token=payload.preview_token,
    )
    return [schemas.VisitOut.model_validate(v) for v in visits]


@router.get(
    "/care-plans/{care_plan_id}/rota-template", response_model=schemas.RotaTemplateOut | None
)
async def read_rota_template(
    care_plan_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.RotaTemplateOut | None:
    result = await rota_assignment.read_template(session, principal, care_plan_id)
    return schemas.RotaTemplateOut.model_validate(result) if result else None


@router.post(
    "/care-plans/{care_plan_id}/rota-template",
    response_model=schemas.RotaTemplateOut,
    status_code=201,
)
async def save_rota_template(
    care_plan_id: uuid.UUID,
    payload: schemas.RotaTemplateRequest,
    principal: Principal = Depends(requires(Role.owner_admin, Role.scheduler)),
    session: AsyncSession = Depends(db_session),
) -> schemas.RotaTemplateOut:
    result = await rota_assignment.save_template(
        session, principal, care_plan_id, payload.model_dump(mode="json")
    )
    return schemas.RotaTemplateOut.model_validate(result)


@router.get(
    "/care-plans/{care_plan_id}/rota-template/history",
    response_model=schemas.RotaTemplateHistory,
)
async def rota_template_history(
    care_plan_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
    before_version: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
) -> schemas.RotaTemplateHistory:
    result = await rota_assignment.template_history(
        session, principal, care_plan_id, before_version, limit
    )
    return schemas.RotaTemplateHistory.model_validate(result)


@router.get(
    "/care-plans/{care_plan_id}/rota-assignment-preview",
    response_model=schemas.RotaAssignmentPreview,
)
async def rota_assignment_preview(
    care_plan_id: uuid.UUID,
    window_start: date,
    window_end: date,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.RotaAssignmentPreview:
    result = await rota_assignment.preview(
        session, principal, care_plan_id, window_start, window_end
    )
    return schemas.RotaAssignmentPreview.model_validate(result)


@router.post(
    "/care-plans/{care_plan_id}/rota-assignment-apply",
    response_model=schemas.RotaAssignmentReceipt,
    status_code=201,
)
async def apply_rota_assignment(
    care_plan_id: uuid.UUID,
    payload: schemas.RotaAssignmentApply,
    principal: Principal = Depends(requires(Role.owner_admin, Role.scheduler)),
    session: AsyncSession = Depends(db_session),
) -> schemas.RotaAssignmentReceipt:
    result = await rota_assignment.apply(
        session, principal, care_plan_id, payload.model_dump(mode="json")
    )
    return schemas.RotaAssignmentReceipt.model_validate(result)


@router.get(
    "/care-plans/{care_plan_id}/rota-assignment-batches",
    response_model=schemas.RotaBatchHistory,
)
async def rota_assignment_batches(
    care_plan_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
    before_sequence: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
) -> schemas.RotaBatchHistory:
    result = await rota_assignment.batch_history(
        session, principal, care_plan_id, before_sequence, limit
    )
    return schemas.RotaBatchHistory.model_validate(result)


@router.get(
    "/care-plans/{care_plan_id}/rota-assignment-batches/{batch_id}",
    response_model=schemas.RotaBatchDetail,
)
async def rota_assignment_batch(
    care_plan_id: uuid.UUID,
    batch_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.RotaBatchDetail:
    result = await rota_assignment.batch_detail(session, principal, care_plan_id, batch_id)
    return schemas.RotaBatchDetail.model_validate(result)


@router.get(
    "/care-plans/{care_plan_id}/rota-edit-candidates", response_model=schemas.RotaEditCandidates
)
async def rota_edit_candidates(
    care_plan_id: uuid.UUID,
    window_start: date,
    window_end: date,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
):
    return await rota_edit.candidates(session, principal, care_plan_id, window_start, window_end)


@router.post(
    "/care-plans/{care_plan_id}/rota-edit-preview", response_model=schemas.RotaEditPreview
)
async def preview_rota_edit(
    care_plan_id: uuid.UUID,
    payload: schemas.RotaEditRequest,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
):
    return await rota_edit.preview(
        session, principal, care_plan_id, payload.model_dump(mode="json")
    )


@router.post(
    "/care-plans/{care_plan_id}/rota-edit-apply",
    status_code=201,
    response_model=schemas.RotaEditReceipt,
)
async def apply_rota_edit(
    care_plan_id: uuid.UUID,
    payload: schemas.RotaEditApply,
    principal: Principal = Depends(requires(Role.owner_admin, Role.scheduler)),
    session: AsyncSession = Depends(db_session),
):
    return await rota_edit.apply(session, principal, care_plan_id, payload.model_dump(mode="json"))


@router.get("/care-plans/{care_plan_id}/rota-edit-batches", response_model=schemas.RotaEditHistory)
async def rota_edit_history(
    care_plan_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
    before_sequence: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
):
    return await rota_edit.history(session, principal, care_plan_id, before_sequence, limit)


@router.get(
    "/care-plans/{care_plan_id}/rota-edit-batches/{batch_id}",
    response_model=schemas.RotaEditReceipt,
)
async def rota_edit_receipt(
    care_plan_id: uuid.UUID,
    batch_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
):
    return await rota_edit.receipt(session, principal, care_plan_id, batch_id)


@router.get("/clients/{client_id}/care-plans", response_model=list[schemas.CarePlanOut])
async def list_care_plans(
    client_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> list[schemas.CarePlanOut]:
    """Care plans for a client.

    Without this, a plan's id was only ever visible in the redirect that created it — so
    coming back to a client later left no way to generate more visits from a plan that
    already existed.
    """
    if await session.get(Client, client_id) is None:
        raise NotFoundError("Client not found")
    rows = (
        (
            await session.execute(
                select(CarePlan)
                .where(CarePlan.client_id == client_id)
                .order_by(CarePlan.effective_start.desc())
            )
        )
        .scalars()
        .all()
    )
    return [schemas.CarePlanOut.model_validate(p) for p in rows]


@router.get("/care-plans/{care_plan_id}", response_model=schemas.CarePlanOut)
async def get_care_plan(
    care_plan_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.CarePlanOut:
    care_plan = await session.get(CarePlan, care_plan_id)
    if care_plan is None:
        raise NotFoundError("Care plan not found")
    return schemas.CarePlanOut.model_validate(care_plan)


@router.get("/clients", response_model=list[schemas.ClientOut])
async def list_clients(
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> list[schemas.ClientOut]:
    clients = (await session.execute(select(Client).order_by(Client.legal_name))).scalars().all()
    return [schemas.ClientOut.model_validate(c) for c in clients]
