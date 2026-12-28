"""Shortlist jobs, and settle which resume each of them gets. Only the user approves."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.ai import claude
from app.core.db import SessionLocal
from app.core.errors import ApiError
from app.models import Job, JobAnalysis, Resume, ResumeVersion, ShortlistedJob, UserCompany
from app.schemas.resume import ResumeContent
from app.schemas.tailoring import (
    ChangeDecision,
    Choice,
    JobResumeOut,
    Proposal,
    ResumeRef,
    ShortlistOut,
)
from app.services import audit
from app.services.discovery.jobs import get_job
from app.services.matching.analyze import Requirements, analyze, source_hash
from app.services.matching.service import load_person
from app.services.notifications import notify, settle
from app.services.resume.service import get_resume
from app.services.tailoring.analysis import text_of
from app.services.tailoring.checks import new_words
from app.services.tailoring.propose import apply, propose

log = logging.getLogger(__name__)
# A proposal that takes longer was lost (for example, the server restarted).
LOST_AFTER = timedelta(minutes=10)


def _find(
    db: Session, user_id: uuid.UUID, job_id: uuid.UUID, lock: bool = False
) -> ShortlistedJob | None:
    query = select(ShortlistedJob).where(
        ShortlistedJob.user_id == user_id, ShortlistedJob.job_id == job_id
    )
    return db.scalar(query.with_for_update() if lock else query)


def status_of(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> str | None:
    row = _find(db, user_id, job_id)
    return row.status if row else None


def shortlist(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> None:
    get_job(db, user_id, job_id)
    db.execute(
        insert(ShortlistedJob)
        .values(id=uuid.uuid4(), user_id=user_id, job_id=job_id, status="choose", revision=1)
        .on_conflict_do_nothing(index_elements=["user_id", "job_id"])
    )
    db.commit()


def remove(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> None:
    """Take a job off the shortlist. A resume that was made for it stays with the resumes."""
    get_job(db, user_id, job_id)
    if row := _find(db, user_id, job_id, lock=True):
        settle(db, user_id, f"resume:{row.id}:")
        db.delete(row)
        db.commit()


def _choice_resume(db: Session, user_id: uuid.UUID, resume_id: uuid.UUID | None) -> Resume:
    if resume_id:
        resume = get_resume(db, user_id, resume_id)
    else:
        resume = db.scalar(select(Resume).where(Resume.user_id == user_id, Resume.is_primary))
        if resume is None:
            raise ApiError(409, "no_resume", "Upload a resume first.")
    if resume.is_tailored:
        raise ApiError(409, "tailored_resume", "Choose a resume of your own, not a tailored one.")
    return resume


def choose(
    db: Session, user_id: uuid.UUID, job_id: uuid.UUID, choice: Choice, resume_id: uuid.UUID | None
) -> int | None:
    """Record the choice for one job. Returns the revision to make a proposal for, if any."""
    resume = _choice_resume(db, user_id, resume_id)
    version = resume.versions[-1]
    if choice != "existing" and not version.content:
        raise ApiError(409, "no_content", "This resume has not been read yet. Open it in Resumes.")
    shortlist(db, user_id, job_id)
    row = _find(db, user_id, job_id, lock=True)
    if row is None:
        raise ApiError(409, "removed", "This job was taken off your shortlist. Try again.")
    now = datetime.now(UTC)
    row.choice, row.proposal, row.requested_at = choice, None, now
    row.revision += 1
    settle(db, user_id, f"resume:{row.id}:")
    row.base_version_id = version.id
    if choice == "existing":
        row.status, row.resume_version_id, row.approved_at = "approved", version.id, now
        audit.record(db, "resume.approved", user_id, job_id=str(job_id), version_id=str(version.id))
    else:
        row.status, row.resume_version_id, row.approved_at = "pending", None, None
    revision = row.revision
    db.commit()
    return None if choice == "existing" else revision


def make_proposal(user_id: uuid.UUID, job_id: uuid.UUID, revision: int) -> None:
    """Background job. No database connection is held while Claude writes."""

    def current(db: Session, lock: bool = False) -> ShortlistedJob | None:
        row = _find(db, user_id, job_id, lock)
        return row if row and row.status == "pending" and row.revision == revision else None

    with SessionLocal() as db:
        row = current(db)
        base = db.get(ResumeVersion, row.base_version_id) if row and row.base_version_id else None
        if row is None or base is None:
            return
        content = ResumeContent.model_validate(base.content)
        choice = row.choice
        job = db.get_one(Job, job_id)
        analysis = db.scalar(select(JobAnalysis).where(JobAnalysis.job_id == job_id))
        known = analysis is not None and analysis.source_hash == source_hash(job)
        need = Requirements.model_validate(analysis.requirements) if known else analyze(job)
        skills = load_person(db, user_id).skills
        db.expunge_all()
    proposal = None
    try:
        proposal = propose(content, job, need, skills)
        if choice == "preview":
            for change in proposal.changes:
                change.decision = "undecided"
    except Exception:
        log.exception("Tailoring a resume for job %s failed", job_id)
    with SessionLocal() as db:
        if row := current(db, lock=True):
            row.status = "review" if proposal else "failed"
            row.proposal = proposal.model_dump(mode="json") if proposal else None
            if proposal:
                notify(
                    db,
                    user_id,
                    "resume",
                    f"resume:{row.id}:{revision}",
                    f"Resume ready for your approval: {job.title}",
                    f"/jobs/{job_id}/resume",
                )
            db.commit()


def _in_review(
    db: Session, user_id: uuid.UUID, job_id: uuid.UUID, revision: int
) -> tuple[ShortlistedJob, Proposal, ResumeContent]:
    get_job(db, user_id, job_id)
    row = _find(db, user_id, job_id, lock=True)
    if row is None or row.status != "review" or not row.proposal:
        raise ApiError(409, "not_in_review", "There is nothing to approve for this job.")
    if row.revision != revision:
        raise ApiError(409, "stale_revision", "The suggestions have changed. Look at them again.")
    base = db.get(ResumeVersion, row.base_version_id) if row.base_version_id else None
    if base is None:
        raise ApiError(409, "base_deleted", "The original resume was deleted. Choose again.")
    return row, Proposal.model_validate(row.proposal), ResumeContent.model_validate(base.content)


def decide(
    db: Session,
    user_id: uuid.UUID,
    job_id: uuid.UUID,
    revision: int,
    decisions: list[ChangeDecision],
) -> None:
    row, proposal, content = _in_review(db, user_id, job_id, revision)
    changes = {c.id: c for c in proposal.changes}
    for wanted in decisions:
        change = changes.get(wanted.id)
        if change is None:
            raise ApiError(422, "unknown_change", "This suggestion does not exist.")
        change.decision = wanted.decision
        if wanted.text is not None and wanted.text != change.after[0]:
            if change.kind not in ("summary", "bullet"):
                raise ApiError(422, "not_text", "Only texts can be rewritten here.")
            if change.kind == "bullet" and len(wanted.text) > 1000:
                raise ApiError(422, "too_long", "A point can have up to 1,000 characters.")
            change.after, change.edited = [wanted.text], True
            change.not_in_resume = new_words(wanted.text, text_of(content))[:12]
    row.proposal = proposal.model_dump(mode="json")
    row.revision += 1
    db.commit()


def approve(db: Session, user_id: uuid.UUID, job_id: uuid.UUID, revision: int) -> None:
    """Store exactly what the user saw as a version of its own, and use it for this job."""
    job, follow, _ = get_job(db, user_id, job_id)
    row, proposal, content = _in_review(db, user_id, job_id, revision)
    if open_ := sum(c.decision == "undecided" for c in proposal.changes):
        raise ApiError(409, "undecided", f"Accept or reject the remaining {open_} first.")
    resume = db.scalar(
        select(Resume)
        .where(Resume.user_id == user_id, Resume.job_id == job_id, Resume.is_tailored)
        .with_for_update()
    )
    if resume is None:
        title = f"{follow.name}: {job.title}"[:120]
        resume = Resume(
            id=uuid.uuid4(), user_id=user_id, title=title, is_tailored=True, job_id=job_id
        )
        db.add(resume)
    number = resume.versions[-1].version_no + 1 if resume.versions else 1
    version = ResumeVersion(
        id=uuid.uuid4(),
        version_no=number,
        source="tailored",
        parse_status="done",
        warnings=[],
        content=apply(content, proposal.changes).model_dump(mode="json"),
        based_on_version_id=row.base_version_id,
    )
    resume.versions.append(version)
    db.flush()
    row.status, row.resume_version_id = "approved", version.id
    row.approved_at = datetime.now(UTC)
    settle(db, user_id, f"resume:{row.id}:")
    audit.record(db, "resume.approved", user_id, job_id=str(job_id), version_id=str(version.id))
    db.commit()


def approve_version(db: Session, user_id: uuid.UUID, job_id: uuid.UUID, version_no: int) -> None:
    """Use another version of the approved resume, after the user edited it."""
    get_job(db, user_id, job_id)
    row = _find(db, user_id, job_id, lock=True)
    if row is None or row.resume_version_id is None:
        raise ApiError(409, "not_approved", "No resume is approved for this job yet.")
    present = db.get_one(ResumeVersion, row.resume_version_id)
    version = db.scalar(
        select(ResumeVersion).where(
            ResumeVersion.resume_id == present.resume_id, ResumeVersion.version_no == version_no
        )
    )
    if version is None:
        raise ApiError(404, "not_found", "Resume version not found.")
    row.resume_version_id, row.approved_at = version.id, datetime.now(UTC)
    audit.record(db, "resume.approved", user_id, job_id=str(job_id), version_id=str(version.id))
    db.commit()


def draft(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> ResumeContent:
    """The resume with the changes accepted so far."""
    get_job(db, user_id, job_id)
    row = _find(db, user_id, job_id)
    if row is None or row.status != "review":
        raise ApiError(409, "not_in_review", "There is no draft for this job.")
    _, proposal, content = _in_review(db, user_id, job_id, row.revision)
    db.rollback()
    return apply(content, proposal.changes)


def _ref(db: Session, version_id: uuid.UUID | None) -> ResumeRef | None:
    if version_id is None:
        return None
    version = db.get_one(ResumeVersion, version_id)
    return ResumeRef(
        resume_id=version.resume_id,
        title=version.resume.title,
        version_no=version.version_no,
        tailored=version.resume.is_tailored,
    )


def read(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> JobResumeOut:
    get_job(db, user_id, job_id)
    available = claude.is_configured()
    row = _find(db, user_id, job_id)
    if row is None:
        return JobResumeOut(status=None, claude_available=available)
    status = row.status
    if (
        status == "pending"
        and row.requested_at
        and (datetime.now(UTC) - row.requested_at > LOST_AFTER)
    ):
        status = "failed"
    proposal = Proposal.model_validate(row.proposal) if row.proposal else None
    preview = None
    if status == "review" and proposal and row.base_version_id:
        base = db.get_one(ResumeVersion, row.base_version_id)
        preview = apply(ResumeContent.model_validate(base.content), proposal.changes)
    approved = _ref(db, row.resume_version_id)
    newer = None
    if approved:
        latest = db.scalar(
            select(func.max(ResumeVersion.version_no)).where(
                ResumeVersion.resume_id == approved.resume_id
            )
        )
        newer = latest if latest and latest > approved.version_no else None
    return JobResumeOut(
        status=status,
        choice=row.choice,
        revision=row.revision,
        base=_ref(db, row.base_version_id),
        proposal=proposal,
        preview=preview,
        approved=approved,
        approved_at=row.approved_at,
        newer_version_no=newer,
        claude_available=available,
    )


def list_shortlist(db: Session, user_id: uuid.UUID) -> list[ShortlistOut]:
    rows = db.execute(
        select(ShortlistedJob, Job, UserCompany)
        .join(Job, Job.id == ShortlistedJob.job_id)
        .join(UserCompany, UserCompany.company_id == Job.company_id)
        .where(ShortlistedJob.user_id == user_id, UserCompany.user_id == user_id)
        .order_by(ShortlistedJob.updated_at.desc())
    )
    return [
        ShortlistOut(
            job_id=job.id,
            title=job.title,
            company=follow.name,
            closed=job.closed_at is not None,
            status=row.status,
            choice=row.choice,
            approved=_ref(db, row.resume_version_id),
            approved_at=row.approved_at,
            updated_at=row.updated_at,
        )
        for row, job, follow in rows
    ]
