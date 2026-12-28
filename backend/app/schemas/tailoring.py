import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.schemas.common import Strict
from app.schemas.resume import ResumeContent, SkillGroup

Choice = Literal["tailor", "existing", "preview"]
Status = Literal["choose", "pending", "failed", "review", "approved"]
Decision = Literal["undecided", "accepted", "rejected"]
Text = Annotated[str, StringConstraints(min_length=1, max_length=5000, strip_whitespace=True)]


class Change(Strict):
    """One suggested change. Texts can be rewritten by the user, orders only accepted or not."""

    id: str
    kind: Literal["summary", "skills", "bullet", "bullet_order", "project_order"]
    entry: int | None = None  # which job
    item: int | None = None  # which point of that job
    label: str
    before: list[str]
    after: list[str]
    order: list[int] | None = None
    groups: list[SkillGroup] | None = None  # the skills by group, if the resume groups them
    reason: str
    decision: Decision = "accepted"
    edited: bool = False
    # Words in the user's own text that are not in the resume. Shown, not blocked.
    not_in_resume: list[str] = Field(default_factory=list)


class Keywords(Strict):
    in_resume: list[str]
    only_in_profile: list[str]
    missing: list[str]


class FormatNote(Strict):
    level: Literal["problem", "advice"]
    text: str


class Proposal(Strict):
    method: Literal["rules", "claude"]
    warning: str | None = None
    changes: list[Change]
    keywords: Keywords
    format_notes: list[FormatNote]
    recommendations: list[str]
    points: int
    points_with_result: int
    dropped: int = 0


class ResumeRef(Strict):
    resume_id: uuid.UUID
    title: str
    version_no: int
    tailored: bool


class JobResumeOut(Strict):
    status: Status | None = Field(description="Null: the job is not on the shortlist")
    choice: Choice | None = None
    revision: int = 0
    base: ResumeRef | None = None
    proposal: Proposal | None = None
    preview: ResumeContent | None = Field(
        default=None, description="The resume with the accepted changes, before approval"
    )
    approved: ResumeRef | None = None
    approved_at: datetime | None = None
    newer_version_no: int | None = Field(
        default=None, description="The approved resume was edited later. Not used until approved."
    )
    claude_available: bool


class ChooseResume(Strict):
    choice: Choice
    resume_id: uuid.UUID | None = Field(default=None, description="Default: the main resume")


class ChangeDecision(Strict):
    id: str
    decision: Decision
    text: Text | None = Field(default=None, description="The user's own wording")


class DecideChanges(Strict):
    revision: int
    changes: list[ChangeDecision] = Field(min_length=1, max_length=500)


class Approve(Strict):
    revision: int


class ApproveVersion(Strict):
    version_no: int


class ShortlistOut(Strict):
    job_id: uuid.UUID
    title: str
    company: str
    closed: bool
    status: Status
    choice: Choice | None
    approved: ResumeRef | None
    approved_at: datetime | None
    updated_at: datetime
