"""Remind of interviews and follow-ups in time, once each."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import Application, Interview, User
from app.services.applying.states import KINDS, name_of
from app.services.applying.tracking import OVER
from app.services.automation.times import zone
from app.services.email import queue
from app.services.notifications import notify

DAY, HOUR = timedelta(days=1), timedelta(hours=1)
FOLLOW_UP_FROM = 8  # o'clock, in the user's time zone


@dataclass
class Reminder:
    user_id: uuid.UUID
    key: str
    title: str
    app: Application
    text: str
    valid_for: timedelta


def _interviews(db: Session, now: datetime) -> list[Reminder]:
    rows = db.execute(
        select(Interview, Application, User.timezone)
        .join(Application, Application.id == Interview.application_id)
        .join(User, User.id == Interview.user_id)
        .where(
            Interview.starts_at > now,
            Application.stage.not_in(OVER),
            or_(
                (Interview.starts_at <= now + DAY) & Interview.day_reminder_at.is_(None),
                (Interview.starts_at <= now + HOUR) & Interview.hour_reminder_at.is_(None),
            ),
        )
        .limit(200)
        .with_for_update(of=Interview, skip_locked=True)
    ).all()
    out = []
    for row, app, timezone in rows:
        soon = row.starts_at <= now + HOUR
        row.day_reminder_at = row.day_reminder_at or now
        if soon:
            row.hour_reminder_at = now
        at = row.starts_at.astimezone(zone(timezone))
        text = f"{at:%A, %-d %B at %H:%M %Z}."
        if place := row.details.get("place"):
            text += f" {place}"
        key = f"interview:{row.id}:{'hour' if soon else 'day'}:{int(row.starts_at.timestamp())}"
        title = f"{KINDS[row.kind]} {'soon' if soon else 'coming up'}: {name_of(app)}"
        out.append(Reminder(row.user_id, key, title, app, text, row.starts_at - now))
    return out


def _follow_ups(db: Session, now: datetime) -> list[Reminder]:
    rows = db.execute(
        select(Application, User.timezone)
        .join(User, User.id == Application.user_id)
        .where(
            Application.follow_up_on <= (now + DAY).date(),
            Application.follow_up_reminded_at.is_(None),
            or_(Application.stage.is_(None), Application.stage.not_in(OVER)),
        )
        .limit(500)
        .with_for_update(of=Application, skip_locked=True)
    ).all()
    out = []
    for app, timezone in rows:
        local = now.astimezone(zone(timezone))
        if app.follow_up_on > local.date() or (
            app.follow_up_on == local.date() and local.hour < FOLLOW_UP_FROM
        ):
            continue
        app.follow_up_reminded_at = now
        key = f"follow-up:{app.id}:{app.follow_up_on.isoformat()}"
        text = app.follow_up_note or "You wanted to ask how your application is going."
        out.append(Reminder(app.user_id, key, f"Follow up: {name_of(app)}", app, text, DAY))
    return out


def remind(now: datetime) -> None:
    with SessionLocal() as db:
        for r in [*_interviews(db, now), *_follow_ups(db, now)]:
            link = f"/applications/{r.app.id}"
            notify(db, r.user_id, "reminder", r.key, r.title, link, r.text)
            item = {
                "name": name_of(r.app),
                "message": r.text,
                "url": f"{get_settings().frontend_url}{link}",
            }
            queue.queue_application_email(
                db, r.user_id, "alert_reminders", r.key, r.title, "A reminder from JobPilot.",
                [item], now, r.valid_for,
            )  # fmt: skip
        db.commit()
