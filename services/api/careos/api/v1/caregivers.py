"""Caregiver records and exclusion screening (`05_API_Specification.md` Section 3)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.api import schemas
from careos.api.deps import db_session
from careos.core import idempotency
from careos.core.audit import AuditAction, record_audit
from careos.core.crypto import encrypt_field
from careos.core.errors import ConflictError, NotFoundError
from careos.core.rbac import requires
from careos.core.security import Principal
from careos.integrations.screening.base import DEFAULT_ONBOARDING_CHECKS, ScreeningCheck
from careos.modules.agency import service as agency_service
from careos.modules.agency.models import AppUser, Role
from careos.modules.credentialing import screening
from careos.modules.credentialing import service as credentialing
from careos.modules.credentialing.models import (
    Caregiver,
    Credential,
    EmploymentStatus,
    ExclusionCheckStatus,
    ScreeningRequest,
    VerificationStatus,
)
from careos.modules.scheduling import schedule_notices

router = APIRouter(tags=["caregivers"])


@router.post("/caregivers", response_model=schemas.CaregiverOut, status_code=201)
async def create_caregiver(
    payload: schemas.CaregiverCreate,
    principal: Principal = Depends(requires(Role.owner_admin, Role.scheduler)),
    session: AsyncSession = Depends(db_session),
) -> schemas.CaregiverOut:
    caregiver = Caregiver(
        agency_id=principal.agency_id,
        app_user_id=payload.app_user_id,
        legal_name=payload.legal_name,
        dob_encrypted=encrypt_field(payload.dob.isoformat() if payload.dob else None),
        address_encrypted=encrypt_field(payload.address),
        geo_lat=payload.geo_lat,
        geo_lng=payload.geo_lng,
        employment_status=EmploymentStatus.onboarding,
        # Explicit rather than implied: a new caregiver has not been screened, and the
        # scheduling gate depends on this being accurate rather than optimistic.
        exclusion_check_status=ExclusionCheckStatus.not_run,
    )
    session.add(caregiver)
    await session.flush()

    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.caregiver_created,
        entity_type="caregiver",
        entity_id=caregiver.id,
        after_state={"legal_name": caregiver.legal_name},
    )
    return schemas.CaregiverOut.model_validate(caregiver)


@router.get("/caregivers", response_model=list[schemas.CaregiverOut])
async def list_caregivers(
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> list[schemas.CaregiverOut]:
    rows = (await session.execute(select(Caregiver).order_by(Caregiver.legal_name))).scalars().all()
    return [schemas.CaregiverOut.model_validate(c) for c in rows]


@router.get("/caregivers/{caregiver_id}", response_model=schemas.CaregiverOut)
async def get_caregiver(
    caregiver_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.CaregiverOut:
    caregiver = await session.get(Caregiver, caregiver_id)
    if caregiver is None:
        raise NotFoundError("Caregiver not found")
    return schemas.CaregiverOut.model_validate(caregiver)


@router.get(
    "/caregivers/{caregiver_id}/schedule-changes",
    response_model=schemas.ScheduleChangeHistoryPage,
)
async def caregiver_schedule_changes(
    caregiver_id: uuid.UUID,
    unread_only: bool = Query(default=True),
    before_at: datetime | None = Query(default=None),
    before_id: uuid.UUID | None = Query(default=None),
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.ScheduleChangeHistoryPage:
    result = await schedule_notices.history(
        session,
        principal,
        caregiver_id,
        unread_only=unread_only,
        before_at=before_at,
        before_id=before_id,
    )
    return schemas.ScheduleChangeHistoryPage.model_validate(result)


@router.post(
    "/caregivers/{caregiver_id}/schedule-changes/backfill",
    response_model=schemas.ScheduleChangeBackfillResult,
)
async def backfill_schedule_changes(
    caregiver_id: uuid.UUID,
    payload: schemas.ScheduleChangeBackfillRequest,
    principal: Principal = Depends(requires(Role.owner_admin)),
    session: AsyncSession = Depends(db_session),
) -> schemas.ScheduleChangeBackfillResult:
    result = await schedule_notices.backfill(
        session,
        principal,
        caregiver_id,
        start=payload.start,
        end=payload.end,
        expected_token=payload.expected_token,
    )
    return schemas.ScheduleChangeBackfillResult.model_validate(result)


async def _lock_caregiver(session: AsyncSession, caregiver_id: uuid.UUID) -> Caregiver:
    caregiver = (
        await session.execute(
            select(Caregiver)
            .where(Caregiver.id == caregiver_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if caregiver is None:
        raise NotFoundError("Caregiver not found")
    return caregiver


@router.get("/caregivers/{caregiver_id}/availability", response_model=schemas.AvailabilityUpdate)
async def get_availability(
    caregiver_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> schemas.AvailabilityUpdate:
    caregiver = await session.get(Caregiver, caregiver_id)
    if caregiver is None:
        raise NotFoundError("Caregiver not found")
    return schemas.AvailabilityUpdate.model_validate({"windows": caregiver.availability_windows})


@router.patch("/caregivers/{caregiver_id}/availability", response_model=schemas.AvailabilityUpdate)
async def update_availability(
    caregiver_id: uuid.UUID,
    payload: schemas.AvailabilityReplace,
    principal: Principal = Depends(requires(Role.owner_admin, Role.scheduler)),
    session: AsyncSession = Depends(db_session),
) -> schemas.AvailabilityUpdate:
    """Replace recorded availability without altering existing assignments or EVV."""
    caregiver = await _lock_caregiver(session, caregiver_id)
    before = list(caregiver.availability_windows)
    current = schemas.AvailabilityUpdate.model_validate({"windows": before})
    if current.windows != sorted(payload.expected_windows, key=lambda window: window.start):
        raise ConflictError("Availability changed since you opened it. Reload before saving.")
    caregiver.availability_windows = [
        {
            "start": window.start.astimezone(UTC).isoformat(),
            "end": window.end.astimezone(UTC).isoformat(),
            "available": window.available,
        }
        for window in payload.windows
    ]
    await session.flush()
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.caregiver_availability_updated,
        entity_type="caregiver",
        entity_id=caregiver.id,
        before_state={"windows": before},
        after_state={"windows": caregiver.availability_windows},
    )
    return schemas.AvailabilityUpdate.model_validate({"windows": caregiver.availability_windows})


@router.post(
    "/caregivers/{caregiver_id}/exclusion-check",
    response_model=schemas.CaregiverOut,
)
async def record_exclusion_check(
    caregiver_id: uuid.UUID,
    payload: schemas.ExclusionCheckResult,
    principal: Principal = Depends(requires(Role.owner_admin)),
    session: AsyncSession = Depends(db_session),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> schemas.CaregiverOut:
    """Record the outcome of an OIG LEIE / GSA SAM exclusion screening.

    This is the field that gates Medicaid- and Medicare-billed scheduling (PRD US-1.3.2), so
    it gets its own audited endpoint restricted to owner/admin rather than being settable
    through a general caregiver update.

    `exclusion_checked_at` is stamped on every result because exclusion status is not
    check-once — `07_Integration_Specifications.md` Section 3 expects recurring
    re-verification, and that needs a timestamp to schedule against.
    """
    outcome = await idempotency.claim(
        session,
        principal=principal,
        key=idempotency_key,
        endpoint="caregivers.exclusion_check",
        payload={"caregiver_id": str(caregiver_id), **payload.model_dump(mode="json")},
    )
    if outcome.is_replay:
        return schemas.CaregiverOut.model_validate(outcome.replayed_body)

    caregiver = await _lock_caregiver(session, caregiver_id)

    before = {
        "exclusion_check_status": caregiver.exclusion_check_status.value,
        "exclusion_checked_at": (
            caregiver.exclusion_checked_at.isoformat() if caregiver.exclusion_checked_at else None
        ),
    }
    caregiver.exclusion_check_status = ExclusionCheckStatus(payload.status)
    caregiver.exclusion_checked_at = datetime.now(UTC)
    if (
        caregiver.exclusion_check_status is ExclusionCheckStatus.cleared
        and caregiver.employment_status is EmploymentStatus.onboarding
    ):
        caregiver.employment_status = EmploymentStatus.active

    session.add(
        ScreeningRequest(
            agency_id=principal.agency_id,
            caregiver_id=caregiver.id,
            vendor_key=payload.vendor_key,
            check_types=["oig_leie", "gsa_sam"],
            vendor_request_id=payload.vendor_reference,
            status="completed",
            result_payload={"status": payload.status},
            completed_at=caregiver.exclusion_checked_at,
        )
    )
    await session.flush()

    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.exclusion_check_recorded,
        entity_type="caregiver",
        entity_id=caregiver.id,
        before_state=before,
        after_state={
            "exclusion_check_status": caregiver.exclusion_check_status.value,
            "vendor_key": payload.vendor_key,
        },
    )

    body = schemas.CaregiverOut.model_validate(caregiver)
    assert outcome.record is not None
    await idempotency.complete(
        session, outcome.record, status=200, body=body.model_dump(mode="json")
    )
    return body


@router.post(
    "/caregivers/{caregiver_id}/credentials",
    response_model=schemas.CredentialOut,
    status_code=201,
)
async def add_credential(
    caregiver_id: uuid.UUID,
    payload: schemas.CredentialCreate,
    principal: Principal = Depends(requires(Role.owner_admin, Role.scheduler)),
    session: AsyncSession = Depends(db_session),
) -> schemas.CredentialOut:
    credential = await credentialing.add_credential(
        session,
        principal=principal,
        caregiver_id=caregiver_id,
        credential_type=payload.credential_type,
        issuing_body=payload.issuing_body,
        credential_number=payload.credential_number,
        issue_date=payload.issue_date,
        expiration_date=payload.expiration_date,
        verification_status=VerificationStatus(payload.verification_status),
    )
    return schemas.CredentialOut.model_validate(credential)


@router.get("/caregivers/{caregiver_id}/credentials", response_model=list[schemas.CredentialOut])
async def list_credentials(
    caregiver_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> list[schemas.CredentialOut]:
    if await session.get(Caregiver, caregiver_id) is None:
        raise NotFoundError("Caregiver not found")
    rows = (
        (
            await session.execute(
                select(Credential)
                .where(Credential.caregiver_id == caregiver_id)
                .order_by(Credential.expiration_date.nullslast())
            )
        )
        .scalars()
        .all()
    )
    return [schemas.CredentialOut.model_validate(c) for c in rows]


@router.get("/reports/credential-expirations", response_model=list[schemas.ExpiringCredentialOut])
async def credential_expirations(
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.scheduler, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
    horizon_days: int = Query(default=60, ge=1, le=365),
) -> list[schemas.ExpiringCredentialOut]:
    """Credentialing dashboard: expiring and already-expired credentials (US-1.3.3).

    Bucketed at 7/30/60 days so renewal reminders can be driven off one query.
    """
    rows = await credentialing.expiring_credentials(session, horizon_days=horizon_days)
    return [
        schemas.ExpiringCredentialOut(
            credential_id=r.credential_id,
            caregiver_id=r.caregiver_id,
            caregiver_name=r.caregiver_name,
            credential_type=r.credential_type,
            expiration_date=r.expiration_date,
            days_until_expiry=r.days_until_expiry,
            bucket=r.bucket,
            already_expired=r.already_expired,
        )
        for r in rows
    ]


@router.post("/caregivers/{caregiver_id}/terminate", response_model=schemas.CaregiverOut)
async def terminate_caregiver(
    caregiver_id: uuid.UUID,
    payload: schemas.TerminateCaregiver,
    principal: Principal = Depends(requires(Role.owner_admin)),
    session: AsyncSession = Depends(db_session),
) -> schemas.CaregiverOut:
    """Offboard a caregiver, cutting off their access in the same transaction.

    Until now there was no way to terminate anyone at all: `employment_status` was only ever
    set to `onboarding` on intake or `active` on clearance. An agency could hire through this
    system but not part ways through it, which meant a departed caregiver kept a working login
    and a phone holding client names and addresses.

    Termination and revocation are deliberately one operation rather than two endpoints an
    administrator is trusted to call in sequence. `08_Security_Architecture.md` Section 6 asks
    that an admin be able to immediately cut off a terminated caregiver; making that a separate
    step is how it ends up not happening on a busy Friday. Assignment already refuses a
    caregiver who is not `active`, so this also removes them from scheduling.

    Existing visits are left alone on purpose. Unassigning them here would silently empty a
    day's schedule with no one told; they surface in the assignment-risk review,
    which is a decision a person should make.
    """
    caregiver = await _lock_caregiver(session, caregiver_id)

    before = {"employment_status": caregiver.employment_status.value}
    caregiver.employment_status = EmploymentStatus.terminated
    await session.flush()

    revoked_user_id: str | None = None
    if caregiver.app_user_id is not None:
        user = await session.get(AppUser, caregiver.app_user_id)
        if user is not None:
            # Disabled, not merely revoked. Revocation alone invalidated the tokens on their
            # phone and left the password working, so a terminated caregiver could sign back in
            # seconds later and receive a fresh token — an offboarding that wrote a record
            # saying access was removed while it was not. `disable_user` does both.
            await agency_service.disable_user(
                session,
                principal=principal,
                user=user,
                reason=f"caregiver terminated: {payload.reason}",
            )
            revoked_user_id = str(user.id)

    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.caregiver_terminated,
        entity_type="caregiver",
        entity_id=caregiver.id,
        before_state=before,
        after_state={
            "employment_status": caregiver.employment_status.value,
            "reason": payload.reason,
            # Recorded even when null, so the audit trail distinguishes "had no login" from
            # "had one and we forgot to revoke it".
            "revoked_app_user_id": revoked_user_id,
        },
    )
    return schemas.CaregiverOut.model_validate(caregiver)


@router.post(
    "/caregivers/{caregiver_id}/screenings",
    response_model=schemas.ScreeningRequestOut,
    status_code=202,
)
async def order_caregiver_screening(
    caregiver_id: uuid.UUID,
    payload: schemas.ScreeningOrderRequest,
    principal: Principal = Depends(requires(Role.owner_admin)),
    session: AsyncSession = Depends(db_session),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> schemas.ScreeningRequestOut:
    """Order a background check from the configured vendor (US-1.3.2).

    202, not 201: the vendor has accepted a search, and nobody knows the answer yet. A 200
    with a caregiver body would imply the exclusion status had been decided, and code that
    reads it that way is the failure this status code is chosen to prevent.

    Owner/admin only, and idempotent, because each call discloses a caregiver's identity to a
    subprocessor and is billed for.
    """
    outcome = await idempotency.claim(
        session,
        principal=principal,
        key=idempotency_key,
        endpoint="caregivers.order_screening",
        payload={"caregiver_id": str(caregiver_id), **payload.model_dump(mode="json")},
    )
    if outcome.is_replay:
        return schemas.ScreeningRequestOut.model_validate(outcome.replayed_body)

    checks = (
        tuple(ScreeningCheck(c) for c in payload.checks)
        if payload.checks
        else DEFAULT_ONBOARDING_CHECKS
    )
    request = await screening.order_screening(
        session,
        agency_id=principal.agency_id,
        caregiver_id=caregiver_id,
        checks=checks,
        principal=principal,
    )

    body = schemas.ScreeningRequestOut.model_validate(request)
    assert outcome.record is not None
    await idempotency.complete(
        session, outcome.record, status=202, body=body.model_dump(mode="json")
    )
    return body


@router.get(
    "/caregivers/{caregiver_id}/screenings",
    response_model=list[schemas.ScreeningRequestOut],
)
async def list_caregiver_screenings(
    caregiver_id: uuid.UUID,
    principal: Principal = Depends(
        requires(Role.owner_admin, Role.clinical_supervisor, Role.auditor)
    ),
    session: AsyncSession = Depends(db_session),
) -> list[schemas.ScreeningRequestOut]:
    """Every screening ordered for this caregiver, newest first.

    Not open to schedulers. A scheduler needs to know whether someone is assignable, which
    `exclusion_check_status` already answers; the match detail behind a flag is adjudication
    material and carries criminal-history information that fair-hiring practice keeps to the
    people making the employment decision.
    """
    if await session.get(Caregiver, caregiver_id) is None:
        raise NotFoundError("Caregiver not found")

    rows = (
        (
            await session.execute(
                select(ScreeningRequest)
                .where(ScreeningRequest.caregiver_id == caregiver_id)
                .order_by(ScreeningRequest.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [schemas.ScreeningRequestOut.model_validate(r) for r in rows]
