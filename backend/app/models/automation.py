import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.core.crypto import EncryptedJSON
from app.models.base import Base, CreatedMixin, IdMixin, TimestampMixin

ALL_DAYS = "{0,1,2,3,4,5,6}"
FREQUENCIES = "('daily', 'twice_daily', 'weekly', 'custom')"


class Schedule(IdMixin, TimestampMixin, Base):
    """An automatic search. Times are in the time zone of the user."""

    __tablename__ = "schedules"
    __table_args__ = (
        CheckConstraint(f"frequency IN {FREQUENCIES}", name="frequency"),
        CheckConstraint("cardinality(times) BETWEEN 1 AND 4", name="times"),
        CheckConstraint("cardinality(weekdays) BETWEEN 1 AND 7", name="weekdays"),
        Index("ix_schedules_due", "next_run_at", postgresql_where=text("enabled")),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    frequency: Mapped[str] = mapped_column(String(12))
    times: Mapped[list[str]] = mapped_column(ARRAY(String(5)))  # 07:30
    weekdays: Mapped[list[int]] = mapped_column(ARRAY(Integer))  # 0 is Monday
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # Empty: all monitored companies, and the roles and countries of the job preferences.
    company_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid))
    target_roles: Mapped[list[str]] = mapped_column(ARRAY(String))
    target_countries: Mapped[list[str]] = mapped_column(ARRAY(String(2)))
    min_score: Mapped[int] = mapped_column(Integer, default=70)
    # Empty: worked out at the next opportunity.
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmailPreferences(IdMixin, TimestampMixin, Base):
    __tablename__ = "email_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    digest_enabled: Mapped[bool] = mapped_column(Boolean, server_default="true")
    paused: Mapped[bool] = mapped_column(Boolean, server_default="false")
    min_score: Mapped[int] = mapped_column(Integer, server_default="0")
    include_sponsorship: Mapped[bool] = mapped_column(Boolean, server_default="true")
    include_resumes: Mapped[bool] = mapped_column(Boolean, server_default="true")
    include_profile: Mapped[bool] = mapped_column(Boolean, server_default="true")
    alert_matches: Mapped[bool] = mapped_column(Boolean, server_default="true")
    alert_sponsorship: Mapped[bool] = mapped_column(Boolean, server_default="true")
    alert_resumes: Mapped[bool] = mapped_column(Boolean, server_default="true")
    include_applications: Mapped[bool] = mapped_column(Boolean, server_default="true")
    alert_applications: Mapped[bool] = mapped_column(Boolean, server_default="true")
    include_reminders: Mapped[bool] = mapped_column(Boolean, server_default="true")
    alert_submissions: Mapped[bool] = mapped_column(Boolean, server_default="true")
    alert_reminders: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # Set when the address rejects mail. Nothing more is sent until the user turns it on again.
    undeliverable_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmailSchedule(IdMixin, TimestampMixin, Base):
    """When the next digest is due, and up to which moment earlier ones reported."""

    __tablename__ = "email_schedules"
    __table_args__ = (
        CheckConstraint("frequency IN ('daily', 'weekly', 'custom')", name="frequency"),
        CheckConstraint("cardinality(weekdays) BETWEEN 1 AND 7", name="weekdays"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    frequency: Mapped[str] = mapped_column(String(12), server_default="daily")
    time: Mapped[str] = mapped_column(String(5), server_default="09:00")
    weekdays: Mapped[list[int]] = mapped_column(ARRAY(Integer), server_default=ALL_DAYS)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    # Moves only when a digest was sent, so that a failed one loses nothing.
    covered_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmailDelivery(IdMixin, TimestampMixin, Base):
    """Queue and log in one: every digest and alert, and what became of it."""

    __tablename__ = "email_delivery_logs"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key"),
        CheckConstraint(
            "status IN ('queued', 'sending', 'sent', 'delivered', 'bounced', 'failed', "
            "'cancelled')",
            name="status",
        ),
        CheckConstraint("kind IN ('digest', 'preview', 'alert')", name="kind"),
        Index(
            "ix_email_delivery_logs_due",
            "next_attempt_at",
            postgresql_where=text("status IN ('queued', 'sending')"),
        ),
        Index("ix_email_delivery_logs_user_id_created_at", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(10))
    idempotency_key: Mapped[str] = mapped_column(String(120))
    template: Mapped[str] = mapped_column(String(40))  # name and version of the template
    subject: Mapped[str] = mapped_column(String(200))
    content: Mapped[dict | None] = mapped_column(EncryptedJSON)  # {text, html}; removed later
    status: Mapped[str] = mapped_column(String(10), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    covers_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider: Mapped[str | None] = mapped_column(String(10))
    provider_message_id: Mapped[str | None] = mapped_column(String(100), index=True)
    error: Mapped[str | None] = mapped_column(String(300))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Notification(IdMixin, CreatedMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "dedupe_key"),
        Index("ix_notifications_user_id_created_at", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(String(500), default="")
    link: Mapped[str] = mapped_column(String(200))
    dedupe_key: Mapped[str] = mapped_column(String(120))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
