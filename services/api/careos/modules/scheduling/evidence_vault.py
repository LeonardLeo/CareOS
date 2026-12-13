"""Synthetic-only evidence vault. No file is rendered, executed or downloaded.

Matching a registered digest proves byte equality, not origin, authenticity,
clinical validity or accepted EVV. External custody and review remain separate.
"""

import base64
import binascii
import hashlib
import hmac
import json
import os
import uuid
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from careos.config import get_settings
from careos.core.audit import AuditAction, record_audit
from careos.core.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from careos.core.security import Principal
from careos.modules.agency.models import Role
from careos.modules.scheduling import offline_recovery, recovery_integrity
from careos.modules.scheduling.evidence_models import RecoveryEvidence

MAX_BYTES = 1024 * 1024
MAX_COPIES = 8
KEY_VERSION = "synthetic-v1"
REVIEWERS = frozenset({Role.owner_admin, Role.clinical_supervisor})


def key() -> bytes:
    # Intentionally impossible to enable in staging or production in this increment.
    if (
        get_settings().environment not in {"local", "test"}
        or os.environ.get("CAREOS_SYNTHETIC_EVIDENCE_ENABLED") != "1"
    ):
        raise NotFoundError("Synthetic evidence vault is disabled")
    try:
        value = base64.b64decode(
            os.environ.get("CAREOS_SYNTHETIC_EVIDENCE_KEY", ""), validate=True
        )
    except (ValueError, binascii.Error) as exc:
        raise ConflictError("Synthetic evidence key is not configured") from exc
    if len(value) != 32:
        raise ConflictError("Synthetic evidence key is not configured")
    return value


async def read_bounded(request: Request) -> bytes:
    if request.headers.get("content-type") != "application/octet-stream":
        raise ValidationError("Use application/octet-stream for an opaque synthetic copy")
    if request.headers.get("content-encoding", "identity") != "identity":
        raise ValidationError("Compressed request bodies are not supported")
    length = request.headers.get("content-length")
    if length is not None:
        try:
            size = int(length)
        except ValueError as exc:
            raise ValidationError("Invalid content length") from exc
        if not 1 <= size <= MAX_BYTES:
            raise ValidationError("Synthetic copy must be between 1 byte and 1 MiB")
    result = bytearray()
    async for chunk in request.stream():
        if len(result) + len(chunk) > MAX_BYTES:
            raise ValidationError("Synthetic copy exceeds 1 MiB")
        result.extend(chunk)
    if not result:
        raise ValidationError("Synthetic copy is empty")
    if length is not None and len(result) != int(length):
        raise ValidationError("Content length does not match received bytes")
    return bytes(result)


def _aad(row: RecoveryEvidence) -> bytes:
    return json.dumps(
        [
            str(row.id),
            str(row.agency_id),
            str(row.case_id),
            row.artifact_reference,
            row.custody_sequence,
            row.sha256,
            row.byte_count,
            row.key_version,
            str(row.uploaded_by_user_id),
        ],
        separators=(",", ":"),
    ).encode()


def seal(row: RecoveryEvidence, content: bytes, secret: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(secret).encrypt(nonce, content, _aad(row))


def check(row: RecoveryEvidence, secret: bytes) -> bool:
    if row.key_version != KEY_VERSION or len(row.ciphertext) != row.byte_count + 28:
        return False
    try:
        content = AESGCM(secret).decrypt(row.ciphertext[:12], row.ciphertext[12:], _aad(row))
    except InvalidTag:
        return False
    return len(content) == row.byte_count and hmac.compare_digest(
        hashlib.sha256(content).hexdigest(), row.sha256
    )


def _metadata(row: RecoveryEvidence) -> dict[str, Any]:
    return {
        "copy_id": str(row.id),
        "artifact_reference": row.artifact_reference,
        "custody_sequence": row.custody_sequence,
        "sha256": row.sha256,
        "byte_count": row.byte_count,
        "uploaded_by_user_id": str(row.uploaded_by_user_id),
        "created_at": row.created_at,
        "synthetic_only": True,
        "authenticity_established": False,
    }


async def store(
    session: AsyncSession,
    principal: Principal,
    case_id: uuid.UUID,
    artifact_reference: str,
    custody_sequence: int,
    content: bytes,
    secret: bytes,
) -> dict[str, Any]:
    if principal.role not in REVIEWERS:
        raise PermissionDeniedError("Synthetic evidence upload not permitted")
    if not 1 <= len(content) <= MAX_BYTES:
        raise ValidationError("Synthetic copy must be between 1 byte and 1 MiB")
    case = await recovery_integrity._case(session, principal, case_id, write=True)
    view = await recovery_integrity._snapshot(session, principal, case)
    if view["truncated"]:
        raise ConflictError("Custody review exceeds supported limit")
    artifact = next(
        (item for item in view["artifacts"] if item["artifact_reference"] == artifact_reference),
        None,
    )
    if artifact is None:
        raise NotFoundError("Registered external artifact not found")
    if artifact["custody_sequence"] != custody_sequence:
        raise ConflictError("Custody changed; review the current registered artifact")
    digest = hashlib.sha256(content).hexdigest()
    if not hmac.compare_digest(digest, artifact["reported_sha256"]):
        raise ConflictError("Received bytes do not match the registered digest")
    query = select(RecoveryEvidence).where(
        RecoveryEvidence.agency_id == principal.agency_id,
        RecoveryEvidence.case_id == case_id,
    )
    existing = (
        await session.execute(
            query.where(
                RecoveryEvidence.artifact_reference == artifact_reference,
                RecoveryEvidence.custody_sequence == custody_sequence,
            )
        )
    ).scalar_one_or_none()
    if existing:
        if existing.uploaded_by_user_id != principal.user_id or not check(existing, secret):
            raise ConflictError("Existing copy requires independent review")
        return _metadata(existing)
    if case.resolved_at is not None:
        raise ConflictError("Closed recovery reports cannot receive copies")
    count = await session.scalar(
        select(func.count())
        .select_from(RecoveryEvidence)
        .where(
            RecoveryEvidence.agency_id == principal.agency_id,
            RecoveryEvidence.case_id == case_id,
        )
    )
    if count is not None and count >= MAX_COPIES:
        raise ConflictError("Synthetic evidence copy limit reached")
    row = RecoveryEvidence(
        id=uuid.uuid4(),
        agency_id=principal.agency_id,
        case_id=case_id,
        artifact_reference=artifact_reference,
        custody_sequence=custody_sequence,
        sha256=digest,
        byte_count=len(content),
        key_version=KEY_VERSION,
        uploaded_by_user_id=principal.user_id,
    )
    row.ciphertext = seal(row, content, secret)
    session.add(row)
    await session.flush()
    await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_evidence_copy_stored,
        entity_type=offline_recovery.ENTITY,
        entity_id=case.entity_id,
        after_state={
            "copy_id": str(row.id),
            "artifact_reference": artifact_reference,
            "custody_sequence": custody_sequence,
            "sha256": digest,
            "byte_count": len(content),
            "synthetic_only": True,
        },
    )
    return _metadata(row)


async def verify(
    session: AsyncSession,
    principal: Principal,
    case_id: uuid.UUID,
    copy_id: uuid.UUID,
    secret: bytes,
) -> dict[str, Any]:
    if principal.role not in REVIEWERS:
        raise PermissionDeniedError("Synthetic evidence verification not permitted")
    case = await recovery_integrity._case(session, principal, case_id, write=False)
    row = (
        await session.execute(
            select(RecoveryEvidence).where(
                RecoveryEvidence.agency_id == principal.agency_id,
                RecoveryEvidence.case_id == case_id,
                RecoveryEvidence.id == copy_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Synthetic evidence copy not found")
    if row.uploaded_by_user_id == principal.user_id:
        raise PermissionDeniedError("A different staff member must verify the stored copy")
    view = await recovery_integrity._snapshot(session, principal, case)
    artifact = next(
        (
            item
            for item in view["artifacts"]
            if item["artifact_reference"] == row.artifact_reference
        ),
        None,
    )
    current = bool(
        not view["truncated"]
        and artifact
        and artifact["custody_sequence"] == row.custody_sequence
        and artifact["reported_sha256"] == row.sha256
    )
    matches = check(row, secret)
    event = await record_audit(
        session,
        principal=principal,
        agency_id=principal.agency_id,
        action=AuditAction.evv_evidence_copy_verified,
        entity_type=offline_recovery.ENTITY,
        entity_id=case.entity_id,
        after_state={
            "copy_id": str(row.id),
            "stored_bytes_match": matches,
            "custody_current": current,
            "synthetic_only": True,
        },
    )
    return {
        **_metadata(row),
        "verification_id": str(event.id),
        "stored_bytes_match": matches,
        "custody_current": current,
        "verified_by_user_id": str(principal.user_id),
    }
