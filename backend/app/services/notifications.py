"""In-app notifications, and telling a user about jobs that are new to them."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import (
    Job,
    JobMatch,
    Notification,
    Schedule,
    UserCompany,
    UserPreferences,
)
from app.services.discovery.describe import role_words
from app.services.discovery.jobs import (
    _any_country,
    _title_has,
    arrived_at,
    matches_preferences,
    open_jobs_of,
)

STRONG = 70
NEW_FOR = timedelta(days=7)

Found = tuple[Job, UserCompany, JobMatch]


def notify(
    db: Session, user_id: uuid.UUID, kind: str, key: str, title: str, link: str, body: str = ""
) -> None:
    """Adds a notification once per key. Does not commit."""
    db.execute(
        insert(Notification)
        .values(
            id=uuid.uuid4(),
            user_id=user_id,
            kind=kind,
            dedupe_key=key,
            title=title[:200],
            body=body[:500],
            link=link,
        )
        .on_conflict_do_nothing(index_elements=["user_id", "dedupe_key"])
    )


def settle(db: Session, user_id: uuid.UUID, key: str) -> None:
    """Mark what a notification asked for as done. Does not commit."""
    db.execute(
        update(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.dedupe_key.startswith(key, autoescape=True),
            Notification.read_at.is_(None),
        )
        .values(read_at=datetime.now(UTC))
    )


def list_page(
    db: Session, user_id: uuid.UUID, unread_only: bool, limit: int, offset: int
) -> tuple[list[Notification], int, int]:
    mine = Notification.user_id == user_id
    unread = db.scalar(
        select(func.count()).select_from(Notification).where(mine, Notification.read_at.is_(None))
    )
    query = select(Notification).where(mine)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(
        query.order_by(Notification.created_at.desc(), Notification.id).limit(limit).offset(offset)
    )
    return list(rows), total or 0, unread or 0


def mark_read(db: Session, user_id: uuid.UUID, ids: list[uuid.UUID] | None) -> None:
    query = update(Notification).where(
        Notification.user_id == user_id, Notification.read_at.is_(None)
    )
    if ids is not None:
        query = query.where(Notification.id.in_(ids))
    db.execute(query.values(read_at=datetime.now(UTC)))
    db.commit()


def _name(found: Found) -> str:
    job, follow, _ = found
    return f"{job.title} at {follow.name}"


def announce(
    db: Session, user_id: uuid.UUID, schedule: Schedule | None = None
) -> tuple[list[Found], list[Found]]:
    """Notify about jobs that are new and worth a look. Each job is announced once, ever.

    Returns the strong matches, and the jobs that state sponsorship for someone who needs it.
    Does not commit.
    """
    prefs = db.scalars(select(UserPreferences).where(UserPreferences.user_id == user_id)).one()
    minimum = schedule.min_score if schedule else STRONG
    sponsored = (JobMatch.sponsorship == "confirmed") & (
        JobMatch.eligibility == "needs_sponsorship"
    )
    query = (
        open_jobs_of(user_id)
        .where(
            *matches_preferences(prefs),
            JobMatch.announced_at.is_(None),
            JobMatch.eligibility != "not_eligible",
            # Without a score yet, such as for an empty profile, a job counts only from 0.
            or_(func.coalesce(JobMatch.score, 0) >= minimum, sponsored),
            arrived_at() > datetime.now(UTC) - NEW_FOR,
        )
        .order_by(JobMatch.score.desc().nulls_last(), Job.id)
        .with_for_update(of=JobMatch, skip_locked=True)
    )
    if schedule and schedule.company_ids:
        query = query.where(UserCompany.id.in_(schedule.company_ids))
    if schedule and schedule.target_roles:
        query = query.where(or_(*(_title_has(role_words(r)) for r in schedule.target_roles)))
    if schedule and schedule.target_countries:
        query = query.where(
            or_(_any_country(schedule.target_countries), func.cardinality(Job.countries) == 0)
        )
    found: list[Found] = [(job, follow, match) for job, follow, match in db.execute(query)]
    now = datetime.now(UTC)
    for _, _, match in found:
        match.announced_at = now
    with_visa = [
        f
        for f in found
        if f[2].sponsorship == "confirmed" and f[2].eligibility == "needs_sponsorship"
    ]
    strong = [f for f in found if f not in with_visa]
    for kind, jobs, one, many, link in (
        (
            "sponsorship",
            with_visa,
            "Sponsorship offered",
            "new jobs that state visa sponsorship",
            "/visa",
        ),
        (
            "match",
            strong,
            "New match",
            "new matching jobs",
            f"/jobs?preferred=true&min_score={minimum}",
        ),
    ):
        if len(jobs) == 1:
            job, _, match = jobs[0]
            score = "" if match.score is None else f" ({match.score}% match)"
            title = f"{one}: {_name(jobs[0])}"[: 200 - len(score)] + score
            notify(db, user_id, kind, f"{kind}:{job.id}", title, f"/jobs/{job.id}")
        elif jobs:
            names = "; ".join(_name(f) for f in jobs[:3])
            more = f"; and {len(jobs) - 3} more" if len(jobs) > 3 else ""
            notify(
                db,
                user_id,
                kind,
                f"{kind}:{jobs[0][0].id}",
                f"{len(jobs)} {many}",
                link,
                names[:470] + more,
            )
    return strong, with_visa
