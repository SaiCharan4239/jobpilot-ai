import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.crypto import EncryptedJSON
from app.models.base import Base, IdMixin, TimestampMixin


class Resume(IdMixin, TimestampMixin, Base):
    __tablename__ = "resumes"
    __table_args__ = (
        Index(
            "uq_resumes_one_primary_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("is_primary"),
        ),
        Index(
            "uq_resumes_one_tailored_per_job",
            "user_id",
            "job_id",
            unique=True,
            postgresql_where=text("is_tailored"),
        ),
        CheckConstraint("NOT (is_primary AND is_tailored)", name="tailored_not_primary"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(120))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    # Made for one job. Never the main resume, and listed apart from the user's own ones.
    is_tailored: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )
    versions: Mapped[list["ResumeVersion"]] = relationship(
        back_populates="resume",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ResumeVersion.version_no",
    )


class ResumeVersion(IdMixin, TimestampMixin, Base):
    """One version of a resume: an uploaded file, an edit, or content tailored to a job."""

    __tablename__ = "resume_versions"
    __table_args__ = (
        UniqueConstraint("resume_id", "version_no"),
        CheckConstraint("source IN ('upload', 'edit', 'tailored')", name="source"),
        CheckConstraint("parse_status IN ('pending', 'done', 'failed')", name="parse_status"),
        CheckConstraint("source <> 'upload' OR storage_key IS NOT NULL", name="upload_has_file"),
    )

    resume_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"))
    version_no: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(10))

    # The user's own version that a tailored one was made from.
    based_on_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="SET NULL"), index=True
    )

    # Original file, for uploads only.
    storage_key: Mapped[str | None] = mapped_column(String(300))
    filename: Mapped[str | None] = mapped_column(String(255))
    content_type: Mapped[str | None] = mapped_column(String(100))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str | None] = mapped_column(String(64))

    # Extraction result. `content` follows schemas.resume.ResumeContent.
    parse_status: Mapped[str] = mapped_column(String(10))
    parser: Mapped[str | None] = mapped_column(String(60))
    parse_error: Mapped[str | None] = mapped_column(String(500))
    warnings: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    content: Mapped[dict | None] = mapped_column(EncryptedJSON)

    resume: Mapped[Resume] = relationship(back_populates="versions")
    based_on: Mapped["ResumeVersion | None"] = relationship(remote_side="ResumeVersion.id")
