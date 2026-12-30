"""Keeping track: every application and shortlisted job in one list, and what happens to them."""

import uuid
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import (
    String,
    and_,
    case,
    cast,
    exists,
    func,
    literal,
    null,
    or_,
    select,
    union_all,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

from app.core.errors import ApiError, not_found
from app.models import (
    Application,
    Interview,
    Job,
    JobMatch,
    ShortlistedJob,
    User,
    UserCompany,
)
from app.schemas.applying import (
    InterviewIn,
    JobSnapshot,
    ManualIn,
    StageIn,
    TrackerFilters,
    TrackerPage,
    TrackerRow,
    TrackingIn,
    UpcomingItem,
)
from app.services import audit
from app.services.applying.service import _snapshot, get, report
from app.services.applying.states import WAITING, file_keys, record
from app.services.automation.times import zone
from app.services.discovery.jobs import get_job
from app.services.notifications import settle
from app.services.storage import get_store

OVER = ("rejected", "withdrawn")
MOST_MANUAL = 2000


# The list ------------------------------------------------------------------------------------


def _next_interview(now: datetime):
    return (
        select(func.min(Interview.starts_at))
        .where(Interview.application_id == Application.id, Interview.starts_at > now)
        .correlate(Application)
        .scalar_subquery()
    )


def _rows(user_id: uuid.UUID, now: datetime):
    """Applications, and jobs on the shortlist without one."""
    state = case(
        (Application.stage.is_not(None), Application.stage),
        (Application.status.in_(WAITING), "needs_you"),
        (Application.status == "cancelled", "cancelled"),
        else_="in_progress",
    )
    applications = select(
        Application.id.label("application_id"),
        Application.job_id,
        Application.title,
        Application.company,
        Application.countries,
        cast(state, String).label("state"),
        Application.status,
        Application.message,
        Application.trigger,
        Application.submitted_at,
        Application.updated_at,
        _next_interview(now).label("next_interview_at"),
        Application.follow_up_on,
    ).where(Application.user_id == user_id)
    choice = case(
        (ShortlistedJob.status == "approved", "resume_approved"),
        (ShortlistedJob.status == "choose", "shortlisted"),
        else_="resume_pending",
    )
    empty = Application.__table__.c
    shortlisted = (
        select(
            cast(null(), empty.id.type),
            Job.id,
            Job.title,
            UserCompany.name,
            Job.countries,
            cast(choice, String),
            cast(null(), String),
            cast(null(), String),
            literal("user"),
            cast(null(), empty.submitted_at.type),
            ShortlistedJob.updated_at,
            cast(null(), empty.submitted_at.type),
            cast(null(), empty.follow_up_on.type),
        )
        .join(Job, Job.id == ShortlistedJob.job_id)
        .join(
            UserCompany,
            and_(UserCompany.company_id == Job.company_id, UserCompany.user_id == user_id),
        )
        .where(
            ShortlistedJob.user_id == user_id,
            Job.closed_at.is_(None),
            ~exists().where(Application.user_id == user_id, Application.job_id == Job.id),
        )
    )
    return union_all(applications, shortlisted).subquery()


def tracker(db: Session, user_id: uuid.UUID, f: TrackerFilters) -> TrackerPage:
    t = _rows(user_id, datetime.now(UTC)).c
    where = []
    for word in f.q.split():
        where.append(
            or_(
                t.title.icontains(word, autoescape=True), t.company.icontains(word, autoescape=True)
            )
        )
    if f.country:
        where.append(t.countries.op("&&")(cast(f.country, ARRAY(String))))
    # The counts belong to the other filters, so that each says what choosing it would show.
    counts = {
        state: n
        for state, n in db.execute(select(t.state, func.count()).where(*where).group_by(t.state))
    }
    if f.state:
        where.append(t.state.in_(f.state))
    newest = t.updated_at.desc()
    order = {
        "attention": [
            (t.state == "needs_you").desc(),
            func.coalesce(t.status == "needs_you", False).desc(),  # a page that is open now
            t.next_interview_at.asc().nulls_last(),
            t.state.in_((*OVER, "cancelled")).asc(),
            newest,
        ],
        "newest": [newest],
        "applied": [t.submitted_at.desc().nulls_last(), newest],
        "company": [func.lower(t.company), newest],
        "title": [func.lower(t.title), newest],
    }[f.sort]
    rows = db.execute(
        select(t)
        .where(*where)
        .order_by(*order, t.title, t.application_id, t.job_id)
        .limit(f.page_size)
        .offset((f.page - 1) * f.page_size)
    )
    country = func.unnest(t.countries).label("country")
    return TrackerPage(
        items=[
            TrackerRow(
                **{k: v for k, v in row._mapping.items() if k != "trigger"},
                automatic=row.trigger == "automatic",
                manual=row.trigger == "manual",
            )
            for row in rows
        ],
        total=sum(n for state, n in counts.items() if not f.state or state in f.state),
        counts=counts,
        countries=sorted(db.scalars(select(country).distinct())),
    )


def upcoming(db: Session, user_id: uuid.UUID, days: int = 14) -> list[UpcomingItem]:
    """Interviews and follow-ups of the next days, and follow-ups that are overdue."""
    now = datetime.now(UTC)
    user = db.get_one(User, user_id)
    today = now.astimezone(zone(user.timezone)).date()
    going_on = or_(Application.stage.is_(None), Application.stage.not_in(OVER))
    interviews = db.execute(
        select(Interview, Application)
        .join(Application, Application.id == Interview.application_id)
        .where(
            Interview.user_id == user_id,
            Interview.starts_at > now - timedelta(hours=1),
            Interview.starts_at < now + timedelta(days=days),
            going_on,
        )
        .order_by(Interview.starts_at)
        .limit(20)
    )
    follow_ups = db.scalars(
        select(Application)
        .where(
            Application.user_id == user_id,
            Application.follow_up_on <= today + timedelta(days=days),
            going_on,
        )
        .order_by(Application.follow_up_on)
        .limit(20)
    )
    return [
        *(
            UpcomingItem(
                application_id=a.id, title=a.title, company=a.company, kind=i.kind,
                starts_at=i.starts_at, on=None, note=i.details.get("place"),
            )
            for i, a in interviews
        ),
        *(
            UpcomingItem(
                application_id=a.id, title=a.title, company=a.company, kind="follow_up",
                starts_at=None, on=a.follow_up_on, note=a.follow_up_note,
            )
            for a in follow_ups
        ),
    ]  # fmt: skip


# Changes -------------------------------------------------------------------------------------


def _day(db: Session, user_id: uuid.UUID, day: date) -> datetime:
    """Noon of a day in the user's time zone, or now if that is still to come."""
    tz = zone(db.get_one(User, user_id).timezone)
    now = datetime.now(UTC)
    # By the date line: the user's day can be ahead of the time zone they have chosen here.
    if day > (now + timedelta(hours=14)).date():
        raise ApiError(422, "in_future", "Choose a day that is not in the future.")
    return min(datetime.combine(day, time(12), tz).astimezone(UTC), now)


def add_manual(db: Session, user_id: uuid.UUID, wanted: ManualIn) -> uuid.UUID:
    have = db.scalar(
        select(func.count()).where(Application.user_id == user_id, Application.trigger == "manual")
    )
    if (have or 0) >= MOST_MANUAL:
        raise ApiError(409, "too_many", f"You can add up to {MOST_MANUAL:,} applications by hand.")
    sent_at = _day(db, user_id, wanted.applied_on)
    snapshot = JobSnapshot(
        title=wanted.title, company=wanted.company, countries=wanted.countries,
        locations=[wanted.location] if wanted.location else [], description=None,
        url=wanted.url or "", score=None, eligibility=None, sponsorship=None,
    )  # fmt: skip
    return _sent_by_user(db, user_id, None, snapshot.model_dump(), sent_at, wanted)


def _sent_by_user(
    db: Session, user_id: uuid.UUID, job: Job | None, snapshot: dict, sent_at: datetime,
    wanted: ManualIn | None = None,
) -> uuid.UUID:  # fmt: skip
    app = Application(
        id=uuid.uuid4(),
        user_id=user_id,
        job_id=job.id if job else None,
        status="submitted",
        stage="applied",
        trigger="manual",
        requested_at=sent_at,
        submitted_at=sent_at,
        confirmed_by="user",
        url=(job.apply_url or job.url) if job else snapshot["url"],
        platform=job.source.ats if job else None,
        snapshot=snapshot,
        title=snapshot["title"],
        company=snapshot["company"],
        countries=snapshot["countries"],
        notes=wanted.notes if wanted else None,
        confirmation={"reference": wanted.reference} if wanted and wanted.reference else None,
    )
    db.add(app)
    db.flush()
    record(db, app, "applied", "user", happened_on=sent_at.date())
    if wanted and wanted.stage != "applied":
        app.stage = wanted.stage
        record(db, app, wanted.stage, "user")
    audit.record(db, "application.added", user_id, application_id=str(app.id))
    db.commit()
    return app.id


def applied_by_hand(
    db: Session, user_id: uuid.UUID, job_id: uuid.UUID, applied_on: date
) -> uuid.UUID:
    """The user applied for a job on their own, so the agent must not do it again."""
    job, follow, _ = get_job(db, user_id, job_id)
    sent_at = _day(db, user_id, applied_on)
    app = db.scalar(
        select(Application)
        .where(Application.user_id == user_id, Application.job_id == job_id)
        .with_for_update()
    )
    if app:
        # The agent started, but did not send it.
        report(db, user_id, app.id, True, sent_at)
        return app.id
    match = db.scalar(
        select(JobMatch).where(JobMatch.user_id == user_id, JobMatch.job_id == job_id)
    )
    return _sent_by_user(db, user_id, job, _snapshot(job, follow.name, match), sent_at)


def set_stage(db: Session, user_id: uuid.UUID, application_id: uuid.UUID, wanted: StageIn) -> None:
    app = get(db, user_id, application_id, lock=True)
    if app.stage is None:
        raise ApiError(409, "not_sent", "This application was not sent yet.")
    if wanted.happened_on:
        _day(db, user_id, wanted.happened_on)
    if app.stage == wanted.stage and not wanted.note:
        return
    app.stage = wanted.stage
    app.updated_at = datetime.now(UTC)
    if wanted.stage in OVER:
        app.follow_up_on = app.follow_up_note = None
        _settle_reminders(db, app)
    record(db, app, wanted.stage, "user", wanted.note, wanted.happened_on)
    db.commit()


def change(db: Session, user_id: uuid.UUID, application_id: uuid.UUID, wanted: TrackingIn) -> None:
    app = get(db, user_id, application_id, lock=True)
    named = wanted.model_fields_set
    if "notes" in named:
        app.notes = wanted.notes
    if "reference" in named:
        if app.confirmed_by == "website" and (app.confirmation or {}).get("reference"):
            raise ApiError(409, "from_website", "The reference comes from the website.")
        app.confirmation = (app.confirmation or {}) | {"reference": wanted.reference}
    if "follow_up_on" in named and wanted.follow_up_on != app.follow_up_on:
        app.follow_up_on, app.follow_up_reminded_at = wanted.follow_up_on, None
        settle(db, user_id, f"follow-up:{app.id}:")
        if wanted.follow_up_on is None:
            app.follow_up_note = None
    if "follow_up_note" in named and app.follow_up_on:
        app.follow_up_note = wanted.follow_up_note
    db.commit()


def followed_up(db: Session, user_id: uuid.UUID, application_id: uuid.UUID) -> None:
    app = get(db, user_id, application_id, lock=True)
    if app.follow_up_on is None:
        raise ApiError(409, "none", "No follow-up is planned.")
    record(db, app, "followed_up", "user", app.follow_up_note)
    app.follow_up_on = app.follow_up_note = app.follow_up_reminded_at = None
    settle(db, user_id, f"follow-up:{app.id}:")
    db.commit()


def delete(db: Session, user_id: uuid.UUID, application_id: uuid.UUID) -> None:
    """Only what the user entered. What JobPilot sent has to stay, so it is not sent again."""
    app = get(db, user_id, application_id, lock=True)
    if app.trigger != "manual":
        raise ApiError(409, "not_manual", "Only applications that you added can be deleted.")
    keys = file_keys(app)
    _settle_reminders(db, app)
    db.delete(app)
    audit.record(db, "application.deleted", user_id, application_id=str(application_id))
    db.commit()
    for key in keys:
        get_store().delete(key)


# Interviews ----------------------------------------------------------------------------------


def _settle_reminders(db: Session, app: Application) -> None:
    settle(db, app.user_id, f"follow-up:{app.id}:")
    for row in db.scalars(select(Interview.id).where(Interview.application_id == app.id)):
        settle(db, app.user_id, f"interview:{row}:")


def _write(row: Interview, wanted: InterviewIn) -> None:
    now = datetime.now(UTC)
    if row.starts_at != wanted.starts_at:
        # Nobody needs to be reminded of what they have entered a moment ago.
        row.day_reminder_at = now if wanted.starts_at < now + timedelta(days=1) else None
        row.hour_reminder_at = now if wanted.starts_at < now + timedelta(hours=1) else None
    row.kind, row.starts_at, row.minutes = wanted.kind, wanted.starts_at, wanted.minutes
    row.details = {"place": wanted.place, "people": wanted.people, "notes": wanted.notes}


def add_interview(
    db: Session, user_id: uuid.UUID, application_id: uuid.UUID, wanted: InterviewIn
) -> None:
    app = get(db, user_id, application_id, lock=True)
    if app.stage is None:
        raise ApiError(409, "not_sent", "This application was not sent yet.")
    count = db.scalar(select(func.count()).where(Interview.application_id == app.id))
    if (count or 0) >= 30:
        raise ApiError(409, "too_many", "An application can have up to 30 appointments.")
    row = Interview(id=uuid.uuid4(), user_id=user_id, application_id=app.id)
    _write(row, wanted)
    db.add(row)
    record(db, app, "interview_added", "user")
    # An appointment tells how far the application is.
    reached = "assessment" if wanted.kind == "assessment" else "interview"
    before = ("applied",) if reached == "assessment" else ("applied", "assessment")
    if app.stage in before:
        app.stage = reached
        record(db, app, reached, "user")
    app.updated_at = datetime.now(UTC)
    db.commit()


def _interview(db: Session, user_id: uuid.UUID, interview_id: uuid.UUID) -> Interview:
    row = db.scalar(
        select(Interview)
        .where(Interview.id == interview_id, Interview.user_id == user_id)
        .with_for_update()
    )
    if row is None:
        raise not_found("Appointment")
    return row


def change_interview(
    db: Session, user_id: uuid.UUID, interview_id: uuid.UUID, wanted: InterviewIn
) -> uuid.UUID:
    row = _interview(db, user_id, interview_id)
    if row.starts_at != wanted.starts_at:
        settle(db, user_id, f"interview:{row.id}:")
        record(db, get(db, user_id, row.application_id), "interview_moved", "user")
    _write(row, wanted)
    db.commit()
    return row.application_id


def delete_interview(db: Session, user_id: uuid.UUID, interview_id: uuid.UUID) -> uuid.UUID:
    row = _interview(db, user_id, interview_id)
    application_id = row.application_id
    settle(db, user_id, f"interview:{row.id}:")
    record(db, get(db, user_id, application_id), "interview_removed", "user")
    db.delete(row)
    db.commit()
    return application_id
