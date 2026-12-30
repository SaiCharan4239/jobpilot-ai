import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedMixin, IdMixin, TimestampMixin


class Company(IdMixin, TimestampMixin, Base):
    """Shared by all users. Created only for a job board that was actually read, and never
    changed by what a user types: their own details are kept in `user_companies`."""

    __tablename__ = "companies"

    name: Mapped[str] = mapped_column(String(200))
    sources: Mapped[list["CompanySource"]] = relationship(back_populates="company")


class CompanySource(IdMixin, TimestampMixin, Base):
    """A job board of a company on one platform."""

    __tablename__ = "company_sources"
    __table_args__ = (UniqueConstraint("ats", "token"),)

    company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    ats: Mapped[str] = mapped_column(String(30))
    # What names the board on its platform. For a company's own website, the address of its list.
    token: Mapped[str] = mapped_column(String(600))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(300))
    # An empty answer after a full one may be a glitch, so jobs close only when it repeats.
    empty_checks: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    company: Mapped[Company] = relationship(back_populates="sources")


class UserCompany(IdMixin, TimestampMixin, Base):
    """A company one user follows, with that user's own details about it."""

    __tablename__ = "user_companies"
    __table_args__ = (
        UniqueConstraint("user_id", "company_id"),
        Index("uq_user_companies_user_id_name", "user_id", text("lower(name)"), unique=True),
        CheckConstraint(
            "status IN ('pending', 'connected', 'choose', 'not_found', 'error')",
            name="status",
        ),
        CheckConstraint("status <> 'connected' OR company_id IS NOT NULL", name="connected"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("companies.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    careers_url: Mapped[str | None] = mapped_column(String(500))
    category: Mapped[str | None] = mapped_column(String(200))
    industry: Mapped[str | None] = mapped_column(String(200))
    country: Mapped[str | None] = mapped_column(String(2))
    monitoring: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    status_message: Mapped[str | None] = mapped_column(String(300))
    # Boards found under this name, when it is not certain which one is meant.
    candidates: Mapped[list[dict]] = mapped_column(JSONB, default=list, server_default="[]")
    company: Mapped[Company | None] = relationship()


class Job(IdMixin, TimestampMixin, Base):
    """A posting, stored once for everyone."""

    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id"),
        Index("ix_jobs_company_id_open", "company_id", postgresql_where=text("closed_at IS NULL")),
        Index("ix_jobs_countries", "countries", postgresql_using="gin"),
    )

    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("company_sources.id", ondelete="CASCADE")
    )
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String(200))
    # The same text posted more than once for the same place points to the one that is shown.
    duplicate_of_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )
    dedupe_key: Mapped[str] = mapped_column(String(64))

    title: Mapped[str] = mapped_column(String(300))
    title_key: Mapped[str] = mapped_column(String(400))
    department: Mapped[str | None] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(1000))
    apply_url: Mapped[str] = mapped_column(String(1000))
    locations: Mapped[list[str]] = mapped_column(ARRAY(String))
    countries: Mapped[list[str]] = mapped_column(ARRAY(String))
    workplace: Mapped[str | None] = mapped_column(String(10))
    employment: Mapped[str | None] = mapped_column(String(20))
    level: Mapped[str | None] = mapped_column(String(20))
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    salary_period: Mapped[str | None] = mapped_column(String(10))

    description: Mapped[str | None] = mapped_column(Text)
    required: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    preferred: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    min_years: Mapped[int | None] = mapped_column(Integer)
    education: Mapped[str | None] = mapped_column(String(300))

    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    last_verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    company: Mapped[Company] = relationship()
    source: Mapped[CompanySource] = relationship()


class JobEvent(IdMixin, CreatedMixin, Base):
    """History of a posting after it was first seen."""

    __tablename__ = "job_events"
    __table_args__ = (CheckConstraint("kind IN ('changed', 'closed', 'reopened')", name="kind"),)

    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    # For changes: field name to the old value.
    details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")


class DiscoveryRun(IdMixin, CreatedMixin, Base):
    """One search for a user, across the companies they follow."""

    __tablename__ = "discovery_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'done', 'failed')", name="status"),
        CheckConstraint("trigger IN ('manual', 'schedule')", name="trigger"),
        Index("ix_discovery_runs_retry", "retry_at", postgresql_where=text("retry_at IS NOT NULL")),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(10), default="running")
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trigger: Mapped[str] = mapped_column(String(10), default="manual", server_default="manual")
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("schedules.id", ondelete="SET NULL"), index=True
    )
    # Companies that failed in an automatic search are tried again at `retry_at`.
    attempt: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    attempt_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Per company: {source, name, new, changed, closed, open, error, skipped}
    results: Mapped[list[dict]] = mapped_column(JSONB, default=list, server_default="[]")
