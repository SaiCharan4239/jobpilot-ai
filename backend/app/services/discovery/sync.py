"""Bring the stored jobs of one board in line with what the board lists now."""

import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, select, text, update
from sqlalchemy.orm import Session, load_only

from app.connectors import CONNECTORS
from app.connectors.base import Board, RawJob, Search
from app.connectors.http import FetchError
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import CompanySource, Job, JobEvent, UserCompany, UserPreferences
from app.schemas.common import clean_url
from app.services.discovery.describe import extract_details, html_to_text, level_of, title_key
from app.services.discovery.jobs_text import country_names
from app.services.discovery.places import countries_of

log = logging.getLogger(__name__)
TRACKED = ("title", "locations", "workplace", "employment", "salary_min", "salary_max")


@dataclass
class SyncResult:
    new: int = 0
    changed: int = 0
    closed: int = 0
    open: int = 0
    skipped: bool = False
    error: str | None = None


def _values(raw: RawJob) -> dict:
    title = " ".join(raw.title.split())[:300]
    if not title:
        raise ValueError("Posting without a title")
    names = (p.text.strip()[:200] for p in raw.places)
    locations = list(dict.fromkeys(n for n in names if n and n.upper() != "N/A"))
    countries = list(dict.fromkeys(c for p in raw.places for c in countries_of(p)))
    values = {
        "title": title,
        "title_key": title_key(title)[:400],
        "department": (raw.department or "").strip()[:200] or None,
        "url": clean_url(raw.url)[:1000],
        "apply_url": clean_url(raw.apply_url)[:1000],
        "locations": locations[:60],
        "countries": countries,
        "workplace": raw.workplace,
        "employment": raw.employment,
        "level": level_of(title),
        "salary_min": raw.salary.minimum if raw.salary else None,
        "salary_max": raw.salary.maximum if raw.salary else None,
        "salary_currency": raw.salary.currency if raw.salary else None,
        "salary_period": raw.salary.period if raw.salary else None,
        "posted_at": raw.posted_at,
    }
    if raw.description_html is not None:
        body = html_to_text(raw.description_html)
        details = extract_details(body)
        values |= {
            "description": body or None,
            "required": details.required,
            "preferred": details.preferred,
            "min_years": details.min_years,
            "education": details.education,
        }
    return values


def _dedupe_key(values: dict, description: str | None, external_id: str) -> str:
    # Without a description there is not enough to call two postings the same.
    parts = [values["title_key"], *sorted(values["locations"]), description or external_id]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def _plain(value: object) -> object:
    return value if value is None or isinstance(value, str | list) else str(value)


def store_board(db: Session, source: CompanySource, board: Board) -> SyncResult:
    now = datetime.now(UTC)
    result = SyncResult()
    existing = {
        job.external_id: job for job in db.scalars(select(Job).where(Job.source_id == source.id))
    }
    was_open = sum(job.closed_at is None for job in existing.values())
    source.last_checked_at = source.last_success_at = now
    source.last_error = None
    nothing = not board.jobs and not board.unchanged and not board.partial
    if nothing and was_open and source.empty_checks == 0:
        source.empty_checks = 1
        result.open = was_open
        return result
    source.empty_checks = 0

    seen: set[str] = set()
    for raw in board.jobs:
        external_id = raw.external_id[:200]
        if external_id in seen:
            continue
        try:
            values = _values(raw)
        except ValueError:
            log.info("Skipped a malformed posting on %s/%s", source.ats, source.token)
            continue
        seen.add(external_id)
        job = existing.get(external_id)
        if job is None:
            values["dedupe_key"] = _dedupe_key(values, values.get("description"), external_id)
            job = Job(
                id=uuid.uuid4(),
                source_id=source.id,
                company_id=source.company_id,
                external_id=external_id,
                last_verified_at=now,
                **values,
            )
            db.add(job)
            existing[external_id] = job
            result.new += 1
            continue
        if job.closed_at is not None:
            job.closed_at = None
            db.add(JobEvent(job_id=job.id, kind="reopened"))
            result.new += 1
        before = {
            key: _plain(getattr(job, key)) for key in TRACKED if getattr(job, key) != values[key]
        }
        if job.description and "description" in values and job.description != values["description"]:
            before["description"] = None  # recorded, without keeping a full copy
        if before:
            db.add(JobEvent(job_id=job.id, kind="changed", details=before))
            result.changed += 1
        for key, value in values.items():
            setattr(job, key, value)
        job.dedupe_key = _dedupe_key(values, job.description, external_id)
        job.last_verified_at = now

    for external_id in board.unchanged - seen:
        if job := existing.get(external_id):
            seen.add(external_id)
            job.last_verified_at = now
            if job.closed_at is not None:
                job.closed_at = None
                db.add(JobEvent(job_id=job.id, kind="reopened"))
                result.new += 1

    for external_id, job in existing.items():
        missing = external_id in board.gone if board.partial else external_id not in seen
        if missing and job.closed_at is None:
            job.closed_at = now
            db.add(JobEvent(job_id=job.id, kind="closed"))
            result.closed += 1
    db.flush()
    _mark_duplicates(db, source.company_id)
    result.open = sum(job.closed_at is None for job in existing.values())
    return result


def _mark_duplicates(db: Session, company_id: uuid.UUID) -> None:
    """Among open postings with the same text and places, show only the first."""
    jobs = db.scalars(
        select(Job)
        .options(load_only(Job.id, Job.dedupe_key, Job.duplicate_of_id))
        .where(Job.company_id == company_id, Job.closed_at.is_(None))
        .order_by(Job.first_seen_at, Job.external_id)
    )
    first: dict[str, uuid.UUID] = {}
    for job in jobs:
        original = first.setdefault(job.dedupe_key, job.id)
        wanted = None if original == job.id else original
        if job.duplicate_of_id != wanted:
            job.duplicate_of_id = wanted


def read_board(
    db: Session, ats: str, token: str, known: set[str], followers: Select[tuple[uuid.UUID]]
) -> Board:
    """Read a board. Where not everything can be read, what the followers want comes first."""
    connector = CONNECTORS[ats]
    if not getattr(connector, "searches", False):
        return connector.fetch(token, known)
    wanted = _searches(db, followers)
    db.rollback()  # reading can take minutes, so no transaction stays open
    return connector.search(token, known, wanted)  # type: ignore[attr-defined]


def _searches(db: Session, followers: Select[tuple[uuid.UUID]]) -> list[Search]:
    rows = db.scalars(select(UserPreferences).where(UserPreferences.user_id.in_(followers)))
    wanted = {
        Search(role, country_names([code]) if code else "")
        for prefs in rows
        for role in prefs.target_roles[:10] or [""]
        for code in prefs.target_countries[:10] or [""]
    }
    return sorted(wanted)


def sync_source(source_id: uuid.UUID, board: Board | None = None) -> SyncResult:
    """Read a board and store it. `board` may be passed if it was just read."""
    with SessionLocal() as lock_db:
        # Held until this session closes, so one board is never read twice at the same time.
        key = source_id.int % (2**63)
        if not lock_db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": key}):
            return SyncResult(skipped=True)
        with SessionLocal() as db:
            source = db.get_one(CompanySource, source_id)
            ats, token, checked = source.ats, source.token, source.last_checked_at
            company_id = source.company_id
            known = set(
                db.scalars(
                    select(Job.external_id).where(
                        Job.source_id == source_id, Job.description.is_not(None)
                    )
                )
            )
        interval = timedelta(minutes=get_settings().discovery_min_interval_minutes)
        if board is None and checked and datetime.now(UTC) - checked < interval:
            return SyncResult(skipped=True)
        try:
            if board is None:
                followers = select(UserCompany.user_id).where(
                    UserCompany.company_id == company_id, UserCompany.monitoring
                )
                with SessionLocal() as db:
                    board = read_board(db, ats, token, known, followers)
        except FetchError as exc:
            # A failed check says nothing about the jobs, so they stay as they were.
            with SessionLocal() as db:
                db.execute(
                    update(CompanySource)
                    .where(CompanySource.id == source_id)
                    .values(last_checked_at=datetime.now(UTC), last_error=str(exc)[:300])
                )
                db.commit()
            return SyncResult(error=str(exc))
        with SessionLocal() as db:
            result = store_board(db, db.get_one(CompanySource, source_id), board)
            db.commit()
            return result
