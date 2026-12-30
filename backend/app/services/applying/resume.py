"""Settle which resume an application uses, without asking.

A resume that the user chose for the job wins. Otherwise one is made from the main resume, with
the same checks against invented facts as in the editor, or the main resume is used as it is.
"""

import logging
import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.errors import ApiError
from app.models import Resume, ResumeVersion, ShortlistedJob
from app.schemas.resume import ResumeContent
from app.schemas.tailoring import ChangeDecision, Proposal
from app.services.resume import render
from app.services.resume.extract import DOCX, PDF
from app.services.storage import get_store
from app.services.tailoring import service as tailoring

log = logging.getLogger(__name__)


@dataclass
class Document:
    name: str
    type: str
    data: bytes


@dataclass
class Chosen:
    version_id: uuid.UUID
    title: str
    version_no: int
    content: ResumeContent | None
    original: Document | None
    used: Document | None = field(default=None)

    def document(self, accept: str | None) -> Document | None:
        """The file as the form takes it: the user's own file if there is one, else a new one."""
        own = self.original
        if own and _takes(accept, f".{own.name.rsplit('.', 1)[-1]}", own.type):
            self.used = own
            return own
        if self.content is None:
            return None
        name = " ".join(re.sub(r"[^\w .-]+", " ", self.content.full_name or "").split())
        for ending, kind, build in ((".pdf", PDF, render.to_pdf), (".docx", DOCX, render.to_docx)):
            if _takes(accept, ending, kind):
                filename = f"{name} Resume{ending}".strip()
                self.used = Document(filename, kind, build(self.content))
                return self.used
        return None


def _takes(accept: str | None, ending: str, kind: str) -> bool:
    wanted = [a.strip().lower() for a in (accept or "").split(",") if a.strip()]
    group = kind.split("/")[0] + "/*"
    return not wanted or bool({ending.lower(), kind, group, "*", "*/*", ending[1:]} & set(wanted))


def _row(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> ShortlistedJob | None:
    return db.scalar(
        select(ShortlistedJob).where(
            ShortlistedJob.user_id == user_id, ShortlistedJob.job_id == job_id
        )
    )


def _make(user_id: uuid.UUID, job_id: uuid.UUID) -> None:
    """Tailor the main resume, and take the suggestions that passed the checks."""
    with SessionLocal() as db:
        row = _row(db, user_id, job_id)
        if row is None or row.status != "review":
            revision = tailoring.choose(db, user_id, job_id, "tailor", None)
            if revision is None:
                return
        else:
            revision = None  # suggestions are waiting: keep what the user decided
    if revision is not None:
        tailoring.make_proposal(user_id, job_id, revision)
    with SessionLocal() as db:
        row = _row(db, user_id, job_id)
        if row is None or row.status != "review" or not row.proposal:
            raise ApiError(409, "no_proposal", "No resume could be made.")
        changes = Proposal.model_validate(row.proposal).changes
        undecided = [
            ChangeDecision(id=c.id, decision="rejected")
            for c in changes
            if c.decision == "undecided"
        ]
        if undecided:
            tailoring.decide(db, user_id, job_id, row.revision, undecided)
            db.refresh(row)
        tailoring.approve(db, user_id, job_id, row.revision)


def choose(user_id: uuid.UUID, job_id: uuid.UUID, tailor: bool) -> Chosen | str:
    """The resume, or what the user has to do first."""
    with SessionLocal() as db:
        row = _row(db, user_id, job_id)
        settled = row is not None and row.status == "approved"
        main = db.scalar(select(Resume).where(Resume.user_id == user_id, Resume.is_primary))
        if main is None and not settled:
            return "Upload a resume first, then continue."
        readable = bool(main and main.versions[-1].content)
    if not settled:
        try:
            if tailor and readable:
                _make(user_id, job_id)
            else:
                with SessionLocal() as db:
                    tailoring.choose(db, user_id, job_id, "existing", None)
        except ApiError as exc:
            log.info("The main resume is used for job %s: %s", job_id, exc)
            with SessionLocal() as db:
                tailoring.choose(db, user_id, job_id, "existing", None)
    with SessionLocal() as db:
        row = _row(db, user_id, job_id)
        if row is None or row.resume_version_id is None:
            return "The resume for this job was changed just now. Try again."
        version = db.get_one(ResumeVersion, row.resume_version_id)
        original = None
        if version.storage_key and version.content_type:
            data = get_store().load(version.storage_key)
            original = Document(version.filename or "Resume.pdf", version.content_type, data)
        content = ResumeContent.model_validate(version.content) if version.content else None
        if original is None and content is None:
            return "This resume has not been read yet. Open it under Resumes, then continue."
        return Chosen(version.id, version.resume.title, version.version_no, content, original)
