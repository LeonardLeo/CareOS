"""Add the opt-in schedule notice gateway event.

Revision ID: 0015_schedule_notice_event
Revises: 0014_caregiver_availability

PostgreSQL permits adding an enum label without rewriting existing records.
Downgrade retains the inert label; older code must not see rows using it.
"""

from alembic import op
from sqlalchemy import text

revision = "0015_schedule_notice_event"
down_revision = "0014_caregiver_availability"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE webhook_event ADD VALUE IF NOT EXISTS 'caregiver.schedule_changed'")


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(text("LOCK TABLE webhook_subscription, webhook_delivery IN ACCESS EXCLUSIVE MODE"))
    used = bind.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM webhook_delivery "
            "WHERE event::text = 'caregiver.schedule_changed') OR EXISTS ("
            "SELECT 1 FROM webhook_subscription "
            "WHERE events @> '[\"caregiver.schedule_changed\"]'::jsonb)"
        )
    ).scalar_one()
    if used:
        raise RuntimeError("Downgrade refused: schedule notice gateway records exist")
    # Keep the unused enum label. Dropping/recreating the type would rewrite
    # the delivery table and introduces unnecessary data-loss risk.
