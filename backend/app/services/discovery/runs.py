"""Search runs: check every monitored company of one user."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.errors import ApiError
from app.models import CompanySource, DiscoveryRun, User, UserCompany
from app.services.discovery.sync import sync_source

log = logging.getLogger(__name__)
RUN_LOST_AFTER = timedelta(minutes=30)


def start_run(db: Session, user_id: uuid.UUID) -> tuple[DiscoveryRun, bool]:
    """Returns the run, and whether it is new. A run in progress is returned as it is."""
    db.execute(select(User.id).where(User.id == user_id).with_for_update())
    current = db.scalar(
        select(DiscoveryRun).where(
            DiscoveryRun.user_id == user_id, DiscoveryRun.status == "running"
        )
    )
    if current:
        if datetime.now(UTC) - current.created_at < RUN_LOST_AFTER:
            return current, False
        current.status, current.finished_at = "failed", datetime.now(UTC)
    if not _targets(db, user_id):
        raise ApiError(409, "nothing_to_search", "Add a company with a connected job board first.")
    run = DiscoveryRun(user_id=user_id, status="running", results=[])
    db.add(run)
    db.commit()
    return run, True


def _targets(db: Session, user_id: uuid.UUID) -> list[tuple[uuid.UUID, str]]:
    return list(
        db.execute(
            select(CompanySource.id, UserCompany.name)
            .join(UserCompany, UserCompany.company_id == CompanySource.company_id)
            .where(UserCompany.user_id == user_id, UserCompany.monitoring)
            .order_by(UserCompany.name)
        )
    )


def execute_run(run_id: uuid.UUID) -> None:
    """Background job. One failing company does not stop the others."""
    with SessionLocal() as db:
        run = db.get(DiscoveryRun, run_id)
        if run is None or run.status != "running":
            return
        targets = _targets(db, run.user_id)
    results: list[dict] = []
    for source_id, name in targets:
        try:
            r = sync_source(source_id)
            entry = {"name": name, **vars(r)}
        except Exception:
            log.exception("Search run %s failed for source %s", run_id, source_id)
            entry = {"name": name, "error": "Something went wrong."}
        results.append(entry)
        _save(run_id, results=results)
    failed = bool(results) and all(r.get("error") for r in results)
    _save(run_id, status="failed" if failed else "done", finished_at=datetime.now(UTC))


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
