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
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(120))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    versions: Mapped[list["ResumeVersion"]] = relationship(
        back_populates="resume",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ResumeVersion.version_no",
    )


class ResumeVersion(IdMixin, TimestampMixin, Base):
    """One version of a resume: an uploaded file, or an edit of the extracted content."""

    __tablename__ = "resume_versions"
    __table_args__ = (
        UniqueConstraint("resume_id", "version_no"),
        CheckConstraint("source IN ('upload', 'edit')", name="source"),
        CheckConstraint("parse_status IN ('pending', 'done', 'failed')", name="parse_status"),
        CheckConstraint("source <> 'upload' OR storage_key IS NOT NULL", name="upload_has_file"),
    )

    resume_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"))
    version_no: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(10))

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
