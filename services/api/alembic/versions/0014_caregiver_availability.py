"""Record explicitly confirmed caregiver availability intervals.

Revision ID: 0014_caregiver_availability
Revises: 0013_platform_operations
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0014_caregiver_availability"
down_revision = "0013_platform_operations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "caregiver",
        sa.Column(
            "availability_windows",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("caregiver", "availability_windows")
