"""Synthetic bytes only: prove isolation, encryption and independent integrity review."""

import base64
import hashlib
import io
import os
import runpy
import uuid
import zipfile

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from careos.config import Settings
from careos.core.audit import AuditAction
from careos.core.errors import ConflictError, NotFoundError
from careos.db.session import tenant_session
from careos.modules.agency.models import Role
from careos.modules.audit.models import AuditLog
from careos.modules.scheduling import evidence_vault
from careos.modules.scheduling.evidence_models import RecoveryEvidence
from tests.conftest import API_ROOT, TenantFixture
from tests.test_correction_review import (
    evv_snapshot,
    make_completed_visit,
    make_reviewer,
    make_source,
)
from tests.test_recovery_integrity import _registration


@pytest.fixture
def synthetic_key(monkeypatch: pytest.MonkeyPatch) -> bytes:
    secret = os.urandom(32)
    monkeypatch.setenv("CAREOS_SYNTHETIC_EVIDENCE_ENABLED", "1")
    monkeypatch.setenv("CAREOS_SYNTHETIC_EVIDENCE_KEY", base64.b64encode(secret).decode())
    return secret


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_no_production_or_staging_activation(
    monkeypatch: pytest.MonkeyPatch, synthetic_key: bytes, environment: str
) -> None:
    settings = Settings(environment=environment)
    monkeypatch.setattr(evidence_vault, "get_settings", lambda: settings)
    with pytest.raises(NotFoundError):
        evidence_vault.key()


def test_no_key_fallback(monkeypatch: pytest.MonkeyPatch, synthetic_key: bytes) -> None:
    monkeypatch.delenv("CAREOS_SYNTHETIC_EVIDENCE_KEY")
    with pytest.raises(ConflictError):
        evidence_vault.key()


def test_authenticated_encryption_binds_metadata(synthetic_key: bytes) -> None:
    content = b"synthetic fixture, not a clinical record"
    row = RecoveryEvidence(
        id=uuid.uuid4(),
        agency_id=uuid.uuid4(),
        case_id=uuid.uuid4(),
        artifact_reference="synthetic",
        custody_sequence=1,
        sha256=hashlib.sha256(content).hexdigest(),
        byte_count=len(content),
        key_version=evidence_vault.KEY_VERSION,
        uploaded_by_user_id=uuid.uuid4(),
    )
    first = evidence_vault.seal(row, content, synthetic_key)
    row.ciphertext = evidence_vault.seal(row, content, synthetic_key)
    assert first != row.ciphertext
    assert content not in row.ciphertext
    assert evidence_vault.check(row, synthetic_key)
    assert not evidence_vault.check(row, os.urandom(32))
    original = row.ciphertext
    row.ciphertext = original[:-1] + bytes([original[-1] ^ 1])
    assert not evidence_vault.check(row, synthetic_key)
    row.ciphertext = original
    row.agency_id = uuid.uuid4()
    assert not evidence_vault.check(row, synthetic_key)


async def test_store_verify_and_preserve_external_review(
    client, tenant_a: TenantFixture, tenant_b: TenantFixture, synthetic_key: bytes
) -> None:
    owner = tenant_a.headers()
    reviewer_id = await make_reviewer(tenant_a)
    reviewer = {"Authorization": f"Bearer {tenant_a.token(Role.clinical_supervisor, reviewer_id)}"}
    visit, evv, _ = await make_completed_visit(tenant_a)
    before = await evv_snapshot(tenant_a, evv)
    case = await make_source(client, owner, visit)
    root = f"/v1/offline-recovery-cases/{case}"
    content = b"opaque synthetic evidence fixture"
    event = {**_registration(), "sha256": hashlib.sha256(content).hexdigest()}
    registered = await client.post(root + "/events", headers=owner, json=event)
    assert registered.status_code == 201, registered.text
    url = root + "/synthetic-evidence"
    params = {"artifact_reference": event["artifact_reference"], "custody_sequence": 1}
    headers = {**owner, "Content-Type": "application/octet-stream"}
    mismatch = await client.post(url, headers=headers, params=params, content=b"wrong")
    assert mismatch.status_code == 409
    oversize = await client.post(
        url, headers=headers, params=params, content=b"x" * (evidence_vault.MAX_BYTES + 1)
    )
    assert oversize.status_code == 422
    foreign = {**tenant_b.headers(), "Content-Type": "application/octet-stream"}
    denied = await client.post(url, headers=foreign, params=params, content=content)
    assert denied.status_code == 404
    denied = await client.post(
        url,
        headers={**tenant_a.headers(Role.scheduler), "Content-Type": "application/octet-stream"},
        params=params,
        content=content,
    )
    assert denied.status_code == 403
    stored = await client.post(url, headers=headers, params=params, content=content)
    assert stored.status_code == 201, stored.text
    metadata = stored.json()
    assert metadata["synthetic_only"] is True
    assert metadata["authenticity_established"] is False
    assert metadata["byte_count"] == len(content)
    assert "ciphertext" not in metadata
    copy_id = uuid.UUID(metadata["copy_id"])
    retry = await client.post(url, headers=headers, params=params, content=content)
    assert retry.json() == metadata
    verify = url + "/" + str(copy_id) + "/verify"
    assert (await client.post(verify, headers=owner)).status_code == 403
    assert (await client.post(verify, headers=tenant_b.headers())).status_code == 404
    verified = await client.post(verify, headers=reviewer)
    assert verified.status_code == 200, verified.text
    assert verified.json()["stored_bytes_match"] is True
    assert verified.json()["custody_current"] is True
    assert verified.json()["authenticity_established"] is False
    view = (await client.get(root + "/integrity", headers=owner)).json()
    assert view["referral_blocked"] is True
    assert view["artifacts"][0]["latest_observation"] is None

    async with tenant_session(tenant_a.agency_id) as session:
        row = await session.get(RecoveryEvidence, copy_id)
        assert row is not None
        assert content not in row.ciphertext
        assert evidence_vault.check(row, synthetic_key)
        entries = list(
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action.in_(
                            [
                                AuditAction.evv_evidence_copy_stored.value,
                                AuditAction.evv_evidence_copy_verified.value,
                            ]
                        )
                    )
                )
            ).scalars()
        )
        assert len(entries) == 2
        assert all("ciphertext" not in (entry.after_state or {}) for entry in entries)
    async with tenant_session(tenant_b.agency_id) as session:
        assert await session.get(RecoveryEvidence, copy_id) is None
    with pytest.raises(DBAPIError):
        async with tenant_session(tenant_a.agency_id) as session:
            await session.execute(
                text("UPDATE recovery_evidence SET byte_count = 0 WHERE id = :id"),
                {"id": copy_id},
            )
    with pytest.raises(DBAPIError):
        async with tenant_session(tenant_a.agency_id) as session:
            await session.execute(
                text("DELETE FROM recovery_evidence WHERE id = :id"), {"id": copy_id}
            )

    transfer = {
        **event,
        "event_reference": str(uuid.uuid4()),
        "kind": "external_transfer_recorded",
        "custodian_reference": "office-02",
        "previous_custodian_reference": "office-01",
    }
    moved = await client.post(root + "/events", headers=owner, json=transfer)
    assert moved.status_code == 201, moved.text
    stale = await client.post(verify, headers=reviewer)
    assert stale.json()["stored_bytes_match"] is True
    assert stale.json()["custody_current"] is False
    outdated = await client.post(url, headers=headers, params=params, content=content)
    assert outdated.status_code == 409
    exported = await client.post(f"/v1/agencies/{tenant_a.agency_id}/export", headers=owner)
    assert exported.status_code == 200, exported.text
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        csv = archive.read("recovery_evidence.csv")
        assert b"ciphertext" not in csv.splitlines()[0]
        assert content not in csv
        assert str(copy_id).encode() in csv
    # Exercise the actual downgrade with a populated table under the migration role.
    migration = runpy.run_path(str(API_ROOT / "alembic/versions/0015_recovery_evidence.py"))

    def downgrade(connection: Connection) -> None:
        with Operations.context(MigrationContext.configure(connection)):
            migration["downgrade"]()

    engine = create_async_engine(os.environ["CAREOS_MIGRATION_DATABASE_URL"])
    try:
        with pytest.raises(RuntimeError, match="encrypted evidence copies would be lost"):
            async with engine.begin() as connection:
                await connection.run_sync(downgrade)
                raise AssertionError("Populated evidence table unexpectedly dropped")
    finally:
        await engine.dispose()
    async with tenant_session(tenant_a.agency_id) as session:
        row = await session.get(RecoveryEvidence, copy_id)
        assert row is not None and evidence_vault.check(row, synthetic_key)
    assert await evv_snapshot(tenant_a, evv) == before


async def test_disabled_upload_rejects_without_reading_file(
    client, tenant_a: TenantFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CAREOS_SYNTHETIC_EVIDENCE_ENABLED", raising=False)
    result = await client.post(
        f"/v1/offline-recovery-cases/{uuid.uuid4()}/synthetic-evidence",
        headers={**tenant_a.headers(), "Content-Type": "application/octet-stream"},
        params={"artifact_reference": "synthetic", "custody_sequence": 1},
        content=b"synthetic",
    )
    assert result.status_code == 404
