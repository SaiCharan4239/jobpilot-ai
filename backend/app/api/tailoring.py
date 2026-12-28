import uuid
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Response

from app.api.deps import CurrentUser, Db
from app.api.resumes import download_response
from app.core.ratelimit import enforce
from app.schemas.tailoring import (
    Approve,
    ApproveVersion,
    ChooseResume,
    DecideChanges,
    JobResumeOut,
    ShortlistOut,
)
from app.services.resume import render
from app.services.resume.extract import DOCX, PDF
from app.services.tailoring import service
from app.worker import tasks as work
from app.worker.dispatch import dispatch

router = APIRouter(tags=["job resumes"])


@router.get("/shortlist")
def shortlist(user: CurrentUser, db: Db) -> list[ShortlistOut]:
    """Jobs on the shortlist, and which approved resume version each of them uses."""
    return service.list_shortlist(db, user.id)


@router.put("/jobs/{job_id}/shortlist", status_code=204)
def add(job_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    service.shortlist(db, user.id, job_id)


@router.delete("/jobs/{job_id}/shortlist", status_code=204)
def remove(job_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    service.remove(db, user.id, job_id)


@router.get("/jobs/{job_id}/resume")
def read(job_id: uuid.UUID, user: CurrentUser, db: Db) -> JobResumeOut:
    return service.read(db, user.id, job_id)


@router.put("/jobs/{job_id}/resume")
def choose(
    job_id: uuid.UUID, body: ChooseResume, user: CurrentUser, db: Db, tasks: BackgroundTasks
) -> JobResumeOut:
    """Tailor a resume, use an existing one, or show suggestions first. Shortlists the job."""
    if body.choice != "existing":
        enforce("tailor", str(user.id), 30, 3600)
    revision = service.choose(db, user.id, job_id, body.choice, body.resume_id)
    if revision is not None:
        tasks.add_task(dispatch, work.tailor_resume, str(user.id), str(job_id), revision)
    return service.read(db, user.id, job_id)


@router.patch("/jobs/{job_id}/resume")
def decide(job_id: uuid.UUID, body: DecideChanges, user: CurrentUser, db: Db) -> JobResumeOut:
    """Accept, reject or rewrite single suggestions."""
    service.decide(db, user.id, job_id, body.revision, body.changes)
    return service.read(db, user.id, job_id)


@router.post("/jobs/{job_id}/resume/approve")
def approve(job_id: uuid.UUID, body: Approve, user: CurrentUser, db: Db) -> JobResumeOut:
    """Approve the draft as it was shown. It becomes a resume version of its own."""
    service.approve(db, user.id, job_id, body.revision)
    return service.read(db, user.id, job_id)


@router.post("/jobs/{job_id}/resume/approve-version")
def approve_version(
    job_id: uuid.UUID, body: ApproveVersion, user: CurrentUser, db: Db
) -> JobResumeOut:
    """Use another version of the approved resume for this job."""
    service.approve_version(db, user.id, job_id, body.version_no)
    return service.read(db, user.id, job_id)


@router.get("/jobs/{job_id}/resume/draft", response_class=Response)
def draft(
    job_id: uuid.UUID, user: CurrentUser, db: Db, format: Literal["pdf", "docx"] = "pdf"
) -> Response:
    """The draft as a file, to look at before approval."""
    content = service.draft(db, user.id, job_id)
    if format == "pdf":
        return download_response(render.to_pdf(content), PDF, "Resume draft.pdf")
    return download_response(render.to_docx(content), DOCX, "Resume draft.docx")
