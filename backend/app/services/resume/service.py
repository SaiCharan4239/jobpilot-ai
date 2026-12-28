import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import PurePath

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.errors import ApiError, not_found
from app.models import Resume, ResumeVersion, ShortlistedJob, User
from app.schemas.resume import ResumeContent, ResumeUpdate
from app.services import audit
from app.services.resume.compare import carry_over
from app.services.resume.extract import ExtractionError, detect_type
from app.services.resume.parser import parse_resume
from app.services.storage import get_store

log = logging.getLogger(__name__)
# A pending parse older than this was lost (for example, the server restarted).
PARSE_LOST_AFTER = timedelta(minutes=10)


def list_resumes(db: Session, user_id: uuid.UUID) -> list[Resume]:
    return list(
        db.scalars(
            select(Resume)
            .where(Resume.user_id == user_id)
            .options(selectinload(Resume.versions))
            .order_by(Resume.is_primary.desc(), Resume.created_at.desc())
        )
    )


def get_resume(db: Session, user_id: uuid.UUID, resume_id: uuid.UUID, lock: bool = False) -> Resume:
    query = select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id)
    if lock:
        query = query.with_for_update()
    resume = db.scalar(query)
    if resume is None:
        raise not_found("Resume")
    return resume


def get_version(
    db: Session, user_id: uuid.UUID, resume_id: uuid.UUID, version_no: int
) -> ResumeVersion:
    row = db.scalar(
        select(ResumeVersion)
        .join(Resume)
        .where(
            Resume.id == resume_id,
            Resume.user_id == user_id,
            ResumeVersion.version_no == version_no,
        )
    )
    if row is None:
        raise not_found("Resume version")
    return row


def _add_upload(
    db: Session, resume: Resume, number: int, filename: str, data: bytes
) -> ResumeVersion:
    content_type = detect_type(data)
    version = ResumeVersion(
        version_no=number,
        source="upload",
        storage_key=get_store().save(resume.user_id, data),
        filename=PurePath(filename.replace("\\", "/").replace("\x00", "")).name[:255] or "resume",
        content_type=content_type,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        parse_status="pending",
        warnings=[],
    )
    resume.versions.append(version)
    return version


def _commit_upload(db: Session, version: ResumeVersion) -> None:
    try:
        db.commit()
    except Exception:
        db.rollback()
        _delete_file(version.storage_key)
        raise


def create_resume(
    db: Session, user_id: uuid.UUID, title: str | None, filename: str, data: bytes
) -> tuple[Resume, ResumeVersion]:
    limit = get_settings().resumes_per_user
    # Lock the user row, so two uploads at once cannot both become primary or pass the limit.
    db.execute(select(User.id).where(User.id == user_id).with_for_update())
    own = select(func.count()).where(Resume.user_id == user_id, ~Resume.is_tailored)
    count = db.scalar(own) or 0
    if count >= limit:
        raise ApiError(409, "too_many_resumes", f"You can keep up to {limit} resumes.")
    name = (title or "").strip() or PurePath(filename).stem.strip() or "Resume"
    resume = Resume(id=uuid.uuid4(), user_id=user_id, title=name[:120], is_primary=count == 0)
    db.add(resume)
    version = _add_upload(db, resume, 1, filename, data)
    audit.record(db, "resume.uploaded", user_id, resume_id=str(resume.id), version=1)
    _commit_upload(db, version)
    return resume, version


def replace_file(
    db: Session, user_id: uuid.UUID, resume_id: uuid.UUID, filename: str, data: bytes
) -> tuple[Resume, ResumeVersion]:
    """Add a new file as the next version. Earlier originals are kept."""
    resume = get_resume(db, user_id, resume_id, lock=True)
    if resume.is_tailored:
        raise ApiError(409, "tailored_resume", "A tailored resume cannot get a new file.")
    number = resume.versions[-1].version_no + 1
    version = _add_upload(db, resume, number, filename, data)
    audit.record(db, "resume.replaced", user_id, resume_id=str(resume.id), version=number)
    _commit_upload(db, version)
    return resume, version


def _latest_upload(resume: Resume) -> ResumeVersion | None:
    return next((v for v in reversed(resume.versions) if v.source == "upload"), None)


def outdated(resume: Resume) -> bool:
    """Whether the file was read by a version of the app that lost its headings and look."""
    version = _latest_upload(resume)
    return bool(version and version.parse_status == "done" and "style" not in version.content)


def read_again(
    db: Session, user_id: uuid.UUID, resume_id: uuid.UUID
) -> tuple[Resume, ResumeVersion]:
    """Read the stored file once more, as a new version. `run_parse` keeps the user's edits."""
    version = _latest_upload(get_resume(db, user_id, resume_id))
    if version is None or not version.storage_key:
        raise ApiError(409, "no_file", "This resume has no file to read.")
    if version.parse_status == "pending":
        raise ApiError(409, "parse_pending", "This file is being read now.")
    data = get_store().load(version.storage_key)
    return replace_file(db, user_id, resume_id, version.filename or "resume", data)


def save_edit(
    db: Session,
    user_id: uuid.UUID,
    resume_id: uuid.UUID,
    base_version: int,
    content: ResumeContent,
) -> Resume:
    resume = get_resume(db, user_id, resume_id, lock=True)
    latest = resume.versions[-1]
    if latest.version_no != base_version:
        raise ApiError(
            409, "stale_version", "A newer version of this resume exists. Reload, then edit again."
        )
    if latest.parse_status == "pending":
        raise ApiError(409, "parse_pending", "Wait until the file has been read.")
    document = content.model_dump(mode="json")
    if latest.content is None or content != ResumeContent.model_validate(latest.content):
        resume.versions.append(
            ResumeVersion(
                version_no=base_version + 1,
                source="edit",
                parse_status="done",
                warnings=[],
                content=document,
            )
        )
        audit.record(
            db, "resume.edited", user_id, resume_id=str(resume.id), version=base_version + 1
        )
    db.commit()
    return resume


def update_resume(
    db: Session, user_id: uuid.UUID, resume_id: uuid.UUID, change: ResumeUpdate
) -> Resume:
    db.execute(select(User.id).where(User.id == user_id).with_for_update())
    resume = get_resume(db, user_id, resume_id)
    if change.title is not None:
        resume.title = change.title
    if change.is_primary and resume.is_tailored:
        raise ApiError(409, "tailored_resume", "A tailored resume cannot be the main one.")
    if change.is_primary and not resume.is_primary:
        db.execute(update(Resume).where(Resume.user_id == user_id).values(is_primary=False))
        resume.is_primary = True
    db.commit()
    db.refresh(resume)
    return resume


def _forget(db: Session, resume: Resume) -> None:
    """Before a resume is deleted: jobs that use it need a new choice."""
    ids = [v.id for v in resume.versions]
    db.execute(
        update(ShortlistedJob)
        .where(
            ShortlistedJob.user_id == resume.user_id,
            or_(
                ShortlistedJob.resume_version_id.in_(ids),
                (ShortlistedJob.status != "approved") & ShortlistedJob.base_version_id.in_(ids),
            ),
        )
        .values(
            status="choose",
            choice=None,
            proposal=None,
            resume_version_id=None,
            base_version_id=None,
            approved_at=None,
            revision=ShortlistedJob.revision + 1,
        )
    )


def delete_resume(db: Session, user_id: uuid.UUID, resume_id: uuid.UUID) -> None:
    db.execute(select(User.id).where(User.id == user_id).with_for_update())
    resume = get_resume(db, user_id, resume_id)
    keys = [v.storage_key for v in resume.versions if v.storage_key]
    was_primary = resume.is_primary
    # Jobs that use this resume need a new choice.
    _forget(db, resume)
    db.delete(resume)
    db.flush()
    if was_primary:
        successor = db.scalar(
            select(Resume)
            .where(Resume.user_id == user_id, ~Resume.is_tailored)
            .order_by(Resume.created_at.desc())
            .limit(1)
        )
        if successor:
            successor.is_primary = True
    audit.record(db, "resume.deleted", user_id, resume_id=str(resume_id))
    db.commit()
    for key in keys:
        _delete_file(key)


def _delete_file(key: str | None) -> None:
    if key:
        try:
            get_store().delete(key)
        except Exception:
            log.exception("Orphaned file left in storage: %s", key)


def request_parse(
    db: Session, user_id: uuid.UUID, resume_id: uuid.UUID, version_no: int
) -> ResumeVersion:
    get_resume(db, user_id, resume_id, lock=True)
    version = get_version(db, user_id, resume_id, version_no)
    if version.source != "upload":
        raise ApiError(409, "no_file", "This version has no file to read.")
    if version.parse_status == "done":
        raise ApiError(409, "already_parsed", "This file has already been read.")
    if (
        version.parse_status == "pending"
        and datetime.now(UTC) - version.updated_at < PARSE_LOST_AFTER
    ):
        raise ApiError(409, "parse_pending", "This file is being read now.")
    version.parse_status = "pending"
    version.parse_error = None
    version.updated_at = datetime.now(UTC)
    db.commit()
    return version


def _keep_edits(db: Session, version: ResumeVersion) -> None:
    """The same file was read again: add a version with the edits made after the last reading."""
    resume = version.resume
    db.execute(select(Resume.id).where(Resume.id == resume.id).with_for_update())
    earlier = [v for v in resume.versions if v.version_no < version.version_no]
    uploads = [v for v in earlier if v.source == "upload" and v.content]
    if (
        not earlier
        or earlier[-1].source != "edit"
        or resume.versions[-1] is not version
        or all(v.sha256 != version.sha256 for v in uploads)
    ):
        return
    reading = ResumeContent.model_validate(version.content)
    content, notes = carry_over(
        ResumeContent.model_validate(earlier[-1].content),
        reading,
        [ResumeContent.model_validate(v.content) for v in uploads],
    )
    if content != reading:
        resume.versions.append(
            ResumeVersion(
                version_no=version.version_no + 1,
                source="edit",
                parse_status="done",
                warnings=[note[:500] for note in notes],
                content=content.model_dump(mode="json"),
            )
        )


def run_parse(version_id: uuid.UUID) -> None:
    """Background job. No database connection is held while the file is being read."""
    with SessionLocal() as db:
        version = db.get(ResumeVersion, version_id)
        if version is None or version.parse_status != "pending":
            return
        key, content_type = version.storage_key, version.content_type
    assert key and content_type
    values: dict[str, object]
    try:
        result = parse_resume(get_store().load(key), content_type)
        values = {
            "parse_status": "done",
            "parser": result.engine,
            "warnings": result.warnings,
            "content": result.content.model_dump(mode="json"),
        }
    except ExtractionError as exc:
        values = {"parse_status": "failed", "parse_error": str(exc)}
    except Exception:
        log.exception("Resume parsing failed for version %s", version_id)
        values = {
            "parse_status": "failed",
            "parse_error": "Something went wrong while reading the file. Try again.",
        }
    with SessionLocal() as db:
        db.execute(
            update(ResumeVersion)
            .where(ResumeVersion.id == version_id, ResumeVersion.parse_status == "pending")
            .values(**values)
        )
        db.commit()
        # Afterwards, so that a problem here cannot lose the reading.
        version = db.get(ResumeVersion, version_id)
        if version and version.parse_status == "done":
            try:
                _keep_edits(db, version)
                db.commit()
            except Exception:
                db.rollback()
                log.exception("Edits were not carried over to version %s", version_id)
