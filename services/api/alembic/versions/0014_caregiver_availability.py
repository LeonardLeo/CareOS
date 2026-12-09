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
    # Prevent loss of recorded availability even when a downgrade is requested.
    # A populated database needs an independently reviewed recovery/export plan.
    bind = op.get_bind()
    bind.execute(sa.text("LOCK TABLE caregiver IN ACCESS EXCLUSIVE MODE"))
    populated = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM caregiver WHERE availability_windows <> '[]'::jsonb)")
    ).scalar_one()
    if populated:
        raise RuntimeError("Downgrade refused: caregiver availability records would be lost")
    op.drop_column("caregiver", "availability_windows")
