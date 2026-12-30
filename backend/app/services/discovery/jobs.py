"""Reading jobs. A user sees only jobs of companies they follow."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, Select, and_, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.errors import not_found
from app.models import (
    Application,
    Job,
    JobEvent,
    JobMatch,
    ShortlistedJob,
    User,
    UserCompany,
    UserPreferences,
    UserProfile,
)
from app.schemas.discovery import JobFilters
from app.services.automation.times import zone
from app.services.discovery.describe import role_words, title_key


def _visible(user_id: uuid.UUID) -> Select:
    return (
        select(Job, UserCompany, JobMatch, ShortlistedJob.status, _application_state())
        .join(UserCompany, UserCompany.company_id == Job.company_id)
        .outerjoin(JobMatch, and_(JobMatch.job_id == Job.id, JobMatch.user_id == user_id))
        .outerjoin(
            ShortlistedJob,
            and_(ShortlistedJob.job_id == Job.id, ShortlistedJob.user_id == user_id),
        )
        .outerjoin(Application, and_(Application.job_id == Job.id, Application.user_id == user_id))
        .where(UserCompany.user_id == user_id)
    )


def _application_state() -> ColumnElement[str | None]:
    """The stage once it was sent, and before that what the agent does."""
    return func.coalesce(Application.stage, Application.status)


def application_state_of(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> str | None:
    return db.scalar(
        select(_application_state()).where(
            Application.user_id == user_id, Application.job_id == job_id
        )
    )


def open_jobs_of(user_id: uuid.UUID) -> Select:
    """Open jobs with the company as the user follows it, and the match."""
    return (
        select(Job, UserCompany, JobMatch)
        .join(UserCompany, UserCompany.company_id == Job.company_id)
        .join(JobMatch, and_(JobMatch.job_id == Job.id, JobMatch.user_id == user_id))
        .where(
            UserCompany.user_id == user_id, Job.closed_at.is_(None), Job.duplicate_of_id.is_(None)
        )
    )


def arrived_at() -> ColumnElement[datetime]:
    """When a job became visible to the user: found, or its company followed, if that was later."""
    return func.greatest(Job.first_seen_at, UserCompany.created_at)


def _any_country(codes: list[str]) -> ColumnElement[bool]:
    return Job.countries.overlap(codes)


def _title_has(words: list[str]) -> ColumnElement[bool]:
    return and_(*(Job.title_key.contains(f" {word} ", autoescape=True) for word in words))


def preference_checks(prefs: UserPreferences) -> dict[str, ColumnElement[bool]]:
    """Conditions from the user's preferences, each with a name.

    A posting that does not state something is kept: only a stated mismatch rules it out.
    """
    out: dict[str, ColumnElement[bool]] = {}
    if prefs.target_roles:
        out["role"] = or_(*(_title_has(role_words(r)) for r in prefs.target_roles))
    if prefs.target_countries:
        out["country"] = or_(
            _any_country(prefs.target_countries), func.cardinality(Job.countries) == 0
        )
    if prefs.work_modes:
        out["workplace"] = or_(Job.workplace.in_(prefs.work_modes), Job.workplace.is_(None))
    if prefs.employment_types:
        out["employment"] = or_(
            Job.employment.in_(prefs.employment_types), Job.employment.is_(None)
        )
    if prefs.experience_level:
        out["level"] = or_(Job.level == prefs.experience_level, Job.level.is_(None))
    if prefs.min_salary and prefs.salary_currency:
        # Salaries are compared only when both are in the same currency and period.
        out["salary"] = or_(
            Job.salary_max.is_(None),
            Job.salary_currency != prefs.salary_currency,
            Job.salary_period != prefs.salary_period,
            Job.salary_max >= prefs.min_salary,
        )
    return out


def matches_preferences(prefs: UserPreferences) -> list[ColumnElement[bool]]:
    return list(preference_checks(prefs).values())


def _conditions(db: Session, user_id: uuid.UUID, f: JobFilters) -> list[ColumnElement[bool]]:
    out: list[ColumnElement[bool]] = [Job.duplicate_of_id.is_(None)]
    out.append(Job.closed_at.is_not(None) if f.status == "closed" else Job.closed_at.is_(None))
    if f.preferred:
        prefs = db.scalars(select(UserPreferences).where(UserPreferences.user_id == user_id)).one()
        out += matches_preferences(prefs)
    if f.q:
        out += [
            or_(
                Job.title_key.contains(word, autoescape=True),
                Job.department.icontains(word, autoescape=True),
                UserCompany.name.icontains(word, autoescape=True),
                func.array_to_string(Job.locations, " ").icontains(word, autoescape=True),
            )
            for word in title_key(f.q).split()
        ]
    if f.company:
        out.append(UserCompany.id == f.company)
    if f.country:
        out.append(_any_country(f.country))
    if f.workplace:
        out.append(Job.workplace.in_(f.workplace))
    if f.employment:
        out.append(Job.employment.in_(f.employment))
    if f.level:
        out.append(Job.level.in_(f.level))
    if f.shortlisted:
        out.append(ShortlistedJob.id.is_not(None))
    if f.application == "sent":
        out.append(Application.stage.is_not(None))
    elif f.application == "not_sent":
        out.append(Application.stage.is_(None))
    if f.with_salary:
        out.append(or_(Job.salary_min.is_not(None), Job.salary_max.is_not(None)))
    if f.min_score is not None:
        out.append(JobMatch.score >= f.min_score)
    if f.eligibility:
        out.append(JobMatch.eligibility.in_(f.eligibility))
    if f.sponsorship:
        out.append(JobMatch.sponsorship.in_(f.sponsorship))
    if f.posted_within_days:
        since = datetime.now(UTC) - timedelta(days=f.posted_within_days)
        out.append(func.coalesce(Job.posted_at, Job.first_seen_at) >= since)
    return out


def search(
    db: Session, user_id: uuid.UUID, f: JobFilters
) -> tuple[list[tuple[Job, UserCompany, JobMatch | None, str | None, str | None]], int]:
    query = _visible(user_id).where(*_conditions(db, user_id, f))
    ids = query.with_only_columns(Job.id).subquery()
    total = db.scalar(select(func.count()).select_from(ids)) or 0
    date = func.coalesce(Job.posted_at, Job.first_seen_at)
    order = {
        "match": [
            # Jobs that are not open to the person come last, whatever their score.
            (JobMatch.eligibility == "not_eligible").asc().nulls_first(),
            JobMatch.score.desc().nulls_last(),
            date.desc(),
        ],
        "newest": [date.desc()],
        "company": [func.lower(UserCompany.name), date.desc()],
        "title": [Job.title_key],
    }[f.sort]
    rows = db.execute(
        query.order_by(*order, Job.id).limit(f.page_size).offset((f.page - 1) * f.page_size)
    )
    return list(rows), total


def available_countries(db: Session, user_id: uuid.UUID) -> list[str]:
    """Countries that occur in the user's open jobs, for the filter."""
    country = func.unnest(Job.countries).label("country")
    return list(
        db.scalars(
            select(country)
            .join(UserCompany, UserCompany.company_id == Job.company_id)
            .where(UserCompany.user_id == user_id, Job.closed_at.is_(None))
            .distinct()
        )
    )


def summary(db: Session, user_id: uuid.UUID) -> dict[str, int]:
    base = JobFilters()
    week = datetime.now(UTC) - timedelta(days=7)

    def count(*extra: ColumnElement[bool], filters: JobFilters = base) -> int:
        query = _visible(user_id).where(*_conditions(db, user_id, filters), *extra)
        ids = query.with_only_columns(Job.id).subquery()
        return db.scalar(select(func.count()).select_from(ids)) or 0

    version = db.scalar(select(UserProfile.version_no).where(UserProfile.user_id == user_id))
    preferred = base.model_copy(update={"preferred": True})
    timezone = db.scalar(select(User.timezone).where(User.id == user_id))
    midnight = datetime.now(zone(timezone)).replace(hour=0, minute=0, second=0, microsecond=0)
    ever = select(func.count()).select_from(
        _visible(user_id).where(Job.duplicate_of_id.is_(None)).with_only_columns(Job.id).subquery()
    )
    return {
        "found_ever": db.scalar(ever) or 0,
        "found_today": count(arrived_at() >= midnight),
        "open_jobs": count(),
        "matching": count(filters=preferred),
        "matching_this_week": count(
            func.coalesce(Job.posted_at, Job.first_seen_at) >= week, filters=preferred
        ),
        "strong_matches": count(JobMatch.score >= 70, JobMatch.eligibility != "not_eligible"),
        "confirmed_sponsorship": count(JobMatch.sponsorship == "confirmed"),
        "likely_sponsorship": count(JobMatch.sponsorship == "likely"),
        "unscored": count(func.coalesce(JobMatch.profile_version_no, 0) != version),
    }


def get_job(
    db: Session, user_id: uuid.UUID, job_id: uuid.UUID
) -> tuple[Job, UserCompany, list[JobEvent]]:
    row = db.execute(
        _visible(user_id).where(Job.id == job_id).options(joinedload(Job.source))
    ).first()
    if row is None:
        raise not_found("Job")
    events = db.scalars(
        select(JobEvent)
        .where(JobEvent.job_id == job_id)
        .order_by(JobEvent.created_at.desc())
        .limit(50)
    )
    return row[0], row[1], list(events)
