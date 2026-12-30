import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Query

from app.ai import claude
from app.api.deps import CurrentUser, Db
from app.connectors import CONNECTORS
from app.core.ratelimit import enforce
from app.models import DiscoveryRun, Job, JobMatch, SponsorRegister, UserCompany, VisaEvidence
from app.schemas.discovery import (
    BoardChoice,
    CompanyImport,
    CompanyOut,
    CompanyUpdate,
    EvidenceOut,
    ImportResult,
    JobDetail,
    JobEventOut,
    JobFilters,
    JobOut,
    JobPage,
    JobSummary,
    MatchOut,
    RegisterOut,
    ReviewOut,
    RunOut,
    SourceOut,
    VisaOverview,
)
from app.services.discovery import companies as company_service
from app.services.discovery import jobs as job_service
from app.services.discovery import runs as run_service
from app.services.matching import service as match_service
from app.services.matching.score import category_of, recommendation
from app.services.tailoring import service as tailoring
from app.services.visa import registers
from app.worker import tasks as work
from app.worker.dispatch import dispatch

companies = APIRouter(prefix="/companies", tags=["companies"])
jobs = APIRouter(prefix="/jobs", tags=["jobs"])
visa = APIRouter(prefix="/visa", tags=["visa"])
runs = APIRouter(prefix="/discovery-runs", tags=["discovery"])


def _limit_lookups(user_id: uuid.UUID) -> None:
    enforce("lookup", str(user_id), 30, 3600)


def _evidence(e: VisaEvidence) -> EvidenceOut:
    keys = EvidenceOut.model_fields.keys() - {"scope"}
    return EvidenceOut(
        scope="job" if e.job_id else "company", **{key: getattr(e, key) for key in keys}
    )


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
                    if key not in ("sources", "open_jobs", "evidence")
                },
                open_jobs=item["open_jobs"],
                evidence=[
                    _evidence(e)
                    for e in (
                        match_service.evidence_for(db, row.company_id, None)
                        if row.company_id
                        else []
                    )
                ],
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
    tasks.add_task(dispatch, work.find_boards, str(user.id), [str(row.id) for row in added])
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
        tasks.add_task(dispatch, work.find_boards, str(user.id), [str(row.id)])


@companies.post("/{company_id}/retry", status_code=202)
def retry(company_id: uuid.UUID, user: CurrentUser, db: Db, tasks: BackgroundTasks) -> None:
    _limit_lookups(user.id)
    row = company_service.retry(db, user.id, company_id)
    tasks.add_task(dispatch, work.find_boards, str(user.id), [str(row.id)])


@companies.post("/{company_id}/choose", status_code=202)
def choose(
    company_id: uuid.UUID, body: BoardChoice, user: CurrentUser, db: Db, tasks: BackgroundTasks
) -> None:
    """Confirm which of the boards found under this name belongs to the company."""
    company_service.choose(db, user.id, company_id, body.ats, body.token)
    choice = [body.ats, body.token]
    tasks.add_task(dispatch, work.find_boards, str(user.id), [str(company_id)], choice)


@companies.delete("/{company_id}", status_code=204)
def remove(company_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    company_service.remove_company(db, user.id, company_id)


def _job(
    job: Job,
    follow: UserCompany,
    match: JobMatch | None,
    resume_status: str | None,
    application_state: str | None,
) -> dict:
    other = (
        "company",
        "company_id",
        "score",
        "eligibility",
        "sponsorship",
        "resume_status",
        "application_state",
    )
    values = {key: getattr(job, key) for key in JobOut.model_fields if key not in other}
    for key in ("score", "eligibility", "sponsorship"):
        values[key] = getattr(match, key) if match else None
    return {
        **values,
        "company": follow.name,
        "company_id": follow.id,
        "resume_status": resume_status,
        "application_state": application_state,
    }


@jobs.get("")
def search(filters: Annotated[JobFilters, Query()], user: CurrentUser, db: Db) -> JobPage:
    rows, total = job_service.search(db, user.id, filters)
    return JobPage(
        items=[JobOut(**_job(*row)) for row in rows],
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


@jobs.post("/score", status_code=202)
def score(user: CurrentUser, tasks: BackgroundTasks) -> None:
    """Compare all open jobs with the profile again."""
    enforce("score", str(user.id), 20, 3600)
    tasks.add_task(dispatch, work.score_jobs, str(user.id))


@jobs.get("/{job_id}")
def read(job_id: uuid.UUID, user: CurrentUser, db: Db) -> JobDetail:
    job, follow, events = job_service.get_job(db, user.id, job_id)
    state = job_service.application_state_of(db, user.id, job_id)
    match, result, analysis = match_service.read_match(db, user.id, job_id)
    version = match_service.load_person(db, user.id).version_no
    out = None
    if match and result and analysis:
        out = MatchOut(
            job_match_score=result.score,
            known_weight=result.known_weight,
            category=category_of(result.score, result.eligibility),
            parts=[p.model_dump() for p in result.parts],
            skills_matched=result.skills_matched,
            missing_skills=result.skills_missing,
            eligibility_status=result.eligibility,
            reasoning=result.eligibility_reason,
            visa_status=result.sponsorship,
            countries=[c.model_dump() for c in result.countries],
            recommendation=recommendation(result.score, result.eligibility),
            profile_version_no=match.profile_version_no,
            outdated=match.profile_version_no != version,
            analyzed_by=analysis.method,
        )
    review = None
    if match and match.review and analysis:
        review = ReviewOut(
            **{key: match.review[key] for key in ("summary", "matches", "gaps", "questions")},
            outdated=match.review["profile_version_no"] != version
            or match.review["source_hash"] != analysis.source_hash,
        )
    return JobDetail(
        **_job(job, follow, match, tailoring.status_of(db, user.id, job_id), state),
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
        match=out,
        evidence=[_evidence(e) for e in match_service.evidence_for(db, job.company_id, job)],
        review=review,
        review_status=match.review_status if match else None,
        review_available=claude.is_configured() and bool(job.description),
    )


@jobs.post("/{job_id}/review", status_code=202)
def review(job_id: uuid.UUID, user: CurrentUser, db: Db, tasks: BackgroundTasks) -> None:
    """Ask Claude for a detailed comparison of this job with the profile."""
    enforce("review", str(user.id), 30, 3600)
    if match_service.request_review(db, user.id, job_id):
        tasks.add_task(dispatch, work.review_job, str(user.id), str(job_id))


@visa.get("")
def visa_overview(user: CurrentUser, db: Db) -> VisaOverview:
    """Open jobs per sponsorship class, and the state of the official registers."""
    counts = {
        name: job_service.search(db, user.id, JobFilters(sponsorship=[name], page_size=1))[1]
        for name in ("confirmed", "likely", "unverified", "unavailable")
    }
    stored = {r.country: r for r in db.query(SponsorRegister)}
    return VisaOverview(
        counts=counts,
        registers=[
            RegisterOut(
                country=s.country,
                name=s.name,
                url=s.url,
                published_on=getattr(stored.get(s.country), "published_on", None),
                entries=getattr(stored.get(s.country), "entries", 0),
                last_error=getattr(stored.get(s.country), "last_error", None),
            )
            for s in registers.SOURCES.values()
        ],
    )


def _run(run: DiscoveryRun) -> RunOut:
    return RunOut.model_validate(
        {
            "id": run.id,
            "status": run.status,
            "started_at": run.created_at,
            "finished_at": run.finished_at,
            "companies": [{k: v for k, v in r.items() if k != "source"} for r in run.results],
            "trigger": run.trigger,
            "retry_at": run.retry_at,
        }
    )


@runs.post("", status_code=202)
def start(user: CurrentUser, db: Db, tasks: BackgroundTasks) -> RunOut:
    """Check every monitored company for new, changed and closed jobs."""
    enforce("run", str(user.id), 12, 3600)
    run, is_new = run_service.start_run(db, user.id)
    if is_new:
        tasks.add_task(dispatch, work.search, str(run.id))
    return _run(run)


@runs.get("")
def history(
    user: CurrentUser, db: Db, limit: Annotated[int, Query(ge=1, le=50)] = 10
) -> list[RunOut]:
    return [_run(run) for run in run_service.list_runs(db, user.id, limit)]
