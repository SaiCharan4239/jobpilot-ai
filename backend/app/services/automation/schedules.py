"""Automatic searches: what the user set up, and when each is due."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import any_, func, or_, select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.errors import ApiError, not_found
from app.models import (
    EmailPreferences,
    EmailSchedule,
    Schedule,
    User,
    UserCompany,
    UserPreferences,
)
from app.schemas.automation import ScheduleIn
from app.services import audit
from app.services.automation.times import next_occurrence
from app.services.discovery import runs

MAX_SCHEDULES = 5
DEFAULT_SEARCH_TIME = "07:00"  # two hours before the default time of the daily email


def create_defaults(db: Session, user_id: uuid.UUID) -> None:
    """A daily search and a daily email, for every new account."""
    db.add_all(
        [
            Schedule(
                user_id=user_id,
                frequency="daily",
                times=[DEFAULT_SEARCH_TIME],
                weekdays=list(range(7)),
                company_ids=[],
                target_roles=[],
                target_countries=[],
            ),
            EmailPreferences(user_id=user_id),
            EmailSchedule(user_id=user_id),
        ]
    )


def _plan(row: Schedule, timezone: str | None, now: datetime) -> None:
    row.next_run_at = next_occurrence(row.times, row.weekdays, timezone, now)


def plan_digest(row: EmailSchedule, timezone: str | None, now: datetime) -> None:
    row.next_run_at = next_occurrence([row.time], row.weekdays, timezone, now)


def set_timezone(db: Session, user: User, timezone: str) -> None:
    """All times keep their local hour, so every next run is worked out again."""
    user.timezone = timezone
    now = datetime.now(UTC)
    for row in db.scalars(
        select(Schedule).where(Schedule.user_id == user.id).with_for_update()
    ).all():
        _plan(row, timezone, now)
    digest = db.scalars(
        select(EmailSchedule).where(EmailSchedule.user_id == user.id).with_for_update()
    ).one()
    plan_digest(digest, timezone, now)
    db.commit()


def list_schedules(db: Session, user_id: uuid.UUID) -> list[Schedule]:
    return list(
        db.scalars(
            select(Schedule)
            .where(Schedule.user_id == user_id)
            .order_by(Schedule.created_at, Schedule.id)
        )
    )


def _get(db: Session, user_id: uuid.UUID, schedule_id: uuid.UUID) -> Schedule:
    row = db.scalar(
        select(Schedule)
        .where(Schedule.id == schedule_id, Schedule.user_id == user_id)
        .with_for_update()
    )
    if row is None:
        raise not_found("Schedule")
    return row


def _apply(db: Session, user: User, row: Schedule, wanted: ScheduleIn) -> None:
    if wanted.company_ids:
        own = db.scalar(
            select(func.count())
            .select_from(UserCompany)
            .where(UserCompany.user_id == user.id, UserCompany.id.in_(wanted.company_ids))
        )
        if own != len(wanted.company_ids):
            raise ApiError(422, "unknown_company", "Choose from the companies you follow.")
    for key, value in wanted.model_dump().items():
        setattr(row, key, value)
    _plan(row, user.timezone, datetime.now(UTC))


def create(db: Session, user: User, wanted: ScheduleIn) -> Schedule:
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    if len(list_schedules(db, user.id)) >= MAX_SCHEDULES:
        raise ApiError(
            409, "too_many", f"You can have up to {MAX_SCHEDULES} schedules. Delete one first."
        )
    row = Schedule(user_id=user.id)
    _apply(db, user, row, wanted)
    db.add(row)
    audit.record(db, "schedule.created", user.id, frequency=wanted.frequency)
    db.commit()
    return row


def update(db: Session, user: User, schedule_id: uuid.UUID, wanted: ScheduleIn) -> Schedule:
    row = _get(db, user.id, schedule_id)
    _apply(db, user, row, wanted)
    audit.record(db, "schedule.updated", user.id, enabled=wanted.enabled)
    db.commit()
    return row


def delete(db: Session, user_id: uuid.UUID, schedule_id: uuid.UUID) -> None:
    db.delete(_get(db, user_id, schedule_id))
    audit.record(db, "schedule.deleted", user_id)
    db.commit()


def forget_company(db: Session, user_id: uuid.UUID, company_id: uuid.UUID) -> None:
    """After a company is removed. A schedule for that company alone is switched off, because
    an empty list would mean all companies."""
    for row in db.scalars(
        select(Schedule)
        .where(Schedule.user_id == user_id, company_id == any_(Schedule.company_ids))
        .with_for_update()
    ):
        row.company_ids = [c for c in row.company_ids if c != company_id]
        if not row.company_ids:
            row.enabled = False


def claim_due(now: datetime) -> list[uuid.UUID]:
    """Open a search run for every schedule that is due. Returns the runs to execute.

    A schedule that was missed several times, because the server was off, runs once.
    """
    due = or_(Schedule.next_run_at.is_(None), Schedule.next_run_at <= now)
    started = []
    with SessionLocal() as db:
        ids = db.scalars(
            select(Schedule.id)
            .join(User, User.id == Schedule.user_id)
            .where(Schedule.enabled, due, User.email_verified_at.is_not(None))
            .order_by(Schedule.next_run_at)
            .limit(500)
        ).all()
        for schedule_id in ids:
            row = db.scalar(
                select(Schedule)
                .where(Schedule.id == schedule_id, Schedule.enabled, due)
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
            if row is None:
                db.rollback()
                continue
            timezone = db.scalar(select(User.timezone).where(User.id == row.user_id))
            paused = db.scalar(
                select(UserPreferences.search_paused).where(UserPreferences.user_id == row.user_id)
            )
            first_time = row.next_run_at is None
            _plan(row, timezone, now)
            if not first_time and not paused:
                run, is_new = runs.open_run(db, row.user_id, row, now)
                if run and not is_new:
                    # Another search of this user is going on. Try again in a minute.
                    db.rollback()
                    continue
                if run:
                    row.last_run_at = now
                    started.append(run.id)
            db.commit()
    return started
