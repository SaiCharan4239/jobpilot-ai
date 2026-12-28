import uuid
from datetime import date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.ai.embeddings import DIMENSIONS
from app.core.crypto import EncryptedJSON
from app.models.base import Base, IdMixin, TimestampMixin


class JobAnalysis(IdMixin, TimestampMixin, Base):
    """What a posting asks for. Shared, and made again when the posting changes."""

    __tablename__ = "job_analyses"
    __table_args__ = (CheckConstraint("method IN ('rules', 'claude')", name="method"),)

    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), unique=True
    )
    source_hash: Mapped[str] = mapped_column(String(80))
    method: Mapped[str] = mapped_column(String(10), default="rules")
    # See services.matching.analyze.Requirements
    requirements: Mapped[dict] = mapped_column(JSONB)
    title_embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONS))
    text_embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONS))


class JobMatch(IdMixin, TimestampMixin, Base):
    """How one job fits one user. Scores can be filtered; the explanation is encrypted."""

    __tablename__ = "job_matches"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id"),
        CheckConstraint("score BETWEEN 0 AND 100", name="score"),
        CheckConstraint(
            "eligibility IN ('eligible', 'needs_sponsorship', 'needs_verification', "
            "'not_eligible')",
            name="eligibility",
        ),
        CheckConstraint(
            "sponsorship IN ('confirmed', 'likely', 'unverified', 'unavailable')",
            name="sponsorship",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    profile_version_no: Mapped[int] = mapped_column(Integer)
    # Empty when the posting states too little to compare.
    score: Mapped[int | None] = mapped_column(Integer)
    eligibility: Mapped[str] = mapped_column(String(20))
    sponsorship: Mapped[str] = mapped_column(String(20))
    details: Mapped[dict] = mapped_column(EncryptedJSON)
    # A detailed comparison by Claude, made on request.
    review: Mapped[dict | None] = mapped_column(EncryptedJSON)
    review_status: Mapped[str | None] = mapped_column(String(10))  # pending, done or failed
    review_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set once the user was told about this job, so that it is never announced twice.
    announced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VisaEvidence(IdMixin, Base):
    """One piece of evidence with its source. With a job it is about that job only; without one
    it is about the company, and says nothing certain about any single job."""

    __tablename__ = "visa_evidence"
    __table_args__ = (
        CheckConstraint("confidence IN ('high', 'medium', 'low')", name="confidence"),
        Index("ix_visa_evidence_job_id", "job_id", postgresql_where=text("job_id IS NOT NULL")),
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    country: Mapped[str | None] = mapped_column(String(2))
    signal: Mapped[str] = mapped_column(String(30))
    quote: Mapped[str] = mapped_column(Text)
    source_name: Mapped[str] = mapped_column(String(200))
    source_url: Mapped[str] = mapped_column(String(1000))
    source_date: Mapped[date | None] = mapped_column(Date)
    verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    confidence: Mapped[str] = mapped_column(String(10))


class SponsorRegister(Base):
    """A government list of employers that may sponsor workers."""

    __tablename__ = "sponsor_registers"

    country: Mapped[str] = mapped_column(String(2), primary_key=True)
    published_on: Mapped[date | None] = mapped_column(Date)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    imported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    entries: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(String(300))


class RegisteredSponsor(IdMixin, Base):
    __tablename__ = "registered_sponsors"
    __table_args__ = (
        Index(
            "ix_registered_sponsors_country_name_key",
            "country",
            "name_key",
            postgresql_ops={"name_key": "text_pattern_ops"},
        ),
    )

    country: Mapped[str] = mapped_column(
        ForeignKey("sponsor_registers.country", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(300))
    name_key: Mapped[str] = mapped_column(String(300))
    is_trade_name: Mapped[bool] = mapped_column(Boolean, default=False)
    routes: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
