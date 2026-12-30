"""Applications as the user sees them, and the queue that the agent works through."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.errors import ApiError, not_found
from app.models import (
    Application,
    ApplicationAttempt,
    ApplicationEvent,
    ApplySettings,
    Interview,
    Job,
    JobMatch,
    Resume,
    ResumeVersion,
    SavedAnswer,
    User,
    UserCompany,
)
from app.schemas.applying import (
    Answer,
    AnswerIn,
    ApplicationOut,
    ApplicationSummary,
    Check,
    Confirmation,
    EventOut,
    Form,
    InterviewOut,
    JobSnapshot,
    QuestionOut,
    ResumeUsed,
)
from app.services import audit
from app.services import profile as profiles
from app.services.applying.answers import (
    Known,
    can_save,
    country_name,
    find,
    name_part,
    problem,
    save,
)
from app.services.applying.decide import is_open
from app.services.applying.states import LEASE, WORKING, move, record
from app.services.discovery.jobs import get_job
from app.services.matching.service import load_person
from app.services.notifications import settle
from app.services.storage import get_store

log = logging.getLogger(__name__)
# Each open browser takes a few hundred megabytes.
MOST_RUNNING = 2
MOST_WAITING_FOR_A_PERSON = 3
_CLAIM_LOCK = 7_106_001
# Nothing was sent in these states, so the agent may start again.
AGAIN = ("needs_info", "by_hand", "failed", "cancelled")


# Asking for an application -------------------------------------------------------------------


def _snapshot(job: Job, company: str, match: JobMatch | None) -> dict:
    return JobSnapshot(
        title=job.title,
        company=company,
        locations=job.locations,
        countries=job.countries,
        description=job.description,
        url=job.url,
        score=match.score if match else None,
        eligibility=match.eligibility if match else None,
        sponsorship=match.sponsorship if match else None,
    ).model_dump()


def _has_resume(db: Session, user_id: uuid.UUID) -> bool:
    return bool(db.scalar(select(Resume.id).where(Resume.user_id == user_id, Resume.is_primary)))


def add(
    db: Session, user_id: uuid.UUID, job: Job, follow: UserCompany, match: JobMatch | None,
    trigger: str,
) -> uuid.UUID | None:  # fmt: skip
    """Queue an application for a job. Nothing if there is one already. Does not commit."""
    made = db.scalar(
        insert(Application)
        .values(
            id=uuid.uuid4(),
            user_id=user_id,
            job_id=job.id,
            status="queued",
            trigger=trigger,
            requested_at=datetime.now(UTC),
            url=job.apply_url or job.url,
            platform=job.source.ats,
            snapshot=_snapshot(job, follow.name, match),
            title=job.title,
            company=follow.name,
            countries=job.countries,
        )
        .on_conflict_do_nothing(index_elements=["user_id", "job_id"])
        .returning(Application.id)
    )
    if made:
        by = "agent" if trigger == "automatic" else "user"
        record(db, db.get_one(Application, made), "queued", by)
    return made


def request(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> uuid.UUID:
    """The user wants to apply for a job. Asking twice does not apply twice."""
    job, follow, _ = get_job(db, user_id, job_id)
    have = db.scalar(
        select(Application.id).where(Application.user_id == user_id, Application.job_id == job_id)
    )
    if have is None:
        if job.closed_at:
            raise ApiError(409, "job_closed", "The company took this job down.")
        if not _has_resume(db, user_id):
            raise ApiError(409, "no_resume", "Upload a resume first.")
        match = db.scalar(
            select(JobMatch).where(JobMatch.user_id == user_id, JobMatch.job_id == job_id)
        )
        have = add(db, user_id, job, follow, match, "user")
        if have:
            audit.record(db, "application.requested", user_id, application_id=str(have))
            db.commit()
            return have
        have = db.scalars(
            select(Application.id).where(
                Application.user_id == user_id, Application.job_id == job_id
            )
        ).one()
    app = get(db, user_id, have)
    if app.status in ("failed", "cancelled", "by_hand"):
        retry(db, user_id, have)
    return have


def get(
    db: Session, user_id: uuid.UUID, application_id: uuid.UUID, lock: bool = False
) -> Application:
    query = select(Application).where(
        Application.id == application_id, Application.user_id == user_id
    )
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise not_found("Application")
    return row


def _sent(db: Session, app: Application) -> bool:
    """Whether the button was pressed in the run that is going on."""
    last = db.scalar(
        select(ApplicationAttempt)
        .where(ApplicationAttempt.application_id == app.id)
        .order_by(ApplicationAttempt.created_at.desc())
        .limit(1)
    )
    return bool(last and last.sent_at and last.outcome is None)


def _queue(db: Session, app: Application) -> None:
    move(db, app, "queued", None, "user")
    app.requested_at, app.lease_until, app.checks = datetime.now(UTC), None, None


def retry(db: Session, user_id: uuid.UUID, application_id: uuid.UUID) -> None:
    app = get(db, user_id, application_id, lock=True)
    if app.status not in AGAIN:
        raise ApiError(409, "not_now", "This application cannot be started again now.")
    if app.job_id is None:
        raise ApiError(409, "job_gone", "This job is no longer in JobPilot.")
    _queue(db, app)
    db.commit()


def cancel(db: Session, user_id: uuid.UUID, application_id: uuid.UUID) -> None:
    app = get(db, user_id, application_id, lock=True)
    if app.status not in ("queued", *WORKING, *AGAIN):
        raise ApiError(409, "not_now", "This application was sent already.")
    if app.status in WORKING and _sent(db, app):
        raise ApiError(409, "being_sent", "The application is being sent right now.")
    move(db, app, "cancelled", None, "user")
    app.lease_until = None
    audit.record(db, "application.cancelled", user_id, application_id=str(app.id))
    db.commit()


def report(
    db: Session,
    user_id: uuid.UUID,
    application_id: uuid.UUID,
    sent: bool,
    sent_at: datetime | None = None,
) -> None:
    """The user says what became of it, when only they can know."""
    app = get(db, user_id, application_id, lock=True)
    if app.status not in ("unclear", *AGAIN):
        raise ApiError(409, "not_now", "This application does not wait for that.")
    now = datetime.now(UTC)
    if sent:
        app.submitted_at, app.confirmed_by = sent_at or now, "user"
        move(db, app, "submitted", None, "user")
        settle(db, user_id, f"application:{app.id}:")  # they know
    elif app.status == "unclear":
        move(db, app, "failed", "You said that it did not arrive. You can try again.", "user")
        settle(db, user_id, f"application:{app.id}:")
    audit.record(db, "application.reported", user_id, application_id=str(app.id), sent=sent)
    db.commit()


# Answers -------------------------------------------------------------------------------------


def known_for(db: Session, user: User, countries: list[str]) -> Known:
    person = load_person(db, user.id)
    saved = list(db.scalars(select(SavedAnswer).where(SavedAnswer.user_id == user.id)))
    return Known(
        email=user.email,
        profile=person.document,
        preferences=person.preferences,
        job_countries=countries,
        saved=saved,
    )


def answer(
    db: Session, user: User, application_id: uuid.UUID, wanted: list[AnswerIn]
) -> tuple[bool, bool]:  # fmt: skip
    """Store the user's answers. Returns whether nothing is open any more, so that the agent goes
    on, and whether the profile changed."""
    app = get(db, user.id, application_id, lock=True)
    if app.status != "needs_info" or not app.form:
        raise ApiError(409, "not_now", "This application does not wait for answers.")
    form = Form.model_validate(app.form)
    fields = {f.key: f for f in form.fields()}
    answers = dict(app.answers or {})
    known = known_for(db, user, app.snapshot["countries"])
    name: dict[str, str] = {}
    for item in wanted:
        f = fields.get(item.key)
        if f is None or f.kind == "file":
            raise ApiError(422, "unknown_question", "This question is not on the form.")
        if wrong := problem(f, item.value):
            raise ApiError(422, "invalid_answer", f"{f.label[:100]}: {wrong}")
        answers[f.key] = Answer(value=item.value, source="you").model_dump(mode="json")
        if item.save and can_save(f):
            save(db, user.id, f, item.value, known)
        name |= name_part(f, item.value)
    app.answers = answers
    given = {k: Answer.model_validate(v) for k, v in answers.items()}
    ready = not any(is_open(f, given.get(f.key)) for f in fields.values())
    if ready:
        _queue(db, app)
    changed = False
    if name:
        before, after = profiles.keep_name(db, user.id, name)  # commits all of this
        changed = after != before
        if app.profile_version_no == before:
            app.profile_version_no = after  # written answers stay valid
    db.commit()
    return ready, changed


# Reading -------------------------------------------------------------------------------------


def _open_count(app: Application) -> int:
    if app.status != "needs_info" or not app.form:
        return 0
    given = {k: Answer.model_validate(v) for k, v in (app.answers or {}).items()}
    return sum(is_open(f, given.get(f.key)) for f in Form.model_validate(app.form).fields())


def _summary(app: Application) -> dict:
    return {
        "id": app.id,
        "job_id": app.job_id,
        "title": app.title,
        "company": app.company,
        "locations": app.snapshot["locations"],
        "status": app.status,
        "stage": app.stage,
        "manual": app.trigger == "manual",
        "automatic": app.trigger == "automatic",
        "message": app.message,
        "open_questions": _open_count(app),
        "submitted_at": app.submitted_at,
        "confirmed_by": app.confirmed_by,
        "updated_at": app.updated_at,
    }


def for_job(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> ApplicationSummary | None:
    row = db.scalar(
        select(Application).where(Application.user_id == user_id, Application.job_id == job_id)
    )
    return ApplicationSummary(**_summary(row)) if row else None


def _details(db: Session, user: User, questions: list[QuestionOut]) -> list[tuple[str, str]]:
    """What the user needs to copy when they apply by hand."""
    document = load_person(db, user.id).document
    p, w = document.personal, document.work_authorization
    basics = [
        ("Name", p.full_name),
        ("Email", user.email),
        ("Phone", p.phone),
        ("Location", p.location),
        ("Country", country_name(w.country_of_residence)),
        ("LinkedIn", p.linkedin_url),
        ("GitHub", p.github_url),
        ("Website", p.portfolio_url),
    ]
    out = [(label, value) for label, value in basics if value]
    have = {value for _, value in out}
    for q in questions:
        if q.value in (None, "", [], False, True) or q.open:
            continue
        value = ", ".join(q.value) if isinstance(q.value, list) else str(q.value)
        if value not in have:
            out.append((q.field.label, value))
    return out


def read(db: Session, user: User, application_id: uuid.UUID) -> ApplicationOut:
    app = get(db, user.id, application_id)
    given = {k: Answer.model_validate(v) for k, v in (app.answers or {}).items()}
    waiting = app.status == "needs_info"
    known = known_for(db, user, app.snapshot["countries"]) if waiting else None
    questions = []
    for f in Form.model_validate(app.form or {}).fields():
        a = given.get(f.key) or Answer()
        still_open = waiting and is_open(f, a)
        if known and still_open and f.kind != "checkbox":
            # Known by now, for example from another application. The user sees it before sending.
            found = find(f, known)
            sure = not found.empty() and not found.check and a.source != "you"
            if a.empty() or (sure and found.value != a.value):
                a = found
        questions.append(
            QuestionOut(
                field=f,
                value=a.value,
                source=a.source,
                note=a.note,
                filename=a.file.name if a.file else None,
                open=still_open,
                can_save=can_save(f),
            )
        )
    resume = None
    if app.resume_version_id:
        version = db.get_one(ResumeVersion, app.resume_version_id)
        resume = ResumeUsed(
            resume_id=version.resume_id,
            title=version.resume.title,
            version_no=version.version_no,
            tailored=version.resume.is_tailored,
        )
    job = db.get(Job, app.job_id) if app.job_id else None
    pictures = app.pictures or {}
    return ApplicationOut(
        **_summary(app),
        url=app.url,
        platform=app.platform,
        job=JobSnapshot.model_validate(app.snapshot),
        job_closed=job is None or job.closed_at is not None,
        questions=questions,
        checks=[Check.model_validate(c) for c in app.checks or []],
        resume=resume,
        resume_filename=app.resume_file["name"] if app.resume_file else None,
        confirmation=Confirmation.model_validate(app.confirmation) if app.confirmation else None,
        has_filled_picture="filled" in pictures,
        has_confirmation_picture="confirmation" in pictures,
        notes=app.notes,
        follow_up_on=app.follow_up_on,
        follow_up_note=app.follow_up_note,
        history=history(db, app.id),
        interviews=interviews_of(db, app.id),
        details=_details(db, user, questions) if app.status == "by_hand" else [],
    )


def history(db: Session, application_id: uuid.UUID) -> list[EventOut]:
    rows = db.scalars(
        select(ApplicationEvent)
        .where(ApplicationEvent.application_id == application_id)
        .order_by(ApplicationEvent.created_at.desc())
        .limit(200)
    )
    return [
        EventOut(
            id=e.id, kind=e.kind, by=e.by, at=e.created_at, happened_on=e.happened_on, note=e.note
        )
        for e in rows
    ]


def interviews_of(db: Session, application_id: uuid.UUID) -> list[InterviewOut]:
    rows = db.scalars(
        select(Interview)
        .where(Interview.application_id == application_id)
        .order_by(Interview.starts_at)
    )
    return [
        InterviewOut(id=i.id, kind=i.kind, starts_at=i.starts_at, minutes=i.minutes, **i.details)
        for i in rows
    ]


def picture(db: Session, user_id: uuid.UUID, application_id: uuid.UUID, name: str) -> bytes:
    key = (get(db, user_id, application_id).pictures or {}).get(name)
    if key is None:
        raise not_found("Picture")
    return get_store().load(key)


def sent_resume(
    db: Session, user_id: uuid.UUID, application_id: uuid.UUID
) -> tuple[bytes, str, str]:
    file = get(db, user_id, application_id).resume_file
    if file is None:
        raise not_found("Resume")
    return get_store().load(file["key"]), file["type"], file["name"]


# The queue -----------------------------------------------------------------------------------


def _recover(db: Session, now: datetime) -> None:
    """Applications whose worker died. What may have been sent is never sent again."""
    lost = db.scalars(
        select(Application)
        .where(Application.status.in_(WORKING), Application.lease_until < now)
        .with_for_update(skip_locked=True)
    )
    for app in lost:
        if _sent(db, app):
            message = (
                "JobPilot was interrupted while sending. Look for a confirmation in your email."
            )
            move(db, app, "unclear", message)
        else:
            runs = db.scalar(
                select(func.count()).where(
                    ApplicationAttempt.application_id == app.id,
                    ApplicationAttempt.created_at > now - timedelta(hours=1),
                )
            )
            if (runs or 0) < 3:
                move(db, app, "queued", None)
            else:
                move(db, app, "failed", "JobPilot was interrupted several times. Nothing was sent.")
        app.lease_until = None


def claim(now: datetime | None = None) -> uuid.UUID | None:
    """Take the next application, if a browser is free. Those that a user asked for come first."""
    now = now or datetime.now(UTC)
    with SessionLocal() as db:
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _CLAIM_LOCK})
        _recover(db, now)
        db.flush()
        busy = dict(
            db.execute(
                select(Application.status, func.count())
                .where(Application.status.in_(WORKING))
                .group_by(Application.status)
            ).all()
        )
        app = None
        if (
            busy.get("running", 0) < MOST_RUNNING
            and busy.get("needs_you", 0) < MOST_WAITING_FOR_A_PERSON
        ):
            app = db.scalar(
                select(Application)
                .where(Application.status == "queued")
                .order_by((Application.trigger == "user").desc(), Application.requested_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
        if app:
            move(db, app, "running", None)
            app.lease_until = now + LEASE
        db.commit()
        return app.id if app else None


def is_waiting() -> bool:
    """Whether there is something to claim: queued, or left behind by a worker that died."""
    with SessionLocal() as db:
        return bool(
            db.scalar(
                select(Application.id)
                .where(
                    (Application.status == "queued")
                    | (
                        Application.status.in_(WORKING)
                        & (Application.lease_until < datetime.now(UTC))
                    )
                )
                .limit(1)
            )
        )


# Settings ------------------------------------------------------------------------------------


def settings_of(db: Session, user_id: uuid.UUID, lock: bool = False) -> ApplySettings:
    db.execute(
        insert(ApplySettings)
        .values(id=uuid.uuid4(), user_id=user_id)
        .on_conflict_do_nothing(index_elements=["user_id"])
    )
    query = select(ApplySettings).where(ApplySettings.user_id == user_id)
    return db.scalars(query.with_for_update() if lock else query).one()


def stop_automatic(db: Session, user_id: uuid.UUID) -> None:
    """Take back what the agent has queued by itself. Does not commit."""
    queued = db.scalars(
        select(Application)
        .where(
            Application.user_id == user_id,
            Application.status == "queued",
            Application.trigger == "automatic",
            Application.form.is_(None),  # not those that the user has worked on
        )
        .with_for_update()
    )
    for app in queued:
        move(db, app, "cancelled", None, "user")
