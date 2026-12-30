import uuid
from datetime import date, datetime

from sqlalchemy import (
    ARRAY,
    Boolean,
    CheckConstraint,
    Date,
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


class ApplySettings(IdMixin, TimestampMixin, Base):
    """How far the agent may go by itself. Automatic applying is off until the user turns it on."""

    __tablename__ = "apply_settings"
    __table_args__ = (
        CheckConstraint("min_score BETWEEN 0 AND 100", name="min_score"),
        CheckConstraint("daily_limit BETWEEN 1 AND 200", name="daily_limit"),
        CheckConstraint("company_limit BETWEEN 1 AND 50", name="company_limit"),
        CheckConstraint("visa_rule IN ('confirmed', 'likely', 'any')", name="visa_rule"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    automatic: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    min_score: Mapped[int] = mapped_column(Integer, default=80, server_default="80")
    daily_limit: Mapped[int] = mapped_column(Integer, default=5, server_default="5")
    # Automatic applications to one company in 30 days.
    company_limit: Mapped[int] = mapped_column(Integer, default=3, server_default="3")
    # Where the user may not work yet: only with confirmed sponsorship, also when it is likely, or
    # whatever the posting says.
    visa_rule: Mapped[str] = mapped_column(
        String(10), default="confirmed", server_default="confirmed"
    )
    # Make a resume for each job from the main one, unless one was chosen for the job already.
    tailor: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Tick required statements, such as "I have read the privacy notice", in the user's name.
    accept_statements: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Answer required questions on origin, health and so on with "prefer not to say".
    decline_personal: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Application(IdMixin, TimestampMixin, Base):
    """One application of one user. What was sent stays as it was, whatever changes later."""

    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id"),
        Index("ix_applications_user_id_status", "user_id", "status"),
        Index(
            "ix_applications_working",
            "requested_at",
            postgresql_where=text("status IN ('queued', 'running', 'needs_you')"),
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'needs_info', 'needs_you', 'by_hand', 'unclear', "
            "'submitted', 'failed', 'cancelled')",
            name="status",
        ),
        CheckConstraint("trigger IN ('user', 'automatic', 'manual')", name="trigger"),
        CheckConstraint("confirmed_by IN ('website', 'user')", name="confirmed_by"),
        CheckConstraint(
            "(status = 'submitted') = (submitted_at IS NOT NULL AND confirmed_by IS NOT NULL)",
            name="submitted_is_confirmed",
        ),
        CheckConstraint(
            "stage IN ('applied', 'assessment', 'interview', 'offer', 'rejected', 'withdrawn')",
            name="stage",
        ),
        CheckConstraint("(status = 'submitted') = (stage IS NOT NULL)", name="stage_once_sent"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )
    status: Mapped[str] = mapped_column(String(12), default="queued")
    # `manual` was not sent by JobPilot: the user only keeps track of it here.
    trigger: Mapped[str] = mapped_column(String(10), default="user")
    # How the recruitment goes, once the application was sent.
    stage: Mapped[str | None] = mapped_column(String(12))
    # Copies from the snapshot, for searching and sorting.
    title: Mapped[str] = mapped_column(String(300))
    company: Mapped[str] = mapped_column(String(200))
    countries: Mapped[list[str]] = mapped_column(ARRAY(String))
    # Why the application is where it is, in words for the user.
    message: Mapped[str | None] = mapped_column(String(500))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # The worker renews this while it works. After it, the worker has died.
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set once the user got an email about the present state.
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    url: Mapped[str] = mapped_column(String(1000))
    platform: Mapped[str | None] = mapped_column(String(30))
    snapshot: Mapped[dict] = mapped_column(EncryptedJSON)  # schemas.applying.JobSnapshot
    form: Mapped[dict | None] = mapped_column(EncryptedJSON)  # schemas.applying.Form
    answers: Mapped[dict | None] = mapped_column(EncryptedJSON)  # key to schemas.applying.Answer
    checks: Mapped[list | None] = mapped_column(EncryptedJSON)  # of schemas.applying.Check
    profile_version_no: Mapped[int | None] = mapped_column(Integer)
    resume_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="SET NULL"), index=True
    )
    # The file as it was sent, kept even if the resume is deleted: schemas.applying.StoredFile
    resume_file: Mapped[dict | None] = mapped_column(EncryptedJSON)
    # Stored pictures of the filled form and of the confirmation: {filled, confirmation}
    pictures: Mapped[dict | None] = mapped_column(EncryptedJSON)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_by: Mapped[str | None] = mapped_column(String(10))
    confirmation: Mapped[dict | None] = mapped_column(EncryptedJSON)  # {text, url, reference}
    notes: Mapped[str | None] = mapped_column(EncryptedJSON)
    follow_up_on: Mapped[date | None] = mapped_column(Date, index=True)
    follow_up_note: Mapped[str | None] = mapped_column(EncryptedJSON)
    follow_up_reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApplicationEvent(IdMixin, CreatedMixin, Base):
    """The history of an application. Rows are only added."""

    __tablename__ = "application_events"
    __table_args__ = (
        CheckConstraint("by IN ('agent', 'user')", name="by"),
        Index("ix_application_events_user_id_created_at", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    # A status or a stage, or what else happened, such as `interview_added`.
    kind: Mapped[str] = mapped_column(String(20))
    by: Mapped[str] = mapped_column(String(5))
    # When it happened, if the user says that it was on another day than it was entered.
    happened_on: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(EncryptedJSON)


class Interview(IdMixin, TimestampMixin, Base):
    """An appointment or a deadline that belongs to an application."""

    __tablename__ = "interviews"
    __table_args__ = (
        CheckConstraint("kind IN ('phone', 'video', 'onsite', 'assessment', 'other')", name="kind"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(10))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    minutes: Mapped[int | None] = mapped_column(Integer)
    details: Mapped[dict] = mapped_column(EncryptedJSON)  # {place, people, notes}
    # Reminders go out a day and an hour before. These say which have.
    day_reminder_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hour_reminder_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApplicationAttempt(IdMixin, CreatedMixin, Base):
    """One run of the agent, and exactly what it was about to send."""

    __tablename__ = "application_attempts"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    content: Mapped[dict | None] = mapped_column(EncryptedJSON)  # answers by question, and checks
    # Set and committed before the button is pressed, so that it is never pressed twice.
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(String(12))  # the status it ended with
