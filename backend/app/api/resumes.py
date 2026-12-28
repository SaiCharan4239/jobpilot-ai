import uuid
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Form, Response, UploadFile

from app.api.deps import CurrentUser, Db
from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.ratelimit import enforce
from app.models import Resume, ResumeVersion
from app.schemas.profile import ProfileOut
from app.schemas.resume import (
    ApplyToProfile,
    BasedOn,
    ProfileComparison,
    ResumeContent,
    ResumeContentUpdate,
    ResumeDetail,
    ResumeOut,
    ResumeUpdate,
    ResumeVersionDetail,
    ResumeVersionOut,
)
from app.services.profile import apply_resume, compare_with_resume
from app.services.resume import render, service
from app.services.resume.extract import DOCX, PDF
from app.services.storage import get_store
from app.worker import tasks as work
from app.worker.dispatch import dispatch

router = APIRouter(prefix="/resumes", tags=["resumes"])


def _version(v: ResumeVersion) -> ResumeVersionOut:
    return ResumeVersionOut.model_validate(
        {field: getattr(v, field) for field in ResumeVersionOut.model_fields}
    )


def _resume(r: Resume) -> dict:
    return {
        "id": r.id,
        "title": r.title,
        "is_primary": r.is_primary,
        "is_tailored": r.is_tailored,
        "job_id": r.job_id,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
        "latest": _version(r.versions[-1]),
    }


def _detail(r: Resume) -> ResumeDetail:
    source = next((v.based_on for v in reversed(r.versions) if v.based_on), None)
    return ResumeDetail(
        **_resume(r),
        versions=[_version(v) for v in reversed(r.versions)],
        based_on=BasedOn(
            resume_id=source.resume_id, title=source.resume.title, version_no=source.version_no
        )
        if source
        else None,
        outdated=service.outdated(r),
    )


def _read_upload(file: UploadFile, user_id: uuid.UUID) -> bytes:
    enforce("upload", str(user_id), 20, 3600)
    limit = get_settings().resume_max_bytes
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise ApiError(413, "file_too_large", f"The file is larger than {limit // 1024**2} MB.")
    if not data:
        raise ApiError(400, "empty_file", "The file is empty.")
    return data


def download_response(data: bytes, content_type: str, filename: str) -> Response:
    return Response(
        data,
        media_type=content_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
            "Cache-Control": "private, no-store",
        },
    )


def _content(version: ResumeVersion) -> ResumeContent:
    if version.content is None:
        raise ApiError(409, "no_content", "This file has not been read yet.")
    return ResumeContent.model_validate(version.content)


@router.get("")
def list_all(user: CurrentUser, db: Db) -> list[ResumeOut]:
    return [ResumeOut(**_resume(r)) for r in service.list_resumes(db, user.id)]


@router.post("", status_code=201)
def upload(
    file: UploadFile,
    user: CurrentUser,
    db: Db,
    tasks: BackgroundTasks,
    title: Annotated[str | None, Form(max_length=120)] = None,
) -> ResumeDetail:
    data = _read_upload(file, user.id)
    resume, version = service.create_resume(db, user.id, title, file.filename or "resume", data)
    tasks.add_task(dispatch, work.read_resume, str(version.id))
    return _detail(resume)


@router.get("/{resume_id}")
def read(resume_id: uuid.UUID, user: CurrentUser, db: Db) -> ResumeDetail:
    return _detail(service.get_resume(db, user.id, resume_id))


@router.patch("/{resume_id}")
def update(resume_id: uuid.UUID, body: ResumeUpdate, user: CurrentUser, db: Db) -> ResumeDetail:
    return _detail(service.update_resume(db, user.id, resume_id, body))


@router.delete("/{resume_id}", status_code=204)
def delete(resume_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    service.delete_resume(db, user.id, resume_id)


@router.post("/{resume_id}/file", status_code=201)
def replace(
    resume_id: uuid.UUID, file: UploadFile, user: CurrentUser, db: Db, tasks: BackgroundTasks
) -> ResumeDetail:
    """Upload a new file as the next version. The earlier original is kept."""
    data = _read_upload(file, user.id)
    resume, version = service.replace_file(db, user.id, resume_id, file.filename or "resume", data)
    tasks.add_task(dispatch, work.read_resume, str(version.id))
    return _detail(resume)


@router.post("/{resume_id}/read-again", status_code=201)
def read_again(
    resume_id: uuid.UUID, user: CurrentUser, db: Db, tasks: BackgroundTasks
) -> ResumeDetail:
    """Read the stored file once more as a new version, and keep the edits made here."""
    enforce("upload", str(user.id), 20, 3600)
    resume, version = service.read_again(db, user.id, resume_id)
    tasks.add_task(dispatch, work.read_resume, str(version.id))
    return _detail(resume)


@router.put("/{resume_id}/content")
def edit(
    resume_id: uuid.UUID, body: ResumeContentUpdate, user: CurrentUser, db: Db
) -> ResumeDetail:
    """Save reviewed content as a new version."""
    return _detail(service.save_edit(db, user.id, resume_id, body.base_version, body.content))


@router.get("/{resume_id}/versions/{version_no}")
def read_version(
    resume_id: uuid.UUID, version_no: int, user: CurrentUser, db: Db
) -> ResumeVersionDetail:
    v = service.get_version(db, user.id, resume_id, version_no)
    content = ResumeContent.model_validate(v.content) if v.content else None
    return ResumeVersionDetail(**_version(v).model_dump(), content=content)


@router.post("/{resume_id}/versions/{version_no}/parse", status_code=202)
def parse_again(
    resume_id: uuid.UUID, version_no: int, user: CurrentUser, db: Db, tasks: BackgroundTasks
) -> ResumeVersionOut:
    """Retry reading a file that failed or got stuck."""
    enforce("upload", str(user.id), 20, 3600)
    version = service.request_parse(db, user.id, resume_id, version_no)
    tasks.add_task(dispatch, work.read_resume, str(version.id))
    return _version(version)


@router.get("/{resume_id}/versions/{version_no}/profile-changes")
def compare_profile(
    resume_id: uuid.UUID, version_no: int, user: CurrentUser, db: Db
) -> ProfileComparison:
    """What copying this version to the profile would change."""
    version = service.get_version(db, user.id, resume_id, version_no)
    return compare_with_resume(db, user.id, _content(version))


@router.post("/{resume_id}/versions/{version_no}/apply-to-profile")
def apply_to_profile(
    resume_id: uuid.UUID,
    version_no: int,
    body: ApplyToProfile,
    user: CurrentUser,
    db: Db,
    tasks: BackgroundTasks,
) -> ProfileOut:
    version = service.get_version(db, user.id, resume_id, version_no)
    profile = apply_resume(db, user.id, _content(version), body.profile_version, body.changes)
    tasks.add_task(dispatch, work.score_jobs, str(user.id))
    return profile


@router.get("/{resume_id}/versions/{version_no}/download", response_class=Response)
def download(
    resume_id: uuid.UUID,
    version_no: int,
    user: CurrentUser,
    db: Db,
    format: Literal["original", "pdf", "docx"] = "original",
) -> Response:
    """The uploaded file as it was, or a PDF or DOCX built from the extracted content."""
    resume = service.get_resume(db, user.id, resume_id)
    version = service.get_version(db, user.id, resume_id, version_no)
    if format == "original":
        if not version.storage_key or not version.content_type:
            raise ApiError(409, "no_file", "This version was edited here and has no original file.")
        return download_response(
            get_store().load(version.storage_key),
            version.content_type,
            version.filename or "resume",
        )
    content = _content(version)
    if format == "pdf":
        return download_response(render.to_pdf(content), PDF, f"{resume.title} v{version_no}.pdf")
    return download_response(render.to_docx(content), DOCX, f"{resume.title} v{version_no}.docx")
