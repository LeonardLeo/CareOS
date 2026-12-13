"""Exercise the actual downgrade guard against populated synthetic PostgreSQL data."""

import os
import runpy
from datetime import UTC, datetime, timedelta

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from careos.db.session import tenant_session
from careos.modules.credentialing.models import Caregiver
from tests.conftest import API_ROOT, TenantFixture


async def test_populated_availability_refuses_downgrade_without_loss(
    tenant_a: TenantFixture,
) -> None:
    caregiver_id = tenant_a.caregiver_id
    assert caregiver_id is not None
    start = datetime.now(UTC) + timedelta(days=1)
    windows = [
        {
            "start": start.isoformat(),
            "end": (start + timedelta(hours=2)).isoformat(),
            "available": True,
        }
    ]
    async with tenant_session(tenant_a.agency_id) as session:
        caregiver = await session.get(Caregiver, caregiver_id)
        assert caregiver is not None
        caregiver.availability_windows = windows
    migration = runpy.run_path(str(API_ROOT / "alembic/versions/0014_caregiver_availability.py"))

    def downgrade(connection: Connection) -> None:
        with Operations.context(MigrationContext.configure(connection)):
            migration["downgrade"]()

    engine = create_async_engine(os.environ["CAREOS_MIGRATION_DATABASE_URL"])
    try:
        # Even if the guard regresses, the failed assertion rolls back the DDL.
        with pytest.raises(RuntimeError, match="availability records would be lost"):
            async with engine.begin() as connection:
                await connection.run_sync(downgrade)
                raise AssertionError("Populated migration unexpectedly allowed column removal")
    finally:
        await engine.dispose()
    async with tenant_session(tenant_a.agency_id) as session:
        caregiver = await session.get(Caregiver, caregiver_id)
        assert caregiver is not None
        assert caregiver.availability_windows == windows
