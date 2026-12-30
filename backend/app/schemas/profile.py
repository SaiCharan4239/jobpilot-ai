from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from app.schemas.common import (
    Country,
    Lines,
    OptCountry,
    OptCurrency,
    OptShort,
    OptText,
    OptUrl,
    Strict,
    Tags,
)
from app.schemas.resume import Certification, Education, Experience, Project


class Personal(Strict):
    full_name: OptShort = None
    # As application forms ask for them. Only the user knows how a name of three words is split.
    first_name: OptShort = None
    last_name: OptShort = None
    headline: OptShort = None
    phone: OptShort = None
    location: OptShort = None
    nationality: OptCountry = None  # voluntary
    linkedin_url: OptUrl = None
    github_url: OptUrl = None
    portfolio_url: OptUrl = None
    summary: OptText = None
    total_experience_years: float | None = Field(default=None, ge=0, le=70)


class Skills(Strict):
    technical: Tags = Field(default_factory=list, max_length=200)
    functional: Tags = Field(default_factory=list, max_length=200)


class WorkAuthorization(Strict):
    country_of_residence: OptCountry = None
    current_authorization: OptShort = None  # e.g. "Citizen", "Student visa until 2027"
    authorized_countries: list[Country] = Field(default_factory=list, max_length=250)
    requires_sponsorship: Literal["yes", "no", "depends"] | None = None
    visa_notes: OptText = None


class ProfileDocument(Strict):
    personal: Personal = Field(default_factory=Personal)
    experience: list[Experience] = Field(default_factory=list, max_length=40)
    education: list[Education] = Field(default_factory=list, max_length=20)
    skills: Skills = Field(default_factory=Skills)
    projects: list[Project] = Field(default_factory=list, max_length=40)
    certifications: list[Certification] = Field(default_factory=list, max_length=40)
    achievements: Lines = Field(default_factory=list, max_length=40)
    work_authorization: WorkAuthorization = Field(default_factory=WorkAuthorization)


ExperienceLevel = Literal["intern", "entry", "mid", "senior", "lead", "executive"]
EmploymentType = Literal["full_time", "part_time", "contract", "temporary", "internship"]
WorkMode = Literal["remote", "hybrid", "onsite"]


class MatchWeights(Strict):
    """Share of each criterion in the match score, in percent."""

    skills: int = Field(default=30, ge=0, le=100)
    experience: int = Field(default=25, ge=0, le=100)
    education: int = Field(default=10, ge=0, le=100)
    role: int = Field(default=15, ge=0, le=100)
    location: int = Field(default=10, ge=0, le=100)
    seniority: int = Field(default=10, ge=0, le=100)

    @model_validator(mode="after")
    def _adds_up(self) -> "MatchWeights":
        if sum(self.model_dump().values()) != 100:
            raise ValueError("The weights must add up to 100")
        return self


class Preferences(Strict):
    target_companies: Tags = Field(default_factory=list, max_length=200)
    target_roles: Tags = Field(default_factory=list, max_length=50)
    target_industries: Tags = Field(default_factory=list, max_length=50)
    target_countries: list[Country] = Field(default_factory=list, max_length=100)
    target_cities: Tags = Field(default_factory=list, max_length=100)
    employment_types: list[EmploymentType] = Field(default_factory=list, max_length=5)
    work_modes: list[WorkMode] = Field(default_factory=list, max_length=3)
    experience_level: ExperienceLevel | None = None
    min_salary: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    salary_currency: OptCurrency = None
    salary_period: Literal["year", "month", "day", "hour"] = "year"
    open_to_relocation: bool | None = None
    match_weights: MatchWeights | None = None
    search_paused: bool = False

    @model_validator(mode="after")
    def _salary_needs_currency(self) -> "Preferences":
        if self.min_salary is not None and self.salary_currency is None:
            raise ValueError("Choose a currency for the minimum salary")
        return self


class ProfileUpdate(Strict):
    """Sections left out are unchanged. A section sent replaces the stored one."""

    base_version: int
    personal: Personal | None = None
    experience: list[Experience] | None = Field(default=None, max_length=40)
    education: list[Education] | None = Field(default=None, max_length=20)
    skills: Skills | None = None
    projects: list[Project] | None = Field(default=None, max_length=40)
    certifications: list[Certification] | None = Field(default=None, max_length=40)
    achievements: Lines | None = Field(default=None, max_length=40)
    work_authorization: WorkAuthorization | None = None
    preferences: Preferences | None = None


class MissingItem(Strict):
    key: str
    label: str
    page: Literal["profile", "preferences", "resumes"]


class Completeness(Strict):
    percent: int
    missing: list[MissingItem]


class ProfileOut(Strict):
    version_no: int
    updated_at: datetime
    profile: ProfileDocument
    preferences: Preferences
    completeness: Completeness


class ProfileVersionOut(Strict):
    version_no: int
    created_at: datetime
    changed_sections: list[str]


class ProfileVersionDetail(ProfileVersionOut):
    profile: ProfileDocument
    preferences: Preferences
