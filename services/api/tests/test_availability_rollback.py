"""A populated availability column must survive an attempted downgrade."""

import asyncio
import os
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from careos.db.session import tenant_session
from careos.modules.credentialing.models import Caregiver
from tests.conftest import TenantFixture


async def test_populated_availability_refuses_downgrade(tenant_a: TenantFixture) -> None:
    start = datetime.now(UTC)
    windows = [
        {
            "start": start.isoformat(),
            "end": (start + timedelta(hours=1)).isoformat(),
            "available": True,
        }
    ]
    async with tenant_session(tenant_a.agency_id) as session:
        caregiver = await session.get(Caregiver, tenant_a.caregiver_id)
        assert caregiver is not None
        caregiver.availability_windows = windows

    # Use the disposable database configured by conftest. Never run against a live database.
    assert os.environ["CAREOS_ENVIRONMENT"] == "test"
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "alembic",
        "downgrade",
        "0013_platform_operations",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=30)
    assert process.returncode != 0
    assert b"Downgrade refused: caregiver availability records would be lost" in stdout + stderr

    async with tenant_session(tenant_a.agency_id) as session:
        actual = (
            await session.execute(
                select(Caregiver.availability_windows).where(Caregiver.id == tenant_a.caregiver_id)
            )
        ).scalar_one()
        assert actual == windows
        # Check that the column remains queryable after the failed rollback.
        assert (await session.execute(text("SELECT 1"))).scalar_one() == 1
