"""Everything that runs in the background. Arguments are ids, never personal data."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, update

from app.core.db import SessionLocal
from app.models import (
    AuditLog,
    DiscoveryRun,
    EmailDelivery,
    EmailToken,
    Notification,
    Schedule,
    User,
    UserSession,
)
from app.services.applying import agent, automatic, reminders
from app.services.applying import service as applying
from app.services.automation import heartbeat, schedules
from app.services.discovery import companies, runs
from app.services.email import queue
from app.services.matching import service as matching
from app.services.notifications import announce, notify
from app.services.resume import service as resumes
from app.services.tailoring import service as tailoring
from app.worker.dispatch import dispatch
from app.worker.main import app

log = logging.getLogger(__name__)


@app.task(name="read_resume")
def read_resume(version_id: str) -> None:
    resumes.run_parse(uuid.UUID(version_id))


@app.task(name="score_jobs")
def score_jobs(user_id: str) -> None:
    matching.refresh_matches(uuid.UUID(user_id))


@app.task(name="find_boards")
def find_boards(user_id: str, follow_ids: list[str], choice: list[str] | None = None) -> None:
    """Look up companies, then compare their jobs with the profile."""
    for follow_id in follow_ids:
        companies.resolve(uuid.UUID(follow_id), (choice[0], choice[1]) if choice else None)
    owner = uuid.UUID(user_id)
    matching.refresh_matches(owner)
    with SessionLocal() as db:
        announce(db, owner)
        db.commit()


@app.task(name="review_job")
def review_job(user_id: str, job_id: str) -> None:
    matching.make_review(uuid.UUID(user_id), uuid.UUID(job_id))


@app.task(name="tailor_resume")
def tailor_resume(user_id: str, job_id: str, revision: int) -> None:
    tailoring.make_proposal(uuid.UUID(user_id), uuid.UUID(job_id), revision)


@app.task(name="search")
def search(run_id: str) -> None:
    """One search: read the job boards, score what is new, and tell the user about it."""
    runs.execute_run(uuid.UUID(run_id))
    with SessionLocal() as db:
        run = db.get(DiscoveryRun, uuid.UUID(run_id))
        if run is None:
            return
        user_id, automatic = run.user_id, run.trigger == "schedule"
        schedule = db.get(Schedule, run.schedule_id) if run.schedule_id else None
        failed = [r["name"] for r in run.results if r.get("error")]
        given_up = automatic and failed and run.retry_at is None
    matching.refresh_matches(user_id)
    with SessionLocal() as db:
        strong, sponsored = announce(db, user_id, schedule)
        if automatic:
            # After a search by hand the user is looking at the result already.
            queue.queue_job_alert(db, user_id, strong, sponsored)
        if given_up:
            names = ", ".join(failed[:5]) + (
                f" and {len(failed) - 5} more" if len(failed) > 5 else ""
            )
            title = "Some companies could not be checked"
            notify(db, user_id, "search", f"search:{run_id}", title, "/companies", names)
        db.commit()
    apply_automatically.run(str(user_id))
    log.info("Search %s finished, %d failed companies", run_id, len(failed))
    _send_due()


@app.task(name="apply_waiting")
def apply_waiting() -> None:
    """Work through the queue while a browser is free."""
    while application_id := applying.claim():
        agent.run(application_id)


@app.task(name="apply_automatically")
def apply_automatically(user_id: str) -> None:
    if automatic.apply_for(uuid.UUID(user_id)):
        dispatch(apply_waiting, here=False)


@app.task(name="send_email")
def send_email(delivery_id: str) -> None:
    queue.send(uuid.UUID(delivery_id))


def _send_due() -> None:
    for delivery_id in queue.due_deliveries(datetime.now(UTC)):
        dispatch(send_email, str(delivery_id))


@app.task(name="tick")
def tick() -> None:
    """Every minute: start what is due. Rows are locked while they are claimed, so several
    workers can do this at once."""
    heartbeat.beat()
    now = datetime.now(UTC)
    for run_id in [*runs.claim_retries(now), *schedules.claim_due(now)]:
        dispatch(search, str(run_id))
    queue.queue_due_digests(now)
    queue.queue_resume_alerts(now)
    queue.queue_application_alerts(now)
    reminders.remind(now)
    for user_id in automatic.due(now):
        automatic.apply_for(user_id, now)
    if applying.is_waiting():
        dispatch(apply_waiting, here=False)
    _send_due()


@app.task(name="clean_up")
def clean_up() -> None:
    """Remove what is no longer needed."""
    now = datetime.now(UTC)
    with SessionLocal() as db:
        db.execute(delete(UserSession).where(UserSession.expires_at <= now))
        db.execute(delete(EmailToken).where(EmailToken.expires_at <= now))
        # Whoever typed this address never confirmed it.
        db.execute(
            delete(User).where(
                User.email_verified_at.is_(None), User.created_at < now - timedelta(days=30)
            )
        )
        # The log keeps the subject and the status. The text goes after a week.
        db.execute(
            update(EmailDelivery)
            .where(
                EmailDelivery.created_at < now - timedelta(days=7),
                EmailDelivery.status.not_in(queue.OPEN),
            )
            .values(content=None)
        )
        for table, days in (
            (EmailDelivery, 180),
            (Notification, 90),
            (DiscoveryRun, 180),
            (AuditLog, 365),
        ):
            db.execute(delete(table).where(table.created_at < now - timedelta(days=days)))
        db.commit()
