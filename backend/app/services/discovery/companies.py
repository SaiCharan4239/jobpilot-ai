import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.connectors import CONNECTORS
from app.connectors.base import Board
from app.connectors.http import FetchError
from app.core.db import SessionLocal
from app.core.errors import ApiError, not_found
from app.models import Company, CompanySource, Job, User, UserCompany
from app.schemas.discovery import CompanyCreate, CompanyUpdate
from app.services import audit
from app.services.automation import schedules
from app.services.discovery.resolve import by_website, from_name, from_url, same_name
from app.services.discovery.sync import read_board, sync_source

log = logging.getLogger(__name__)
MAX_COMPANIES = 200
RESOLVE_LOST_AFTER = timedelta(minutes=15)


def get_followed(
    db: Session, user_id: uuid.UUID, follow_id: uuid.UUID, lock: bool = False
) -> UserCompany:
    query = select(UserCompany).where(UserCompany.id == follow_id, UserCompany.user_id == user_id)
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise not_found("Company")
    return row


def list_followed(db: Session, user_id: uuid.UUID) -> list[dict]:
    rows = list(
        db.scalars(
            select(UserCompany)
            .where(UserCompany.user_id == user_id)
            .order_by(func.lower(UserCompany.name))
        )
    )
    ids = [r.company_id for r in rows if r.company_id]
    counts = dict(
        db.execute(
            select(Job.company_id, func.count())
            .where(Job.company_id.in_(ids), Job.closed_at.is_(None), Job.duplicate_of_id.is_(None))
            .group_by(Job.company_id)
        ).all()
    )
    sources: dict[uuid.UUID, list[CompanySource]] = {}
    for source in db.scalars(select(CompanySource).where(CompanySource.company_id.in_(ids))):
        sources.setdefault(source.company_id, []).append(source)
    return [
        {
            "row": r,
            "open_jobs": counts.get(r.company_id, 0),
            "sources": sources.get(r.company_id, []) if r.company_id else [],
        }
        for r in rows
    ]


def add_companies(
    db: Session, user_id: uuid.UUID, items: list[CompanyCreate]
) -> tuple[list[UserCompany], int]:
    """Follow several companies. Names already followed are left alone and counted."""
    db.execute(select(User.id).where(User.id == user_id).with_for_update())
    known = set(
        db.scalars(select(func.lower(UserCompany.name)).where(UserCompany.user_id == user_id))
    )
    added: list[UserCompany] = []
    for item in items:
        if item.name.lower() in known:
            continue
        known.add(item.name.lower())
        added.append(UserCompany(id=uuid.uuid4(), user_id=user_id, **item.model_dump()))
    if len(known) > MAX_COMPANIES:
        raise ApiError(
            409, "too_many_companies", f"You can follow up to {MAX_COMPANIES} companies."
        )
    db.add_all(added)
    if added:
        audit.record(db, "companies.added", user_id, count=len(added))
    db.commit()
    return added, len(items) - len(added)


def update_company(
    db: Session, user_id: uuid.UUID, follow_id: uuid.UUID, change: CompanyUpdate
) -> tuple[UserCompany, bool]:
    """Returns the row, and whether its job board has to be looked up again."""
    row = get_followed(db, user_id, follow_id, lock=True)
    values = change.model_dump(exclude_unset=True)
    resolve = bool(values.get("careers_url")) and values["careers_url"] != row.careers_url
    for key, value in values.items():
        setattr(row, key, value)
    if resolve:
        _reset(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ApiError(
            409, "already_followed", "You already follow a company with this name."
        ) from exc
    return row, resolve


def _reset(row: UserCompany) -> None:
    row.status, row.status_message, row.candidates = "pending", None, []
    row.company_id = None
    row.updated_at = datetime.now(UTC)


def retry(db: Session, user_id: uuid.UUID, follow_id: uuid.UUID) -> UserCompany:
    row = get_followed(db, user_id, follow_id, lock=True)
    if row.status == "connected":
        raise ApiError(409, "already_connected", "This company is already connected.")
    if row.status == "pending" and datetime.now(UTC) - row.updated_at < RESOLVE_LOST_AFTER:
        raise ApiError(409, "lookup_pending", "We are looking for this company's jobs now.")
    _reset(row)
    db.commit()
    return row


def remove_company(db: Session, user_id: uuid.UUID, follow_id: uuid.UUID) -> None:
    db.delete(get_followed(db, user_id, follow_id))
    schedules.forget_company(db, user_id, follow_id)
    audit.record(db, "companies.removed", user_id)
    db.commit()


def _ensure_source(db: Session, ats: str, token: str, name: str) -> CompanySource:
    found = select(CompanySource).where(CompanySource.ats == ats, CompanySource.token == token)
    if source := db.scalar(found):
        return source
    company = Company(id=uuid.uuid4(), name=name[:200])
    db.add(company)
    db.flush()
    db.execute(
        insert(CompanySource)
        .values(id=uuid.uuid4(), company_id=company.id, ats=ats, token=token)
        .on_conflict_do_nothing()
    )
    source = db.scalars(found).one()
    if source.company_id != company.id:  # someone else added it at the same moment
        db.delete(company)
    return source


def _connect(follow_id: uuid.UUID, ats: str, token: str, board: Board | None = None) -> None:
    with SessionLocal() as db:
        known = db.scalar(
            select(CompanySource.id).where(CompanySource.ats == ats, CompanySource.token == token)
        )
    if board and any(job.description_html is None for job in board.jobs):
        board = None  # a quick look by name, without descriptions
    if known is None and board is None:
        # Read it before anything is stored, so a board that does not exist is never added.
        follower = select(UserCompany.user_id).where(UserCompany.id == follow_id)
        with SessionLocal() as db:
            board = read_board(db, ats, token, set(), follower)
    with SessionLocal() as db:
        row = db.get(UserCompany, follow_id, with_for_update=True)
        if row is None or row.status != "pending":
            return
        # The shared name comes from the platform or the board address, not from the user.
        label = (board.name if board else None) or token.replace("-", " ").title()
        source = _ensure_source(db, ats, token, label)
        twin = db.scalar(
            select(UserCompany.name).where(
                UserCompany.user_id == row.user_id, UserCompany.company_id == source.company_id
            )
        )
        if twin:
            row.status = "error"
            row.status_message = f"This is the same job board as {twin}."[:300]
            db.commit()
            return
        row.company_id = source.company_id
        source_id = source.id
        db.commit()
    result = sync_source(source_id, board)
    if result.error:
        log.info("First read of %s/%s failed: %s", ats, token, result.error)
    # Only now, so that the job count is right when the lookup is shown as finished.
    _finish(follow_id, "connected", None)


def _finish(
    follow_id: uuid.UUID, status: str, message: str | None, candidates: list | None = None
) -> None:
    with SessionLocal() as db:
        row = db.get(UserCompany, follow_id, with_for_update=True)
        if row and row.status == "pending":
            row.status, row.status_message = status, message and message[:300]
            row.candidates = candidates or []
            db.commit()


def _lookup(follow_id: uuid.UUID, name: str, url: str | None) -> None:
    if url:
        ats, token = from_url(url)
        _connect(follow_id, ats, token)
        return
    found = from_name(name)
    certain = [f for f in found if same_name(f.board.name, name)]
    if len(certain) == 1:
        _connect(follow_id, certain[0].ats, certain[0].token, certain[0].board)
        return
    found += by_website(name, {(f.ats, f.token) for f in found})
    if found:
        # A board can belong to another company with a similar name, so the person decides.
        _finish(
            follow_id,
            "choose",
            "Check that this is the right company.",
            [
                {
                    "ats": f.ats,
                    "token": f.token,
                    "platform": CONNECTORS[f.ats].label,
                    "name": f.board.name,
                    "url": CONNECTORS[f.ats].board_url(f.token),
                    "open_jobs": len(f.board.jobs) + len(f.board.unchanged),
                    "sample_titles": (f.board.listed or [j.title for j in f.board.jobs])[:3],
                }
                for f in found
            ],
        )
    else:
        _finish(
            follow_id,
            "not_found",
            "No jobs were found under this name. Add the address of the company's careers page.",
        )


def resolve(follow_id: uuid.UUID, choice: tuple[str, str] | None = None) -> None:
    """Background job: find and connect the job board of a followed company.

    `choice` is a board that the person picked, so nothing has to be looked up.
    """
    with SessionLocal() as db:
        row = db.get(UserCompany, follow_id)
        if row is None or row.status != "pending":
            return
        name, url = row.name, row.careers_url
    try:
        if choice:
            _connect(follow_id, *choice)
        else:
            _lookup(follow_id, name, url)
    except FetchError as exc:
        _finish(follow_id, "error", str(exc))
    except Exception:
        log.exception("Looking up company %s failed", follow_id)
        _finish(follow_id, "error", "Something went wrong. Try again.")


def choose(db: Session, user_id: uuid.UUID, follow_id: uuid.UUID, ats: str, token: str) -> None:
    """Confirm one of the boards that was offered."""
    row = get_followed(db, user_id, follow_id, lock=True)
    if not any(c["ats"] == ats and c["token"] == token for c in row.candidates):
        raise ApiError(409, "not_offered", "This job board is not one of the options.")
    _reset(row)
    db.commit()
