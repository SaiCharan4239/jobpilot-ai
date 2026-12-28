import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.crypto import EncryptedJSON
from app.models.base import Base, IdMixin, TimestampMixin


class ShortlistedJob(IdMixin, TimestampMixin, Base):
    """A job the user is interested in, and which resume to use for it.

    `resume_version_id` is set only by the user's approval, and points at one unchangeable version.
    """

    __tablename__ = "shortlisted_jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id"),
        Index("ix_shortlisted_jobs_user_id_status", "user_id", "status"),
        CheckConstraint(
            "status IN ('choose', 'pending', 'failed', 'review', 'approved')", name="status"
        ),
        CheckConstraint("choice IN ('tailor', 'existing', 'preview')", name="choice"),
        CheckConstraint(
            "(status = 'approved') = (resume_version_id IS NOT NULL AND approved_at IS NOT NULL)",
            name="approved_has_version",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(10), default="choose")
    choice: Mapped[str | None] = mapped_column(String(10))
    # Raised with every change of the proposal, so that an approval covers only what was shown.
    revision: Mapped[int] = mapped_column(Integer, default=1)
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The version that the proposal starts from.
    base_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="SET NULL"), index=True
    )
    proposal: Mapped[dict | None] = mapped_column(EncryptedJSON)
    resume_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="CASCADE"), index=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
