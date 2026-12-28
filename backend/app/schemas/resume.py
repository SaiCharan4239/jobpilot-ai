import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import Lines, OptShort, OptText, OptUrl, Required, Strict, Tags, Url

# Dates are kept as written on the resume ("Mar 2021"), never normalised into something the
# person did not say.


class Experience(Strict):
    company: OptShort = None
    title: OptShort = None
    location: OptShort = None
    start_date: OptShort = None
    end_date: OptShort = None
    is_current: bool = False
    highlights: Lines = Field(default_factory=list, max_length=40)


class Education(Strict):
    institution: OptShort = None
    degree: OptShort = None
    specialization: OptShort = None
    start_date: OptShort = None
    end_date: OptShort = None
    grade: OptShort = None
    achievements: Lines = Field(default_factory=list, max_length=20)


class Project(Strict):
    name: Required
    description: OptText = None
    technologies: Tags = Field(default_factory=list, max_length=40)
    url: OptUrl = None


class Certification(Strict):
    name: Required
    issuer: OptShort = None
    date: OptShort = None


class ResumeContent(Strict):
    full_name: OptShort = None
    headline: OptShort = None
    email: OptShort = None
    phone: OptShort = None
    location: OptShort = None
    links: list[Url] = Field(default_factory=list, max_length=15)
    summary: OptText = None
    experience: list[Experience] = Field(default_factory=list, max_length=40)
    education: list[Education] = Field(default_factory=list, max_length=20)
    skills: Tags = Field(default_factory=list, max_length=200)
    projects: list[Project] = Field(default_factory=list, max_length=40)
    certifications: list[Certification] = Field(default_factory=list, max_length=40)
    achievements: Lines = Field(default_factory=list, max_length=40)
    languages: Tags = Field(default_factory=list, max_length=30)


class ResumeVersionOut(Strict):
    id: uuid.UUID
    version_no: int
    source: Literal["upload", "edit", "tailored"]
    filename: str | None
    size_bytes: int | None
    parse_status: Literal["pending", "done", "failed"]
    parser: str | None
    parse_error: str | None
    warnings: list[str]
    created_at: datetime


class ResumeVersionDetail(ResumeVersionOut):
    content: ResumeContent | None


class ResumeOut(Strict):
    id: uuid.UUID
    title: str
    is_primary: bool
    is_tailored: bool
    job_id: uuid.UUID | None = Field(description="The job that a tailored resume is for")
    created_at: datetime
    updated_at: datetime
    latest: ResumeVersionOut


class BasedOn(Strict):
    resume_id: uuid.UUID
    title: str
    version_no: int


class ResumeDetail(ResumeOut):
    versions: list[ResumeVersionOut]
    based_on: BasedOn | None = Field(description="Source of the latest tailored version")


class ResumeUpdate(Strict):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    is_primary: Literal[True] | None = None


class ResumeContentUpdate(Strict):
    base_version: int
    content: ResumeContent


ApplySection = Literal[
    "personal", "experience", "education", "skills", "projects", "certifications", "achievements"
]


class ApplyToProfile(Strict):
    sections: list[ApplySection] = Field(min_length=1)
