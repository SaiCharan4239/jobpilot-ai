import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Query

from app.api.deps import CurrentUser, Db
from app.connectors import CONNECTORS
from app.core.ratelimit import enforce
from app.models import DiscoveryRun, Job, UserCompany
from app.schemas.discovery import (
    BoardChoice,
    CompanyImport,
    CompanyOut,
    CompanyUpdate,
    ImportResult,
    JobDetail,
    JobEventOut,
    JobFilters,
    JobOut,
    JobPage,
    JobSummary,
    RunOut,
    SourceOut,
)
from app.services.discovery import companies as company_service
from app.services.discovery import jobs as job_service
from app.services.discovery import runs as run_service

companies = APIRouter(prefix="/companies", tags=["companies"])
jobs = APIRouter(prefix="/jobs", tags=["jobs"])
runs = APIRouter(prefix="/discovery-runs", tags=["discovery"])


def _limit_lookups(user_id: uuid.UUID) -> None:
    enforce("lookup", str(user_id), 30, 3600)


@companies.get("")
def list_companies(user: CurrentUser, db: Db) -> list[CompanyOut]:
    out = []
    for item in company_service.list_followed(db, user.id):
        row: UserCompany = item["row"]
        out.append(
            CompanyOut(
                **{
                    key: getattr(row, key)
                    for key in CompanyOut.model_fields
                    if key not in ("sources", "open_jobs")
                },
                open_jobs=item["open_jobs"],
                sources=[
                    SourceOut(
                        platform=CONNECTORS[s.ats].label,
                        url=CONNECTORS[s.ats].board_url(s.token),
                        last_checked_at=s.last_checked_at,
                        last_error=s.last_error,
                    )
                    for s in item["sources"]
                ],
            )
        )
    return out


@companies.post("", status_code=202)
def add(body: CompanyImport, user: CurrentUser, db: Db, tasks: BackgroundTasks) -> ImportResult:
    """Follow one or more companies, then look for their job boards in the background."""
    _limit_lookups(user.id)
    added, known = company_service.add_companies(db, user.id, body.companies)
    tasks.add_task(company_service.resolve_all, [row.id for row in added])
    return ImportResult(added=len(added), already_followed=known)


@companies.patch("/{company_id}", status_code=204)
def update(
    company_id: uuid.UUID, body: CompanyUpdate, user: CurrentUser, db: Db, tasks: BackgroundTasks
) -> None:
    """Change the fields present in the body. A new careers page is looked up again."""
    if body.careers_url:
        _limit_lookups(user.id)
    row, resolve = company_service.update_company(db, user.id, company_id, body)
    if resolve:
        tasks.add_task(company_service.resolve, row.id)


@companies.post("/{company_id}/retry", status_code=202)
def retry(company_id: uuid.UUID, user: CurrentUser, db: Db, tasks: BackgroundTasks) -> None:
    _limit_lookups(user.id)
    row = company_service.retry(db, user.id, company_id)
    tasks.add_task(company_service.resolve, row.id)


@companies.post("/{company_id}/choose", status_code=202)
def choose(
    company_id: uuid.UUID, body: BoardChoice, user: CurrentUser, db: Db, tasks: BackgroundTasks
) -> None:
    """Confirm which of the boards found under this name belongs to the company."""
    company_service.choose(db, user.id, company_id, body.ats, body.token)
    tasks.add_task(company_service.resolve, company_id, (body.ats, body.token))


@companies.delete("/{company_id}", status_code=204)
def remove(company_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    company_service.remove_company(db, user.id, company_id)


def _job(job: Job, follow: UserCompany) -> dict:
    values = {
        key: getattr(job, key)
        for key in JobOut.model_fields
        if key not in ("company", "company_id")
    }
    return {**values, "company": follow.name, "company_id": follow.id}


@jobs.get("")
def search(filters: Annotated[JobFilters, Query()], user: CurrentUser, db: Db) -> JobPage:
    rows, total = job_service.search(db, user.id, filters)
    return JobPage(
        items=[JobOut(**_job(job, follow)) for job, follow in rows],
        total=total,
        page=filters.page,
        page_size=filters.page_size,
    )


@jobs.get("/summary")
def summary(user: CurrentUser, db: Db) -> JobSummary:
    return JobSummary(**job_service.summary(db, user.id))


@jobs.get("/countries")
def countries(user: CurrentUser, db: Db) -> list[str]:
    return job_service.available_countries(db, user.id)


@jobs.get("/{job_id}")
def read(job_id: uuid.UUID, user: CurrentUser, db: Db) -> JobDetail:
    job, follow, events = job_service.get_job(db, user.id, job_id)
    return JobDetail(
        **_job(job, follow),
        apply_url=job.apply_url,
        platform=CONNECTORS[job.source.ats].label,
        description=job.description,
        required=job.required,
        preferred=job.preferred,
        min_years=job.min_years,
        education=job.education,
        last_verified_at=job.last_verified_at,
        history=[
            JobEventOut(kind=e.kind, at=e.created_at, fields=sorted(e.details)) for e in events
        ],
    )


def _run(run: DiscoveryRun) -> RunOut:
    return RunOut.model_validate(
        {
            "id": run.id,
            "status": run.status,
            "started_at": run.created_at,
            "finished_at": run.finished_at,
            "companies": run.results,
        }
    )


@runs.post("", status_code=202)
def start(user: CurrentUser, db: Db, tasks: BackgroundTasks) -> RunOut:
    """Check every monitored company for new, changed and closed jobs."""
    enforce("run", str(user.id), 12, 3600)
    run, is_new = run_service.start_run(db, user.id)
    if is_new:
        tasks.add_task(run_service.execute_run, run.id)
    return _run(run)


@runs.get("")
def history(
    user: CurrentUser, db: Db, limit: Annotated[int, Query(ge=1, le=50)] = 10
) -> list[RunOut]:
    return [_run(run) for run in run_service.list_runs(db, user.id, limit)]
