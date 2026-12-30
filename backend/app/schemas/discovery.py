import uuid
from datetime import date, datetime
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
    token: str = Field(max_length=600)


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


Eligibility = Literal["eligible", "needs_sponsorship", "needs_verification", "not_eligible"]
Sponsorship = Literal["confirmed", "likely", "unverified", "unavailable"]


class EvidenceOut(Strict):
    scope: Literal["job", "company"]
    country: str | None
    signal: Literal[
        "offers",
        "may_offer",
        "refuses",
        "requires_authorization",
        "requires_citizenship",
        "requires_clearance",
        "relocation",
        "registered_sponsor",
        "similar_name",
    ]
    quote: str
    source_name: str
    source_url: str
    source_date: date | None
    verified_at: datetime
    confidence: Literal["high", "medium", "low"]


class CompanyOut(Strict):
    id: uuid.UUID
    name: str
    careers_url: str | None
    category: str | None
    industry: str | None
    country: str | None
    monitoring: bool
    status: Literal["pending", "connected", "choose", "not_found", "error"]
    status_message: str | None
    candidates: list[Candidate]
    sources: list[SourceOut]
    open_jobs: int
    evidence: list[EvidenceOut]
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
    min_score: int | None = Field(default=None, ge=0, le=100)
    eligibility: list[Eligibility] = Field(default_factory=list)
    sponsorship: list[Sponsorship] = Field(default_factory=list)
    shortlisted: bool = Field(default=False, description="Only jobs on the shortlist")
    application: Literal["sent", "not_sent"] | None = None
    status: Literal["open", "closed"] = "open"
    sort: Literal["match", "newest", "company", "title"] = "match"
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
    score: int | None
    eligibility: Eligibility | None
    sponsorship: Sponsorship | None
    resume_status: Literal["choose", "pending", "failed", "review", "approved"] | None = Field(
        description="Null: not on the shortlist"
    )
    application_state: str | None = Field(
        description="The stage of the application if it was sent, otherwise its status"
    )


class JobPage(Strict):
    items: list[JobOut]
    total: int
    page: int
    page_size: int


class JobEventOut(Strict):
    kind: Literal["changed", "closed", "reopened"]
    at: datetime
    fields: list[str]


class MatchPart(Strict):
    criterion: Literal["skills", "experience", "education", "role", "location", "seniority"]
    weight: int
    score: int | None
    text: str


class CountrySponsorship(Strict):
    country: str | None
    sponsorship: Sponsorship
    reason: str
    authorized: bool


class MatchOut(Strict):
    job_match_score: int | None
    known_weight: int
    category: Literal[
        "excellent", "strong", "moderate", "low", "not_eligible", "needs_verification"
    ]
    parts: list[MatchPart]
    skills_matched: list[str]
    missing_skills: list[str]
    eligibility_status: Eligibility
    reasoning: str
    visa_status: Sponsorship
    countries: list[CountrySponsorship]
    recommendation: str
    profile_version_no: int
    outdated: bool
    analyzed_by: Literal["rules", "claude"]


class ReviewMatch(Strict):
    requirement: str
    evidence: str


class ReviewOut(Strict):
    summary: str
    matches: list[ReviewMatch]
    gaps: list[str]
    questions: list[str]
    outdated: bool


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
    match: MatchOut | None
    evidence: list[EvidenceOut]
    review: ReviewOut | None
    review_status: Literal["pending", "done", "failed"] | None
    review_available: bool


class JobSummary(Strict):
    found_ever: int = Field(description="Also those that are closed now")
    found_today: int = Field(description="Open jobs that are new since midnight")
    open_jobs: int
    matching: int
    matching_this_week: int
    strong_matches: int
    confirmed_sponsorship: int
    likely_sponsorship: int
    unscored: int = Field(description="Open jobs not yet compared with the current profile")


class RegisterOut(Strict):
    country: str
    name: str
    url: str
    published_on: date | None
    entries: int
    last_error: str | None


class VisaOverview(Strict):
    counts: dict[Sponsorship, int]
    registers: list[RegisterOut]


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
    trigger: Literal["manual", "schedule"]
    # When the companies that failed are tried again.
    retry_at: datetime | None
