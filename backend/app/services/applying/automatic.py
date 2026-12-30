"""Applying without being asked for each job, within the limits that the user set."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.db import SessionLocal
from app.core.errors import ApiError
from app.models import Application, ApplySettings, Job, JobMatch, UserCompany, UserPreferences
from app.schemas.applying import ApplySettingsIn, ApplySettingsOut
from app.services import audit
from app.services.applying.service import _has_resume, add, settings_of, stop_automatic
from app.services.automation import heartbeat
from app.services.discovery.jobs import matches_preferences, open_jobs_of

log = logging.getLogger(__name__)
LOOK_EVERY = timedelta(minutes=30)
DAY = timedelta(days=1)
MOST_PER_COMPANY = 3  # in 30 days
# These did not become an application, so another job may take their place.
NOT_COUNTED = ("by_hand", "failed", "cancelled")


def _today(db: Session, user_id: uuid.UUID, now: datetime) -> tuple[int, int]:
    """Automatic applications of the last 24 hours: those that count, and all."""
    rows = db.execute(
        select(Application.status, func.count())
        .where(
            Application.user_id == user_id,
            Application.trigger == "automatic",
            Application.created_at > now - DAY,
        )
        .group_by(Application.status)
    )
    counts = dict(rows.all())
    return sum(n for s, n in counts.items() if s not in NOT_COUNTED), sum(counts.values())


def read_settings(db: Session, user_id: uuid.UUID) -> ApplySettingsOut:
    row = settings_of(db, user_id)
    db.commit()
    return ApplySettingsOut(
        **{name: getattr(row, name) for name in ApplySettingsIn.model_fields},
        sent_today=_today(db, user_id, datetime.now(UTC))[0],
        worker_running=heartbeat.is_running(),
    )


def _preferences(db: Session, user_id: uuid.UUID) -> UserPreferences:
    return db.scalars(select(UserPreferences).where(UserPreferences.user_id == user_id)).one()


def write_settings(db: Session, user_id: uuid.UUID, wanted: ApplySettingsIn) -> bool:
    """Returns whether automatic applying was just switched on."""
    row = settings_of(db, user_id, lock=True)
    if wanted.automatic:
        if not _has_resume(db, user_id):
            raise ApiError(409, "no_resume", "Upload a resume first.")
        if not _preferences(db, user_id).target_roles:
            raise ApiError(
                409, "no_roles", "Add the roles you want under Preferences first, so that JobPilot "
                "knows what to apply for."
            )  # fmt: skip
    switched_on = wanted.automatic and not row.automatic
    if row.automatic != wanted.automatic:
        audit.record(db, "application.automatic", user_id, on=wanted.automatic)
        if not wanted.automatic:
            stop_automatic(db, user_id)
    for name, value in wanted.model_dump().items():
        setattr(row, name, value)
    if switched_on:
        row.checked_at = None
    db.commit()
    return switched_on


def apply_for(user_id: uuid.UUID, now: datetime | None = None) -> int:
    """Queue the best new jobs of one user. Returns how many."""
    now = now or datetime.now(UTC)
    with SessionLocal() as db:
        row = db.scalar(
            select(ApplySettings)
            .where(ApplySettings.user_id == user_id, ApplySettings.automatic)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return 0
        row.checked_at = now
        prefs = _preferences(db, user_id)
        if prefs.search_paused or not prefs.target_roles or not _has_resume(db, user_id):
            db.commit()
            return 0
        counted, every = _today(db, user_id, now)
        room = min(row.daily_limit - counted, 3 * row.daily_limit - every)
        if room <= 0:
            db.commit()
            return 0
        other = aliased(Job)
        done_before = (
            exists()
            .where(
                Application.user_id == user_id,
                Application.job_id == other.id,
                or_(
                    other.id == Job.id,
                    and_(
                        other.company_id == Job.company_id,
                        other.title_key == Job.title_key,
                        other.locations == Job.locations,
                    ),
                ),
            )
            .correlate(Job)
        )
        entered = exists().where(
            Application.user_id == user_id,
            Application.job_id.is_(None),
            func.lower(Application.company) == func.lower(UserCompany.name),
            func.lower(Application.title) == func.lower(Job.title),
        )
        found = db.execute(
            open_jobs_of(user_id)
            .where(
                *matches_preferences(prefs),
                JobMatch.score >= row.min_score,
                or_(
                    JobMatch.eligibility == "eligible",
                    and_(
                        JobMatch.eligibility == "needs_sponsorship",
                        JobMatch.sponsorship.in_(("confirmed", "likely")),
                    ),
                ),
                ~done_before,
                ~entered,
            )
            .order_by(JobMatch.score.desc(), Job.first_seen_at.desc(), Job.id)
            .limit(200)
        ).all()
        per_company = dict(
            db.execute(
                select(Job.company_id, func.count())
                .join(Application, Application.job_id == Job.id)
                .where(
                    Application.user_id == user_id,
                    Application.trigger == "automatic",
                    Application.created_at > now - timedelta(days=30),
                    Application.status.not_in(NOT_COUNTED),
                )
                .group_by(Job.company_id)
            ).all()
        )
        queued, seen = 0, set()
        for job, follow, match in found:
            same = (job.company_id, job.title_key, tuple(job.locations))
            if per_company.get(job.company_id, 0) >= MOST_PER_COMPANY or same in seen:
                continue
            if add(db, user_id, job, follow, match, "automatic"):
                queued += 1
                seen.add(same)
                per_company[job.company_id] = per_company.get(job.company_id, 0) + 1
            if queued >= room:
                break
        db.commit()
    if queued:
        log.info("Queued %d automatic applications", queued)
    return queued


def due(now: datetime) -> list[uuid.UUID]:
    with SessionLocal() as db:
        return list(
            db.scalars(
                select(ApplySettings.user_id)
                .where(
                    ApplySettings.automatic,
                    or_(
                        ApplySettings.checked_at.is_(None),
                        ApplySettings.checked_at < now - LOOK_EVERY,
                    ),
                )
                .limit(500)
            )
        )
