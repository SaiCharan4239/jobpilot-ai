"""Applying without being asked for each job, within the limits that the user set."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, and_, exists, false, func, or_, select, true
from sqlalchemy.orm import Session, aliased

from app.core.db import SessionLocal
from app.core.errors import ApiError, not_found
from app.models import (
    Application,
    ApplySettings,
    Job,
    JobAnalysis,
    JobMatch,
    UserCompany,
    UserPreferences,
)
from app.schemas.applying import ApplySettingsIn, ApplySettingsOut, AutomaticOut
from app.services import audit
from app.services import profile as profiles
from app.services.applying.service import _has_resume, add, settings_of, stop_automatic
from app.services.automation import heartbeat
from app.services.discovery.jobs import open_jobs_of, preference_checks

log = logging.getLogger(__name__)
LOOK_EVERY = timedelta(minutes=30)
DAY = timedelta(days=1)
# These did not become an application, so another job may take their place.
NOT_COUNTED = ("by_hand", "failed", "cancelled")
# Those that wait for the user do not use up the day either.
SET_ASIDE = (*NOT_COUNTED, "needs_info", "needs_you")
# A posting that says one of these is never taken for a likely sponsor.
RULED_OUT = ("requires_citizenship", "requires_clearance", "requires_authorization", "refuses")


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
    return sum(n for s, n in counts.items() if s not in SET_ASIDE), sum(counts.values())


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
    changed = any(getattr(row, name) != value for name, value in wanted.model_dump().items())
    for name, value in wanted.model_dump().items():
        setattr(row, name, value)
    if changed:
        row.checked_at = None  # look again within a minute, with the new limits
    db.commit()
    return switched_on


def _done_before(user_id: uuid.UUID) -> ColumnElement[bool]:
    """Applied to this job, to the same one under another posting, or by hand."""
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
    return or_(done_before, entered)


def _likely_sponsor(db: Session, user_id: uuid.UUID) -> ColumnElement[bool]:
    """The user needs a visa, and only the confirmation of sponsorship is missing.

    A job can also need a check for other reasons, such as citizenship, a clearance, an unclear
    country, or a profile that does not say where the user may work. Those stay out.
    """
    work = profiles.get_profile(db, user_id).profile.work_authorization
    if not work.authorized_countries and work.requires_sponsorship is None:
        return false()
    statements = JobAnalysis.requirements["statements"]
    return and_(
        JobMatch.eligibility == "needs_verification",
        JobMatch.sponsorship == "likely",
        func.cardinality(Job.countries) > 0,
        exists()
        .where(
            JobAnalysis.job_id == Job.id,
            *(~statements.contains([{"signal": signal}]) for signal in RULED_OUT),
        )
        .correlate(Job),
    )


def _checks(
    db: Session, user_id: uuid.UUID, row: ApplySettings, prefs: UserPreferences
) -> dict[str, ColumnElement[bool]]:
    """What a job has to fulfil, by name. Used to choose jobs and to explain why one was skipped."""
    allowed = [
        JobMatch.eligibility == "eligible",
        and_(JobMatch.eligibility == "needs_sponsorship", JobMatch.sponsorship == "confirmed"),
    ]
    if row.visa_rule == "likely":
        allowed.append(_likely_sponsor(db, user_id))
    if row.visa_rule == "any":
        allowed.append(true())
    # With 0 as the lowest score, a job without a score is taken too.
    score = func.coalesce(JobMatch.score, 0) >= row.min_score
    return {
        **preference_checks(prefs),
        "score": score,
        "visa": or_(*allowed),
        "new": ~_done_before(user_id),
    }


def _per_company(db: Session, user_id: uuid.UUID, now: datetime) -> dict[uuid.UUID, int]:
    return dict(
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


def _room(db: Session, user_id: uuid.UUID, row: ApplySettings, now: datetime) -> int:
    counted, every = _today(db, user_id, now)
    return min(row.daily_limit - counted, 3 * row.daily_limit - every)


def _visa_reason(match: JobMatch, likely: bool) -> str:
    if match.eligibility == "not_eligible":
        return "It is not open to you, as far as the posting shows."
    if likely:
        return "You need a visa, and sponsorship is likely but not confirmed."
    if match.sponsorship == "unverified":
        return "It is not clear that you may take this job, and nothing shows sponsorship."
    return "It is not clear from the posting or your profile that you may take this job."


def explain(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> AutomaticOut:
    """Why automatic applying takes a job or not, by the same conditions that choose the jobs."""
    now = datetime.now(UTC)
    followed = select(UserCompany.id).where(
        UserCompany.user_id == user_id, UserCompany.company_id == Job.company_id
    )
    job = db.scalar(select(Job).where(Job.id == job_id, followed.exists()))
    if job is None:
        raise not_found("Job")
    if db.scalar(
        select(Application.id).where(Application.user_id == user_id, Application.job_id == job_id)
    ):
        return AutomaticOut(state="done")
    row = settings_of(db, user_id)
    db.commit()
    if not row.automatic:
        return AutomaticOut(state="off")
    prefs = _preferences(db, user_id)
    account = [
        text
        for missing, text in (
            (prefs.search_paused, "Your job search is paused under Job preferences."),
            (not prefs.target_roles, "You have no target roles under Job preferences."),
            (not _has_resume(db, user_id), "You have no main resume."),
        )
        if missing
    ]
    if account:
        return AutomaticOut(state="blocked", reasons=account)
    checks = _checks(db, user_id, row, prefs)
    likely = _likely_sponsor(db, user_id).label("likely")
    found = db.execute(
        open_jobs_of(user_id)
        .where(Job.id == job_id)
        .add_columns(likely, *(check.label(f"check_{name}") for name, check in checks.items()))
    ).first()
    if found is None:
        text = (
            "It is closed."
            if job.closed_at
            else "The same job is in your list under another posting."
            if job.duplicate_of_id
            else "It has not been compared with your profile yet."
        )
        return AutomaticOut(state="skipped", reasons=[text])
    match: JobMatch = found[2]
    texts = {
        "role": "The title does not contain one of your target roles.",
        "country": "It is not in one of your target countries.",
        "workplace": "Its work mode is not one that you chose.",
        "employment": "Its employment type is not one that you chose.",
        "level": "Its experience level is not the one that you chose.",
        "salary": "It pays below your minimum salary.",
        "score": f"Its match score is below your lowest score of {row.min_score}."
        if match.score is not None
        else "It has no match score, because the posting says too little.",
        "visa": _visa_reason(match, found.likely),
        "new": "You applied to the same job before.",
    }
    failed = [name for name in checks if not getattr(found, f"check_{name}")]
    reasons = [texts[name] for name in failed]
    if _per_company(db, user_id, now).get(job.company_id, 0) >= row.company_limit:
        reasons.append(f"Your limit of {row.company_limit} per company in 30 days is reached.")
    if reasons:
        return AutomaticOut(state="skipped", reasons=reasons, visa="visa" in failed)
    return AutomaticOut(state="next" if _room(db, user_id, row, now) > 0 else "waiting")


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
        room = _room(db, user_id, row, now)
        if room <= 0:
            db.commit()
            return 0
        found = db.execute(
            open_jobs_of(user_id)
            .where(*_checks(db, user_id, row, prefs).values())
            .order_by(JobMatch.score.desc().nulls_last(), Job.first_seen_at.desc(), Job.id)
            .limit(200)
        ).all()
        per_company = _per_company(db, user_id, now)
        queued, seen = 0, set()
        for job, follow, match in found:
            same = (job.company_id, job.title_key, tuple(job.locations))
            if per_company.get(job.company_id, 0) >= row.company_limit or same in seen:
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
