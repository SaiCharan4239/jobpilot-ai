"""Search runs: check the monitored companies of one user, on request or on a schedule."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.errors import ApiError
from app.models import CompanySource, DiscoveryRun, Schedule, User, UserCompany
from app.services.discovery.sync import sync_source

log = logging.getLogger(__name__)
RUN_LOST_AFTER = timedelta(minutes=30)
MAX_ATTEMPTS = 3


def _targets(
    db: Session, user_id: uuid.UUID, schedule: Schedule | None = None
) -> list[tuple[uuid.UUID, str]]:
    query = (
        select(CompanySource.id, UserCompany.name)
        .join(UserCompany, UserCompany.company_id == CompanySource.company_id)
        .where(UserCompany.user_id == user_id, UserCompany.monitoring)
        .order_by(UserCompany.name)
    )
    if schedule and schedule.company_ids:
        query = query.where(UserCompany.id.in_(schedule.company_ids))
    return [(source_id, name) for source_id, name in db.execute(query)]


def open_run(
    db: Session, user_id: uuid.UUID, schedule: Schedule | None, now: datetime
) -> tuple[DiscoveryRun | None, bool]:
    """The run and whether it is new; no run when there is nothing to search. Does not commit."""
    db.execute(select(User.id).where(User.id == user_id).with_for_update())
    current = db.scalar(
        select(DiscoveryRun).where(
            DiscoveryRun.user_id == user_id, DiscoveryRun.status == "running"
        )
    )
    if current:
        if now - current.attempt_started_at < RUN_LOST_AFTER:
            return current, False
        current.status, current.finished_at = "failed", now
    if not _targets(db, user_id, schedule):
        return None, False
    run = DiscoveryRun(
        id=uuid.uuid4(),
        user_id=user_id,
        status="running",
        results=[],
        trigger="schedule" if schedule else "manual",
        schedule_id=schedule.id if schedule else None,
        attempt_started_at=now,
    )
    db.add(run)
    db.flush()
    return run, True


def start_run(db: Session, user_id: uuid.UUID) -> tuple[DiscoveryRun, bool]:
    """Start a search by hand. A run in progress is returned as it is."""
    run, is_new = open_run(db, user_id, None, datetime.now(UTC))
    if run is None:
        raise ApiError(409, "nothing_to_search", "Add a company with a connected job board first.")
    db.commit()
    return run, is_new


def claim_retries(now: datetime) -> list[uuid.UUID]:
    """Automatic runs to try again: some companies failed, or the worker stopped halfway."""
    with SessionLocal() as db:
        lost = db.scalars(
            select(DiscoveryRun)
            .where(
                DiscoveryRun.status == "running",
                DiscoveryRun.attempt_started_at < now - RUN_LOST_AFTER,
            )
            .with_for_update(skip_locked=True)
        )
        for run in lost.all():
            run.status, run.finished_at = "failed", now
            if run.trigger == "schedule" and run.attempt < MAX_ATTEMPTS:
                run.retry_at = now
        db.commit()
        claimed = []
        rows = db.scalars(
            select(DiscoveryRun)
            .where(DiscoveryRun.retry_at <= now, DiscoveryRun.status != "running")
            .with_for_update(skip_locked=True)
        )
        for run in rows.all():
            run.status, run.finished_at, run.retry_at = "running", None, None
            run.attempt += 1
            run.attempt_started_at = now
            claimed.append(run.id)
        db.commit()
        return claimed


def execute_run(run_id: uuid.UUID) -> None:
    """Background job. One failing company does not stop the others."""
    with SessionLocal() as db:
        run = db.get(DiscoveryRun, run_id)
        if run is None or run.status != "running":
            return
        schedule = db.get(Schedule, run.schedule_id) if run.schedule_id else None
        # On a second attempt, what already worked is kept and not asked again.
        results = {r["source"]: r for r in run.results if not r.get("error")}
        targets = [t for t in _targets(db, run.user_id, schedule) if str(t[0]) not in results]
        may_retry = run.trigger == "schedule" and run.attempt < MAX_ATTEMPTS
    for source_id, name in targets:
        try:
            entry = vars(sync_source(source_id))
        except Exception:
            log.exception("Search run %s failed for source %s", run_id, source_id)
            entry = {"error": "Something went wrong."}
        results[str(source_id)] = {"source": str(source_id), "name": name, **entry}
        _save(run_id, results=list(results.values()))
    now = datetime.now(UTC)
    errors = [r for r in results.values() if r.get("error")]
    # A board is left alone for a while after a failure, so wait until it may be asked again.
    wait = timedelta(minutes=get_settings().discovery_min_interval_minutes + 1)
    _save(
        run_id,
        status="failed" if errors and len(errors) == len(results) else "done",
        finished_at=now,
        retry_at=now + wait if errors and may_retry else None,
    )


def _save(run_id: uuid.UUID, **values: object) -> None:
    with SessionLocal() as db:
        db.execute(update(DiscoveryRun).where(DiscoveryRun.id == run_id).values(**values))
        db.commit()


def list_runs(db: Session, user_id: uuid.UUID, limit: int) -> list[DiscoveryRun]:
    return list(
        db.scalars(
            select(DiscoveryRun)
            .where(DiscoveryRun.user_id == user_id)
            .order_by(DiscoveryRun.created_at.desc())
            .limit(limit)
        )
    )
