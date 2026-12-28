import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StringConstraints

from app.schemas.common import OptCountry, OptShort, OptUrl, Required, Strict
from app.schemas.profile import EmploymentType, ExperienceLevel, WorkMode


def _https(value: str | None) -> str | None:
    return value.replace("http://", "https://", 1) if value else value


CareersUrl = Annotated[OptUrl, AfterValidator(_https)]


class CompanyCreate(Strict):
    name: Required
    careers_url: CareersUrl = None
    category: OptShort = None
    industry: OptShort = None
    country: OptCountry = None


class CompanyImport(Strict):
    companies: list[CompanyCreate] = Field(min_length=1, max_length=100)


class CompanyUpdate(Strict):
    name: Required = ""
    careers_url: CareersUrl = None
    category: OptShort = None
    industry: OptShort = None
    country: OptCountry = None
    monitoring: bool = True


class BoardChoice(Strict):
    ats: str = Field(max_length=30)
    token: str = Field(max_length=100)


class Candidate(BoardChoice):
    platform: str
    name: str | None
    url: str
    open_jobs: int
    sample_titles: list[str]


class SourceOut(Strict):
    platform: str
    url: str
    last_checked_at: datetime | None
    last_error: str | None


class CompanyOut(Strict):
    id: uuid.UUID
    name: str
    careers_url: str | None
    category: str | None
    industry: str | None
    country: str | None
    monitoring: bool
    status: Literal["pending", "connected", "choose", "not_found", "unsupported", "error"]
    status_message: str | None
    candidates: list[Candidate]
    sources: list[SourceOut]
    open_jobs: int
    created_at: datetime


class ImportResult(Strict):
    added: int
    already_followed: int


class JobFilters(Strict):
    q: Annotated[str, StringConstraints(max_length=200)] | None = None
    preferred: bool = Field(default=False, description="Only jobs that fit the preferences")
    company: uuid.UUID | None = None
    country: list[Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]] = Field(
        default_factory=list, max_length=100
    )
    workplace: list[WorkMode] = Field(default_factory=list)
    employment: list[EmploymentType] = Field(default_factory=list)
    level: list[ExperienceLevel] = Field(default_factory=list)
    with_salary: bool = Field(default=False, description="Only jobs that state a salary")
    posted_within_days: int | None = Field(default=None, ge=1, le=365)
    status: Literal["open", "closed"] = "open"
    sort: Literal["newest", "company", "title"] = "newest"
    page: int = Field(default=1, ge=1, le=10_000)
    page_size: int = Field(default=25, ge=1, le=100)


class JobOut(Strict):
    id: uuid.UUID
    title: str
    company: str
    company_id: uuid.UUID
    department: str | None
    locations: list[str]
    countries: list[str]
    workplace: str | None
    employment: str | None
    level: str | None
    salary_min: Decimal | None
    salary_max: Decimal | None
    salary_currency: str | None
    salary_period: str | None
    posted_at: datetime | None
    first_seen_at: datetime
    closed_at: datetime | None
    url: str


class JobPage(Strict):
    items: list[JobOut]
    total: int
    page: int
    page_size: int


class JobEventOut(Strict):
    kind: Literal["changed", "closed", "reopened"]
    at: datetime
    fields: list[str]


class JobDetail(JobOut):
    apply_url: str
    platform: str
    description: str | None
    required: list[str]
    preferred: list[str]
    min_years: int | None
    education: str | None
    last_verified_at: datetime
    history: list[JobEventOut]


class JobSummary(Strict):
    open_jobs: int
    matching: int
    matching_this_week: int


class RunCompany(Strict):
    name: str
    new: int = 0
    changed: int = 0
    closed: int = 0
    open: int = 0
    skipped: bool = False
    error: str | None = None


class RunOut(Strict):
    id: uuid.UUID
    status: Literal["running", "done", "failed"]
    started_at: datetime
    finished_at: datetime | None
    companies: list[RunCompany]
