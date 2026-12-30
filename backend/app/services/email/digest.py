"""What goes into the daily email."""

import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    Application,
    ApplicationEvent,
    CompanySource,
    DiscoveryRun,
    EmailPreferences,
    EmailSchedule,
    Job,
    JobMatch,
    Schedule,
    ShortlistedJob,
    User,
    UserCompany,
    UserPreferences,
)
from app.services.applying.states import KINDS, WAITING, name_of
from app.services.applying.tracking import upcoming
from app.services.automation.times import zone
from app.services.discovery.jobs import arrived_at, matches_preferences, open_jobs_of
from app.services.email.render import card, country, render
from app.services.notifications import STRONG, Found
from app.services.profile import get_profile

TOP = 10
DAY = timedelta(days=1)
TODO = {
    "choose": "choose which resume to use",
    "review": "approve the suggested changes",
    "failed": "the suggestions failed, so ask again",
}


@dataclass(frozen=True)
class Email:
    subject: str
    template: str
    content: dict[str, str]


def _rank(found: Found) -> tuple:
    """Relevance first. Sponsorship moves a job up for someone who needs it there."""
    job, _, match = found
    bonus = 0
    if match.eligibility == "needs_sponsorship":
        bonus = {"confirmed": 15, "likely": 5, "unavailable": -30}.get(match.sponsorship, 0)
    return (-((match.score if match.score is not None else 40) + bonus), job.title_key, str(job.id))


def new_jobs(
    db: Session, user_id: uuid.UUID, since: datetime, until: datetime, min_score: int
) -> list[Found]:
    prefs = db.scalars(select(UserPreferences).where(UserPreferences.user_id == user_id)).one()
    query = open_jobs_of(user_id).where(
        *matches_preferences(prefs),
        JobMatch.eligibility != "not_eligible",
        arrived_at() > since,
        arrived_at() <= until,
    )
    if min_score:
        query = query.where(JobMatch.score >= min_score)
    return sorted(((j, f, m) for j, f, m in db.execute(query)), key=_rank)


def _discovered(db: Session, user_id: uuid.UUID, since: datetime, until: datetime) -> int:
    ids = (
        select(Job.id)
        .join(UserCompany, UserCompany.company_id == Job.company_id)
        .where(
            UserCompany.user_id == user_id,
            Job.duplicate_of_id.is_(None),
            arrived_at() > since,
            arrived_at() <= until,
        )
    )
    return db.scalar(select(func.count()).select_from(ids.subquery())) or 0


def _closed(db: Session, user_id: uuid.UUID, since: datetime, until: datetime) -> list[dict]:
    """Closed postings the user is likely to care about: shortlisted ones, and strong matches."""
    rows = db.execute(
        select(Job.title, UserCompany.name, ShortlistedJob.id)
        .join(UserCompany, UserCompany.company_id == Job.company_id)
        .outerjoin(JobMatch, (JobMatch.job_id == Job.id) & (JobMatch.user_id == user_id))
        .outerjoin(
            ShortlistedJob, (ShortlistedJob.job_id == Job.id) & (ShortlistedJob.user_id == user_id)
        )
        .where(
            UserCompany.user_id == user_id,
            Job.duplicate_of_id.is_(None),
            Job.closed_at > since,
            Job.closed_at <= until,
            ShortlistedJob.id.is_not(None)
            | ((JobMatch.score >= STRONG) & (JobMatch.eligibility != "not_eligible")),
        )
        .order_by(ShortlistedJob.id.is_(None), JobMatch.score.desc().nulls_last(), Job.id)
        .limit(5)
    )
    return [{"title": t, "company": c, "shortlisted": s is not None} for t, c, s in rows]


def _resumes(db: Session, user_id: uuid.UUID) -> list[dict]:
    base = get_settings().frontend_url
    rows = db.execute(
        select(ShortlistedJob.status, Job.id, Job.title, UserCompany.name)
        .join(Job, Job.id == ShortlistedJob.job_id)
        .join(UserCompany, UserCompany.company_id == Job.company_id)
        .where(
            ShortlistedJob.user_id == user_id,
            UserCompany.user_id == user_id,
            Job.closed_at.is_(None),
            ShortlistedJob.status.in_(TODO),
        )
        .order_by((ShortlistedJob.status == "review").desc(), ShortlistedJob.created_at)
        .limit(10)
    )
    return [
        {
            "title": title,
            "company": company,
            "todo": TODO[status],
            "url": f"{base}/jobs/{job_id}" + ("/resume" if status == "review" else ""),
        }
        for status, job_id, title, company in rows
    ]


def _applications(db: Session, user_id: uuid.UUID, since: datetime) -> dict:
    """What was sent since the last summary, and what waits for the user."""
    base = get_settings().frontend_url
    mine = select(Application).where(Application.user_id == user_id)
    sent = db.scalars(
        mine.where(Application.submitted_at > since).order_by(Application.submitted_at).limit(20)
    )
    waiting = db.scalars(
        mine.where(Application.status.in_(WAITING))
        .order_by(Application.updated_at.desc())
        .limit(10)
    )
    return {
        "sent": [{"name": name_of(a), "url": f"{base}/applications/{a.id}"} for a in sent],
        "waiting": [
            {
                "name": name_of(a),
                "message": a.message or "",
                "url": f"{base}/applications/{a.id}",
            }
            for a in waiting
        ],
        "changes": _changes(db, user_id, since),
    }


STAGES = {
    "assessment": "Assessment",
    "interview": "Interview",
    "offer": "Offer",
    "rejected": "Rejected",
    "withdrawn": "Withdrawn",
}


def _changes(db: Session, user_id: uuid.UUID, since: datetime) -> list[dict]:
    """How far applications got since the last summary: the latest change of each."""
    rows = db.execute(
        select(ApplicationEvent.kind, Application)
        .join(Application, Application.id == ApplicationEvent.application_id)
        .where(
            ApplicationEvent.user_id == user_id,
            ApplicationEvent.created_at > since,
            ApplicationEvent.kind.in_(STAGES),
            ApplicationEvent.kind == Application.stage,
        )
        .order_by(ApplicationEvent.created_at.desc())
        .limit(50)
    )
    base = get_settings().frontend_url
    latest = {a.id: (kind, a) for kind, a in reversed(rows.all())}
    return [
        {"name": name_of(a), "stage": STAGES[kind], "url": f"{base}/applications/{a.id}"}
        for kind, a in latest.values()
    ][:20]


def _reminders(db: Session, user_id: uuid.UUID, tz: ZoneInfo) -> list[dict]:
    """Interviews and follow-ups of the next week."""
    base = get_settings().frontend_url
    return [
        {
            "name": f"{item.title} at {item.company}",
            "what": "Follow up" if item.kind == "follow_up" else KINDS[item.kind],
            "when": f"{item.starts_at.astimezone(tz):%a %-d %B, %H:%M}"
            if item.starts_at
            else f"{item.on:%a %-d %B}",
            "url": f"{base}/applications/{item.application_id}",
        }
        for item in upcoming(db, user_id, days=7)
    ]


def _search_status(db: Session, user_id: uuid.UUID, since: datetime) -> str:
    """How the search is doing. It says that all is well only when that is so."""
    sources = db.execute(
        select(UserCompany.name, CompanySource.last_success_at, CompanySource.last_error)
        .join(CompanySource, CompanySource.company_id == UserCompany.company_id)
        .where(UserCompany.user_id == user_id, UserCompany.monitoring)
        .order_by(UserCompany.name)
    ).all()
    if not sources:
        return (
            "JobPilot has no companies to check yet. "
            "Add the companies you want to work for, and the search starts by itself."
        )
    if db.scalar(select(UserPreferences.search_paused).where(UserPreferences.user_id == user_id)):
        return "Your automatic job search is paused. Turn it on again in your job preferences."
    if not db.scalar(
        select(Schedule.id).where(Schedule.user_id == user_id, Schedule.enabled).limit(1)
    ):
        return "No automatic search is switched on. Turn one on under Automation."
    failing = [name for name, _, error in sources if error]
    if failing:
        names = ", ".join(failing[:3]) + (
            f" and {len(failing) - 3} more" if len(failing) > 3 else ""
        )
        return (
            f"The last check of {names} did not work. JobPilot will try again at the next search."
        )
    searched = db.scalar(
        select(func.max(DiscoveryRun.finished_at)).where(
            DiscoveryRun.user_id == user_id, DiscoveryRun.status == "done"
        )
    )
    if searched is None or searched <= since:
        return "No search was completed since your last summary. The next one runs on schedule."
    return "Your JobPilot search is running successfully."


def _top_counts(names: Counter) -> list[tuple[str, int]]:
    return sorted(names.items(), key=lambda item: (-item[1], item[0]))[:10]


def build(db: Session, user_id: uuid.UUID, now: datetime) -> Email:
    s = get_settings()
    user = db.get_one(User, user_id)
    prefs = db.scalars(select(EmailPreferences).where(EmailPreferences.user_id == user_id)).one()
    schedule = db.scalars(select(EmailSchedule).where(EmailSchedule.user_id == user_id)).one()
    # New means: since the last summary that was sent. The first one covers a day.
    since = schedule.covered_until or now - DAY
    found = new_jobs(db, user_id, since, now, prefs.min_score)
    strong = sum((m.score or 0) >= STRONG for _, _, m in found)
    tz = zone(user.timezone)
    status = _search_status(db, user_id, since)
    daily = schedule.frequency == "daily"
    if found:
        n = len(found)
        headline = f"{n} new matching {'job' if n == 1 else 'jobs'}"
        if strong:
            headline += f", {strong} strong"
    else:
        headline = f"No new matching jobs {'today' if daily else 'since your last summary'}"
        if status.endswith("successfully."):
            status += (
                f" No new matching jobs were discovered {'today' if daily else 'in this period'}."
                " We are continuing to monitor your target companies."
            )
    numbers = [
        (_discovered(db, user_id, since, now), "new in total"),
        (len(found), "match your preferences"),
        (strong, "strong matches"),
    ]
    if prefs.include_sponsorship:
        numbers += [
            (sum(m.sponsorship == "confirmed" for _, _, m in found), "state sponsorship"),
            (sum(m.sponsorship == "likely" for _, _, m in found), "registered sponsors"),
        ]
    missing = []
    if prefs.include_profile:
        missing = [
            {"label": m.label, "url": f"{s.frontend_url}/{m.page}"}
            for m in get_profile(db, user_id).completeness.missing
        ]
    start, end = since.astimezone(tz), now.astimezone(tz)
    content = render(
        "digest",
        user_id,
        "digest",
        headline=headline,
        period=f"{start:%-d %B, %H:%M} to {end:%-d %B %Y, %H:%M} ({tz.key})",
        status=status,
        new_relevant=len(found),
        numbers=numbers,
        top=[card(*f) for f in found[:TOP]],
        more=max(0, len(found) - TOP),
        jobs_url=f"{s.frontend_url}/jobs?preferred=true",
        resumes=_resumes(db, user_id) if prefs.include_resumes else [],
        applications=_applications(db, user_id, since)
        if prefs.include_applications
        else {"sent": [], "waiting": [], "changes": []},
        reminders=_reminders(db, user_id, tz) if prefs.include_reminders else [],
        by_company=_top_counts(Counter(f.name for _, f, _ in found)),
        by_country=_top_counts(Counter(country(c) for j, _, _ in found for c in j.countries)),
        closed=_closed(db, user_id, since, now),
        missing=missing,
    )
    return Email(headline, "digest", content)
