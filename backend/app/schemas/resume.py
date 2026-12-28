import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.schemas.common import Lines, OptShort, OptText, OptUrl, Required, Strict, Tags, Url

# Dates are kept as written on the resume ("Mar 2021"), never normalised into something the
# person did not say.


class Experience(Strict):
    company: OptShort = None
    title: OptShort = None
    team: OptShort = None  # team, client or product named below the job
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


class SkillGroup(Strict):
    name: OptShort = None
    skills: Tags = Field(default_factory=list, max_length=200)


class ExtraSection(Strict):
    """A section without fields of its own, such as volunteering or interests."""

    title: Required
    items: Lines = Field(default_factory=list, max_length=40)


SectionKey = Literal[
    "summary",
    "experience",
    "education",
    "skills",
    "projects",
    "certifications",
    "achievements",
    "languages",
    "extra",
]


class SectionStyle(Strict):
    key: SectionKey
    title: Required  # as written in the file
    bullets: bool = True


class ResumeStyle(Strict):
    """How the uploaded file looks, so that documents made from it look alike."""

    sections: list[SectionStyle] = Field(default_factory=list, max_length=30)
    pages: int | None = Field(default=None, ge=1, le=50)
    paper: Literal["a4", "letter"] = "a4"
    font: Literal["sans", "serif"] = "sans"
    font_size: float | None = Field(default=None, ge=6, le=16)
    margin: float | None = Field(default=None, ge=18, le=108)  # points
    accent: str | None = Field(default=None, pattern=r"^#[0-9a-f]{6}$")
    centered: bool = False
    rules: bool = False  # lines below the headings
    company_first: bool = False
    one_line: bool = False  # employer, title and dates on one line
    dates_right: bool = False
    bold_labels: bool = False  # "Label:" at the start of a point
    bold_summary: Lines = Field(default_factory=list, max_length=60)
    bold_points: Lines = Field(default_factory=list, max_length=200)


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
    skill_groups: list[SkillGroup] = Field(
        default_factory=list, max_length=30, description="If present, `skills` lists all of them"
    )
    projects: list[Project] = Field(default_factory=list, max_length=40)
    certifications: list[Certification] = Field(default_factory=list, max_length=40)
    achievements: Lines = Field(default_factory=list, max_length=40)
    languages: Tags = Field(default_factory=list, max_length=30)
    extra_sections: list[ExtraSection] = Field(default_factory=list, max_length=15)
    style: ResumeStyle | None = None

    @model_validator(mode="after")
    def _list_grouped_skills(self) -> "ResumeContent":
        self.skill_groups = [g for g in self.skill_groups if g.skills]
        if self.skill_groups:
            listed = {s.casefold(): s for g in reversed(self.skill_groups) for s in g.skills[::-1]}
            self.skills = list(reversed(listed.values()))
        return self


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
    outdated: bool = Field(description="The file was read by an earlier, less exact version")


class ResumeUpdate(Strict):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    is_primary: Literal[True] | None = None


class ResumeContentUpdate(Strict):
    base_version: int
    content: ResumeContent


class ProfileChange(Strict):
    """One difference between a resume and the profile."""

    id: str
    section: str
    label: str
    before: list[str]
    after: list[str]
    yours: bool = Field(description="The present value was typed in, not read from a file")
    suggested: bool
    kept: list[str] = Field(description="Items of the present list that stay")


class ProfileComparison(Strict):
    profile_version: int
    changes: list[ProfileChange]


class ApplyToProfile(Strict):
    profile_version: int
    changes: list[str] = Field(min_length=1, max_length=500, description="Ids to take over")
