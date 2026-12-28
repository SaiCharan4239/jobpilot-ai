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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.crypto import EncryptedJSON
from app.models.base import Base, CreatedMixin, IdMixin, TimestampMixin


class SavedAnswer(IdMixin, TimestampMixin, Base):
    """The answer bank: an answer the user gave and wants to use again."""

    __tablename__ = "application_answers"
    __table_args__ = (UniqueConstraint("user_id", "key"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # Hash of the topic or the normalised question, and of the countries it holds for.
    key: Mapped[str] = mapped_column(String(64))
    topic: Mapped[str | None] = mapped_column(String(30))
    # Some answers are true for one country only. Country codes joined by commas.
    countries: Mapped[str] = mapped_column(String(100), default="")
    question: Mapped[str] = mapped_column(String(500))
    value: Mapped[dict] = mapped_column(EncryptedJSON)  # {"value": text or list of texts}
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Application(IdMixin, TimestampMixin, Base):
    """One application of one user. What was sent stays as it was, whatever changes later."""

    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id"),
        Index("ix_applications_user_id_status", "user_id", "status"),
        Index(
            "ix_applications_running",
            "requested_at",
            postgresql_where=text("status IN ('preparing', 'submitting', 'needs_you')"),
        ),
        CheckConstraint(
            "status IN ('preparing', 'needs_info', 'ready', 'submitting', 'needs_you', "
            "'unclear', 'submitted', 'failed', 'cancelled')",
            name="status",
        ),
        CheckConstraint("confirmed_by IN ('website', 'user')", name="confirmed_by"),
        CheckConstraint(
            "(status = 'submitted') = (submitted_at IS NOT NULL AND confirmed_by IS NOT NULL)",
            name="submitted_is_confirmed",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )
    status: Mapped[str] = mapped_column(String(12), default="preparing")
    # Why the application is where it is, in words for the user.
    message: Mapped[str | None] = mapped_column(String(500))
    # Raised with every change of the form or an answer.
    revision: Mapped[int] = mapped_column(Integer, default=1)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    url: Mapped[str] = mapped_column(String(1000))
    platform: Mapped[str | None] = mapped_column(String(30))
    form: Mapped[dict] = mapped_column(EncryptedJSON)  # schemas.applying.Form
    answers: Mapped[dict] = mapped_column(EncryptedJSON)  # field key to schemas.applying.Answer
    snapshot: Mapped[dict] = mapped_column(EncryptedJSON)  # schemas.applying.JobSnapshot
    profile_version_no: Mapped[int] = mapped_column(Integer)
    resume_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="SET NULL"), index=True
    )
    # The file as it was approved, kept even if the resume is deleted. {key, name, type, sha256}
    resume_file: Mapped[dict | None] = mapped_column(EncryptedJSON)
    # Stored pictures of the filled form and of the confirmation: {filled, confirmation}
    pictures: Mapped[dict] = mapped_column(EncryptedJSON)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_by: Mapped[str | None] = mapped_column(String(10))
    confirmation: Mapped[dict | None] = mapped_column(EncryptedJSON)  # {text, url, reference}


class ApplicationApproval(IdMixin, CreatedMixin, Base):
    """The user's approval of one exact application. It allows one attempt."""

    __tablename__ = "approvals"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    content_hash: Mapped[str] = mapped_column(String(64))
    content: Mapped[dict] = mapped_column(EncryptedJSON)  # everything that was approved
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set and committed before the button is pressed, so that it is never pressed twice.
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
