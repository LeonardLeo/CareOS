"""Add isolated encrypted recovery evidence copies; no operational EVV changes."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from careos.db.rls import standard_tenant_table

revision = "0015_recovery_evidence"
down_revision = "0014_caregiver_availability"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recovery_evidence",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "agency_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agency.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column(
            "case_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("compliance_exception.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column("artifact_reference", sa.String(80), nullable=False),
        sa.Column("custody_sequence", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("byte_count", sa.Integer(), nullable=False),
        sa.Column("key_version", sa.String(32), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column(
            "uploaded_by_user_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("app_user.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.UniqueConstraint(
            "agency_id", "case_id", "artifact_reference", "custody_sequence",
            name="uq_recovery_evidence_custody",
        ),
    )
    op.create_index("ix_recovery_evidence_agency_id", "recovery_evidence", ["agency_id"])
    for statement in standard_tenant_table("recovery_evidence", append_only=True):
        op.execute(statement)


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("LOCK TABLE recovery_evidence IN ACCESS EXCLUSIVE MODE"))
    populated = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM recovery_evidence)")
    ).scalar_one()
    if populated:
        raise RuntimeError("Downgrade refused: encrypted evidence copies would be lost")
    op.drop_table("recovery_evidence")
