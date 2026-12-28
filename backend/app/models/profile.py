import uuid
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.crypto import EncryptedJSON
from app.models.base import Base, CreatedMixin, IdMixin, TimestampMixin


def _string_list() -> Mapped[list[str]]:
    return mapped_column(ARRAY(String), default=list, server_default="{}", nullable=False)


class UserProfile(IdMixin, TimestampMixin, Base):
    """Current profile. `document` is encrypted; see schemas.profile.ProfileDocument."""

    __tablename__ = "user_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    version_no: Mapped[int] = mapped_column(Integer, default=1)
    document: Mapped[dict] = mapped_column(EncryptedJSON)


class UserPreferences(IdMixin, TimestampMixin, Base):
    """Job preferences. Plain columns, because the scheduler will filter on them in SQL."""

    __tablename__ = "user_preferences"
    __table_args__ = (
        CheckConstraint("min_salary IS NULL OR min_salary >= 0", name="min_salary"),
        CheckConstraint(
            "min_salary IS NULL OR salary_currency IS NOT NULL", name="salary_currency"
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    target_companies: Mapped[list[str]] = _string_list()
    target_roles: Mapped[list[str]] = _string_list()
    target_industries: Mapped[list[str]] = _string_list()
    target_countries: Mapped[list[str]] = _string_list()
    target_cities: Mapped[list[str]] = _string_list()
    employment_types: Mapped[list[str]] = _string_list()
    work_modes: Mapped[list[str]] = _string_list()
    experience_level: Mapped[str | None] = mapped_column(String(20))
    min_salary: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    salary_period: Mapped[str] = mapped_column(String(10), default="year", server_default="year")
    open_to_relocation: Mapped[bool | None] = mapped_column(Boolean)
    # Share of each criterion in the match score, in percent. Empty: the standard weights.
    match_weights: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    search_paused: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class UserProfileVersion(IdMixin, CreatedMixin, Base):
    """Immutable snapshot of profile and preferences, written on every change."""

    __tablename__ = "user_profile_versions"
    __table_args__ = (UniqueConstraint("user_id", "version_no"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    version_no: Mapped[int] = mapped_column(Integer)
    document: Mapped[dict] = mapped_column(EncryptedJSON)
    preferences: Mapped[dict] = mapped_column(EncryptedJSON)
    changed_sections: Mapped[list[str]] = mapped_column(JSONB)
