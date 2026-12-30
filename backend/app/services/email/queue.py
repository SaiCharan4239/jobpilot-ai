"""Digests and alerts: queue them, send each once, and record what became of it."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.errors import ApiError
from app.models import (
    Application,
    DiscoveryRun,
    EmailDelivery,
    EmailPreferences,
    EmailSchedule,
    Job,
    ShortlistedJob,
    User,
)
from app.services.applying import live
from app.services.applying.states import WAITING, name_of
from app.services.automation.schedules import plan_digest
from app.services.discovery.runs import RUN_LOST_AFTER
from app.services.email import digest
from app.services.email.digest import Email
from app.services.email.providers import EmailError, deliver
from app.services.email.render import VERSION, card, render
from app.services.email.unsubscribe import headers
from app.services.notifications import Found, notify

log = logging.getLogger(__name__)
# Waiting time before the second, third, ... attempt.
BACKOFF = [timedelta(minutes=m) for m in (1, 5, 30, 120)]
LEASE = timedelta(minutes=10)  # a sender that is silent for longer has died
MAX_CARDS = 10
OPEN = ("queued", "sending")


def _queue(
    db: Session,
    user_id: uuid.UUID,
    kind: str,
    key: str,
    now: datetime,
    valid_for: timedelta,
    email: Email | None = None,
) -> uuid.UUID | None:
    """Returns nothing if an email with this key exists already. Does not commit."""
    return db.scalar(
        insert(EmailDelivery)
        .values(
            id=uuid.uuid4(),
            user_id=user_id,
            kind=kind,
            idempotency_key=key,
            template=f"{email.template if email else 'digest'}/{VERSION}",
            subject=email.subject[:200] if email else "Summary",
            content=email.content if email else None,
            status="queued",
            next_attempt_at=now,
            expires_at=now + valid_for,
        )
        .on_conflict_do_nothing(index_elements=["user_id", "idempotency_key"])
        .returning(EmailDelivery.id)
    )


def queue_due_digests(now: datetime) -> None:
    due = or_(EmailSchedule.next_run_at.is_(None), EmailSchedule.next_run_at <= now)
    with SessionLocal() as db:
        # A search that is going on finishes first, so that the digest contains its jobs.
        searching = exists().where(
            DiscoveryRun.user_id == EmailSchedule.user_id,
            DiscoveryRun.status == "running",
            DiscoveryRun.attempt_started_at > now - RUN_LOST_AFTER,
        )
        ids = db.scalars(
            select(EmailSchedule.id)
            .join(User, User.id == EmailSchedule.user_id)
            .where(due, ~searching, User.email_verified_at.is_not(None))
            .limit(500)
        ).all()
        for schedule_id in ids:
            row = db.scalar(
                select(EmailSchedule)
                .where(EmailSchedule.id == schedule_id, due)
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
            if row is None:
                db.rollback()
                continue
            planned = row.next_run_at
            timezone = db.scalar(select(User.timezone).where(User.id == row.user_id))
            plan_digest(row, timezone, now)
            prefs = _preferences(db, row.user_id)
            if planned and _wanted(prefs, "digest"):
                # One that is still waiting would report the same things.
                db.execute(
                    update(EmailDelivery)
                    .where(
                        EmailDelivery.user_id == row.user_id,
                        EmailDelivery.kind == "digest",
                        EmailDelivery.status == "queued",
                    )
                    .values(status="cancelled", error="Replaced by a newer summary.")
                )
                _queue(
                    db,
                    row.user_id,
                    "digest",
                    f"digest:{planned.astimezone(UTC).isoformat()}",
                    now,
                    timedelta(hours=20),
                )
            db.commit()


def queue_preview(db: Session, user_id: uuid.UUID) -> uuid.UUID | None:
    """The user asks for the summary as it would be now. The next regular one is not affected."""
    if _preferences(db, user_id).undeliverable_at:
        raise ApiError(409, "undeliverable", "Your address rejected an email. Confirm it first.")
    now = datetime.now(UTC)
    key = f"preview:{uuid.uuid4()}"
    delivery_id = _queue(db, user_id, "preview", key, now, timedelta(hours=1))
    db.commit()
    return delivery_id


def queue_job_alert(
    db: Session, user_id: uuid.UUID, strong: list[Found], sponsored: list[Found]
) -> None:
    """One email for all jobs that a search brought. Does not commit."""
    prefs = _preferences(db, user_id)
    jobs = [
        *(sponsored if prefs.alert_sponsorship else []),
        *(strong if prefs.alert_matches else []),
    ]
    if not jobs or not _wanted(prefs, "alert"):
        return
    first, follow, match = jobs[0]
    if len(jobs) == 1:
        headline = f"New match: {first.title} at {follow.name}"
        intro = "Your automatic search just found this job."
    else:
        headline = f"{len(jobs)} new jobs worth a look"
        intro = "Your automatic search just found these jobs, best ones first."
    base = get_settings().frontend_url
    content = render(
        "jobs_alert",
        user_id,
        "alerts",
        headline=headline,
        intro=intro,
        jobs=[card(*f) for f in jobs[:MAX_CARDS]],
        more=max(0, len(jobs) - MAX_CARDS),
        jobs_url=f"{base}/jobs?preferred=true",
    )
    now = datetime.now(UTC)
    email = Email(headline, "jobs_alert", content)
    _queue(db, user_id, "alert", f"jobs:{first.id}", now, timedelta(hours=24), email)


def queue_resume_alerts(now: datetime) -> None:
    """Remind of suggestions that still wait after ten minutes, when the user has moved on."""
    with SessionLocal() as db:
        rows = db.execute(
            select(ShortlistedJob, Job)
            .join(Job, Job.id == ShortlistedJob.job_id)
            .where(
                ShortlistedJob.status == "review",
                ShortlistedJob.updated_at < now - timedelta(minutes=10),
                ShortlistedJob.updated_at > now - timedelta(days=2),
                Job.closed_at.is_(None),
                ~exists().where(
                    EmailDelivery.user_id == ShortlistedJob.user_id,
                    EmailDelivery.idempotency_key.startswith("resume:"),
                    EmailDelivery.idempotency_key.contains(
                        ShortlistedJob.id.cast(EmailDelivery.idempotency_key.type)
                    ),
                    EmailDelivery.created_at >= ShortlistedJob.requested_at,
                ),
            )
            .limit(200)
        ).all()
        for row, job in rows:
            prefs = _preferences(db, row.user_id)
            if not prefs.alert_resumes or not _wanted(prefs, "alert"):
                continue
            headline = f"Resume ready for your approval: {job.title}"
            content = render(
                "resume_alert",
                row.user_id,
                "alerts",
                headline=headline,
                intro="JobPilot suggests changes to your resume for this job. "
                "Approve or change them here.",
                url=f"{get_settings().frontend_url}/jobs/{job.id}/resume",
            )
            asked = row.requested_at or row.created_at
            key = f"resume:{row.id}:{int(asked.timestamp())}"
            email = Email(headline, "resume_alert", content)
            _queue(db, row.user_id, "alert", key, now, timedelta(hours=24), email)
        db.commit()


def queue_application_email(
    db: Session,
    user_id: uuid.UUID,
    wish: str,
    key: str,
    headline: str,
    intro: str,
    items: list[dict],
    now: datetime,
    valid_for: timedelta,
) -> None:
    """An email about applications, if the user wants this kind of it. Does not commit."""
    prefs = _preferences(db, user_id)
    if not getattr(prefs, wish) or not _wanted(prefs, "alert"):
        return
    content = render(
        "application_alert",
        user_id,
        "alerts",
        headline=headline,
        intro=intro,
        applications=items[:MAX_CARDS],
        url=f"{get_settings().frontend_url}/applications",
    )
    email = Email(headline, "application_alert", content)
    _queue(db, user_id, "alert", key, now, valid_for, email)


def queue_application_alerts(now: datetime) -> None:
    """Applications that wait for the user, and those that were sent.

    One email for each user and kind. A page that is open for the user does not wait long, so
    that goes out at once. The rest is collected for five minutes.
    """
    with SessionLocal() as db:
        rows = db.scalars(
            select(Application)
            .where(
                or_(
                    Application.status.in_(WAITING),
                    (Application.status == "submitted") & (Application.confirmed_by == "website"),
                ),
                Application.alerted_at.is_(None),
                # What the agent set aside while applying by itself is in the daily summary.
                or_(
                    Application.trigger != "automatic",
                    Application.status.in_(("needs_you", "submitted")),
                ),
                Application.updated_at > now - timedelta(days=2),
                or_(
                    Application.status == "needs_you",
                    Application.updated_at < now - timedelta(minutes=5),
                ),
            )
            .order_by((Application.status == "needs_you").desc(), Application.updated_at)
            .limit(200)
            .with_for_update(skip_locked=True)
        ).all()
        groups: dict[tuple[uuid.UUID, bool], list[Application]] = {}
        for row in rows:
            row.alerted_at = now
            groups.setdefault((row.user_id, row.status == "submitted"), []).append(row)
        for (user_id, sent), found in groups.items():
            first, alone = found[0], len(found) == 1
            urgent = first.status == "needs_you"
            if sent:
                headline = (
                    f"Application sent: {name_of(first)}"
                    if alone
                    else f"{len(found)} applications sent"
                )
                intro = "The website confirmed it." if alone else "The websites confirmed them."
            else:
                if urgent:
                    code = live.wants_code(first.id)
                    what = "Enter a code" if code else "The website wants to see a person"
                    headline = f"{what}: {name_of(first)}"
                elif alone:
                    headline = f"Your application needs you: {name_of(first)}"
                else:
                    headline = f"{len(found)} applications need you"
                intro = f"JobPilot could not finish {'this' if alone else 'these'} alone."
            items = [
                {
                    "name": name_of(a),
                    "message": ((a.confirmation or {}).get("text") if sent else a.message) or "",
                    "url": f"{get_settings().frontend_url}/applications/{a.id}",
                }
                for a in found
            ]
            valid = timedelta(minutes=get_settings().browser_wait_minutes if urgent else 24 * 60)
            key = f"application:{first.id}:{int(first.updated_at.timestamp())}"
            wish = "alert_submissions" if sent else "alert_applications"
            queue_application_email(db, user_id, wish, key, headline, intro, items, now, valid)
        db.commit()


def _preferences(db: Session, user_id: uuid.UUID) -> EmailPreferences:
    return db.scalars(select(EmailPreferences).where(EmailPreferences.user_id == user_id)).one()


def _wanted(prefs: EmailPreferences, kind: str) -> bool:
    if prefs.undeliverable_at:
        return False
    if kind == "preview":
        return True
    if kind == "digest":
        return prefs.digest_enabled and not prefs.paused
    alerts = (
        prefs.alert_matches,
        prefs.alert_sponsorship,
        prefs.alert_resumes,
        prefs.alert_applications,
        prefs.alert_submissions,
        prefs.alert_reminders,
    )
    return any(alerts) and not prefs.paused


def due_deliveries(now: datetime) -> list[uuid.UUID]:
    with SessionLocal() as db:
        return list(
            db.scalars(
                select(EmailDelivery.id)
                .where(EmailDelivery.status.in_(OPEN), EmailDelivery.next_attempt_at <= now)
                .order_by(EmailDelivery.next_attempt_at)
                .limit(500)
            )
        )


def _claim(db: Session, delivery_id: uuid.UUID, now: datetime) -> EmailDelivery | None:
    """Take the email for one attempt, unless another worker has it or it is no longer wanted."""
    row = db.scalar(
        select(EmailDelivery)
        .where(
            EmailDelivery.id == delivery_id,
            EmailDelivery.status.in_(OPEN),
            EmailDelivery.next_attempt_at <= now,
        )
        .with_for_update(skip_locked=True)
    )
    if row is None:
        return None
    if not _wanted(_preferences(db, row.user_id), row.kind):
        row.status, row.error = "cancelled", "Switched off before it was sent."
    elif now > row.expires_at or row.attempts > len(BACKOFF):
        row.status, row.error = "failed", row.error or "It could not be sent in time."
    else:
        row.status, row.next_attempt_at = "sending", now + LEASE
        row.attempts += 1
        if row.content is None:
            email = digest.build(db, row.user_id, now)
            row.subject, row.content = email.subject[:200], email.content
            row.covers_until = now
    db.commit()
    return row if row.status == "sending" else None


def send(delivery_id: uuid.UUID) -> None:
    """Background job: one attempt. The same content goes out however often it is tried."""
    now = datetime.now(UTC)
    with SessionLocal() as db:
        row = _claim(db, delivery_id, now)
        if row is None or row.content is None:
            return
        address = db.scalars(select(User.email).where(User.id == row.user_id)).one()
        user_id, attempts, content = row.user_id, row.attempts, row.content
    stop = "alerts" if row.kind == "alert" else "digest"
    values: dict[str, object]
    try:
        sent = deliver(
            address,
            row.subject,
            content["text"],
            content["html"],
            headers(user_id, stop),
            str(delivery_id),
        )
        values = {
            "status": "sent",
            "sent_at": datetime.now(UTC),
            "provider": sent.provider,
            "provider_message_id": sent.message_id,
            "error": None,
        }
    except Exception as exc:
        known = isinstance(exc, EmailError)
        if not known:
            log.exception("Sending email %s failed", delivery_id)
        final = (known and exc.permanent) or attempts > len(BACKOFF)
        values = {"status": "failed", "error": str(exc)[:300] if known else "Something went wrong."}
        if not final:
            values |= {"status": "queued", "next_attempt_at": now + BACKOFF[attempts - 1]}
    with SessionLocal() as db:
        db.execute(
            update(EmailDelivery)
            # A message from the provider may have been faster, and knows more.
            .where(EmailDelivery.id == delivery_id, EmailDelivery.status == "sending")
            .values(**values)
        )
        if values["status"] == "sent":
            db.execute(
                update(EmailDelivery)
                .where(EmailDelivery.id == delivery_id)
                .values(sent_at=values["sent_at"], provider=values["provider"])
            )
            if row.kind == "digest":
                db.execute(
                    update(EmailSchedule)
                    .where(EmailSchedule.user_id == user_id)
                    .values(covered_until=row.covers_until, last_sent_at=values["sent_at"])
                )
        elif values["status"] == "failed":
            notify(
                db,
                user_id,
                "email",
                f"email:{delivery_id}",
                f"An email could not be sent: {row.subject}",
                "/emails",
                str(values["error"]),
            )
        db.commit()


def record_event(db: Session, delivery_id: uuid.UUID | None, provider_id: str, event: str) -> None:
    """What the provider reports later: delivered, bounced, failed, or marked as spam."""
    match = (
        EmailDelivery.id == delivery_id
        if delivery_id
        else EmailDelivery.provider_message_id == provider_id
    )
    row = db.scalar(select(EmailDelivery).where(match).with_for_update())
    if row is None:
        return
    if event == "delivered":
        if row.status in ("sending", "sent"):
            row.status = "delivered"
    elif event == "complained":
        _preferences(db, row.user_id).paused = True
    else:
        row.status = "bounced" if event == "bounced" else "failed"
        row.error = "The address rejected the email." if event == "bounced" else "Not accepted."
        if event == "bounced":
            _preferences(db, row.user_id).undeliverable_at = datetime.now(UTC)
            notify(
                db,
                row.user_id,
                "email",
                f"email:{row.id}",
                "Your email address rejected an email",
                "/emails",
                "No more summaries and alerts are sent until you confirm the address.",
            )
    db.commit()
