"""Opaque encrypted evidence copies, isolated from operational EVV records."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, LargeBinary, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from careos.db.base import Base, PrimaryKeyMixin, TenantMixin


class RecoveryEvidence(Base, PrimaryKeyMixin, TenantMixin):
    __tablename__ = "recovery_evidence"
    __table_args__ = (
        UniqueConstraint(
            "agency_id",
            "case_id",
            "artifact_reference",
            "custody_sequence",
            name="uq_recovery_evidence_custody",
        ),
    )

    case_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("compliance_exception.id", ondelete="RESTRICT")
    )
    artifact_reference: Mapped[str] = mapped_column(String(80))
    custody_sequence: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    byte_count: Mapped[int]
    key_version: Mapped[str] = mapped_column(String(32))
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    uploaded_by_user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("app_user.id", ondelete="RESTRICT")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
